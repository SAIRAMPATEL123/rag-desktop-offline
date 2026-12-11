"""
Tabular Query Engine - Deterministic filtering for spreadsheet queries
Handles exact value matching, null checks, ID lookups, aggregations (COUNT, GROUP BY, SUM), and row provenance
"""
import json
import re
import sqlite3
from typing import List, Dict, Any, Optional, Tuple
from loguru import logger


class TabularQueryEngine:
    """
    Deterministic query engine for spreadsheet data
    - Null/empty checks
    - Exact value filters (single and multi-condition)
    - ID lookups across all columns
    - Row provenance tracking
    """

    def __init__(self, db_manager):
        self.db = db_manager

    @staticmethod
    def _normalize_name(name: str) -> str:
        """Normalize name for exact matching: lowercase + strip spaces, dots, underscores, hyphens"""
        return re.sub(r'[\s\.\-_]+', '', name.lower())

    @staticmethod
    def _split_name_tokens(name: str) -> list:
        """Split name into tokens for half-name/prefix matching"""
        # Split on spaces, dots, underscores, hyphens and filter out tiny fragments
        tokens = re.split(r'[\s\.\-_]+', name.lower())
        return [t for t in tokens if len(t) > 1]  # Filter out 1-char fragments

    @staticmethod
    def _matches_by_tokens(query_name: str, cell_name: str) -> bool:
        """
        Tier 2 (Strict Token/Prefix Match):
        Check if normalized query equals or is a prefix of ANY individual cell token
        DOES NOT allow partial matches or substring bleeding into other tokens
        E.g., "sairam" matches "sairam.bathula" but NOT "sailesh" or "sai krishna"
        """
        query_norm = TabularQueryEngine._normalize_name(query_name)
        cell_tokens = TabularQueryEngine._split_name_tokens(cell_name)

        if not query_norm or not cell_tokens:
            return False

        # Check if normalized query equals or is a prefix of ANY token
        for c_token in cell_tokens:
            if c_token == query_norm or c_token.startswith(query_norm):
                return True

        return False

    @staticmethod
    def _matches_all_tokens(query_name: str, cell_name: str) -> bool:
        """
        Tier 3 (Multi-Token ALL Fallback):
        Only after Tier 1 and Tier 2 both return 0 rows.
        Split query into individual tokens and require ALL to match cell tokens (not any).
        E.g., "sai ram" requires BOTH "sai" AND "ram" to exist in cell_name
        This prevents "sai ram" from falsely matching "Sai Krishna" (has "sai" but not "ram")
        """
        query_tokens = TabularQueryEngine._split_name_tokens(query_name)
        cell_tokens = TabularQueryEngine._split_name_tokens(cell_name)

        if not query_tokens or not cell_tokens:
            return False

        # ALL query tokens must match cell tokens (exact or prefix)
        for q_token in query_tokens:
            match_found = False
            for c_token in cell_tokens:
                if c_token == q_token or c_token.startswith(q_token):
                    match_found = True
                    break
            if not match_found:
                # This query token doesn't match any cell token
                return False

        return True

    def _find_person_column(self, columns: list) -> Optional[str]:
        """
        Schema-agnostic person column detection
        Looks for person-like column names, prioritizing assignment/owner columns
        """
        lower_cols = {col: col.lower() for col in columns}

        # Priority 1: Assignment/owner columns
        priority_1_keywords = ['assignee', 'owner', 'assigned_to', 'assigned to']
        for col, col_lower in lower_cols.items():
            for keyword in priority_1_keywords:
                if keyword in col_lower:
                    return col

        # Priority 2: Other person-like columns
        priority_2_keywords = ['employee', 'member', 'developer', 'lead', 'rep', 'reporter', 'author', 'person', 'staff', 'name']
        for col, col_lower in lower_cols.items():
            for keyword in priority_2_keywords:
                if keyword in col_lower:
                    return col

        return None

    def is_tabular_query(self, question: str) -> bool:
        """
        Detect if question is a pure tabular filter/null/aggregation query
        """
        lower_q = question.lower().strip()

        # Patterns for aggregations (COUNT, GROUP BY, SUM, AVG)
        agg_patterns = [
            r'\b(how many|count)\b',  # Count queries
            r'\b(group by|breakdown|group\s+by)\b',  # Group by queries
            r'\b(total|sum|average|avg)\s+',  # Sum/Avg queries
        ]

        # Patterns for null/empty checks
        null_patterns = [
            r'\b(null|empty|blank|missing)\b',
            r'\bwith\s+(.*?)\s+(as\s+)??(null|empty|blank)',
            r'\bwhere\s+(.*?)\s+(is|are)\s+(null|empty|blank)',
        ]

        # Patterns for exact filters (more flexible)
        exact_patterns = [
            r'\bwith\s+\w+\s+',  # "with <something>"
            r'\bwhere\s+\w+\s+',  # "where <something>"
            r'(?:bugs|issues|tickets)\s+',  # "bugs/issues/tickets <filter>"
        ]

        for pattern in agg_patterns + null_patterns + exact_patterns:
            if re.search(pattern, lower_q, re.IGNORECASE):
                return True

        return False

    def detect_aggregation_type(self, question: str) -> Optional[str]:
        """
        Detect aggregation type from question
        Returns: 'count' | 'group_by' | 'sum' | 'avg' | None

        Also detects value-only COUNT queries like "how many bugs are Ready to PROD?"
        where we should route to COUNT even without explicit column names
        """
        lower_q = question.lower().strip()

        # Check for group_by patterns FIRST (highest priority - check even if "count" present)
        if re.search(r'\b(group\s+by|breakdown\s+(?:of\s+)?by|by\s+\w+)(\s|$)', lower_q):
            return 'group_by'
        # Check for sum/total patterns
        elif re.search(r'\b(total|sum)\s+', lower_q):
            return 'sum'
        # Check for avg patterns
        elif re.search(r'\b(average|avg)\s+', lower_q):
            return 'avg'
        # Check for count patterns LAST (lowest priority)
        elif re.search(r'\b(how many|count)\b', lower_q):
            return 'count'
        # VALUE-ONLY COUNT: Check if question asks "how many X are <value>" without explicit column
        # e.g., "how many bugs are Ready to PROD?" → should COUNT, not dump rows
        elif re.search(r'\b(how many|count)\s+\w+\s+(?:is|are)\s+', lower_q):
            return 'count'
        return None

    def _detect_output_mode(self, question: str, result_count: int) -> str:
        """
        Detect intent-aware output mode based on question phrasing and result count
        Returns: 'ids_only' | 'specific_columns' | 'compact_multi_row' | 'full_detail'
        """
        lower_q = question.lower().strip()

        # IDs-only mode: user explicitly asks for IDs/keys only (including plurals)
        if re.search(r'\b(ids?|keys?|identifiers?)\b.*\b(only|just|just\s+the)\b', lower_q) or \
           re.search(r'\b(just\s+the|only\s+the)\s+(ids?|keys?)', lower_q) or \
           re.search(r'\b(list|give|show)\s+(me\s+)?(?:just\s+)?(?:the\s+)?(ids?|keys?|ticket\s+ids?|issue\s+keys?|ticket\s+keys?)(?:\s|$)', lower_q):
            return 'ids_only'

        # Specific columns: user mentions specific columns
        if re.search(r'\b(show|display|include)\s+(only\s+)?(?:the\s+)?\w+\s+and\s+\w+', lower_q) or \
           re.search(r'\b(columns|fields).*(?:only|specific|just)', lower_q):
            return 'specific_columns'

        # Full detail: user explicitly asks for full/all details
        if re.search(r'\b(all\s+columns|full\s+details?|everything|complete|all\s+fields)\b', lower_q):
            return 'full_detail'

        # Compact multi-row: 3+ rows and user didn't ask for all columns/full details
        if result_count >= 3 and not re.search(r'\b(all\s+columns|full\s+details?|everything)\b', lower_q):
            return 'compact_multi_row'

        # Full detail for 1-2 rows (default)
        return 'full_detail'

    def _get_high_signal_columns(self, columns: list, schema_data: Optional[Dict] = None) -> list:
        """
        Detect high-signal columns for compact output
        Returns list of columns that should always be shown (priority order)

        Prefers human-readable keys (Issue key, Ticket ID) over raw numeric IDs (Issue id)
        """
        lower_cols = {col.lower(): col for col in columns}

        # High-signal column keywords in priority order
        # Prefer human-readable keys first, then fall back to numeric ID
        priorities = [
            ['issue key', 'ticket key', 'ticket id', 'key'],  # Human-readable keys (preferred)
            ['name', 'title', 'summary', 'description'],  # Main content
            ['status', 'state'],  # Status is usually important
            ['priority', 'severity'],  # Priority is usually important
            ['assignee', 'owner', 'assigned_to'],  # Assignment is important
            ['issue id', 'id'],  # Numeric IDs (least preferred)
        ]

        signal_cols = []
        # Track if we have a human-readable key to avoid adding raw IDs
        has_readable_key = False

        for priority_group in priorities:
            for keyword in priority_group:
                for col_lower, col_orig in lower_cols.items():
                    if keyword in col_lower and col_orig not in signal_cols:
                        # Skip raw IDs if we already have a human-readable key
                        if keyword in ['issue id', 'id'] and has_readable_key:
                            continue
                        signal_cols.append(col_orig)
                        if keyword in ['issue key', 'ticket key', 'ticket id', 'key']:
                            has_readable_key = True
                        break

        return signal_cols[:5]  # Limit to 5 high-signal columns

    def _is_noisy_column(self, column_name: str) -> bool:
        """
        Check if column is 'noisy' (internal ID, secondary timestamp, etc.)
        to be hidden in compact/detail output unless user asked for full details

        Always KEEP: Issue Type, Issue Key, Issue id, Summary, Assignee, Reporter, Priority, Status, Resolution
        Hide: Assignee Id, Reporter Id, Account Id, User Id, Creator Id, internal UUIDs, timestamps
        """
        lower_col = column_name.lower()
        # Normalize: replace underscores/hyphens with spaces for consistent matching
        normalized_col = lower_col.replace('_', ' ').replace('-', ' ').strip()

        # KEEP these important columns (don't hide them)
        keep_patterns = [
            'issue type',
            'issue key',
            'ticket id',
            'issue id',
            'summary',
            'assignee',
            'reporter',
            'priority',
            'status',
            'resolution',
        ]
        for keep_pattern in keep_patterns:
            if keep_pattern in normalized_col or keep_pattern in lower_col:
                return False

        # Hide internal ID columns ending with " id" (but NOT issue id, ticket id above)
        # Examples: "Assignee Id", "Reporter Id", "Account Id", "User Id", "Creator Id"
        if re.search(r'\s+id$|\s+id\s+$|_id$', normalized_col):
            return True

        # Hide secondary timestamp columns
        if re.search(r'(created|updated|modified|changed|timestamp|_time|_date)', lower_col):
            return True

        # Hide internal tracking columns
        if re.search(r'(internal|system|api|hash|token|secret)', lower_col):
            return True

        return False

    def _is_noisy_cell_value(self, value: str) -> bool:
        """
        Check if a cell value is 'noisy' (UUID/hash pattern like '712020:...' or long hex strings)
        """
        value_str = str(value).strip()

        # Hide Jira-style UUID patterns (e.g., "712020:5b632e9a-...")
        if re.search(r'^\d+:[a-f0-9\-]+$', value_str, re.IGNORECASE):
            return True

        # Hide long hex/UUID patterns (24+ chars of hex/UUID format)
        if re.search(r'^[a-f0-9\-]{24,}$', value_str, re.IGNORECASE):
            return True

        return False

    def extract_filter_intents(self, question: str) -> List[Dict[str, Any]]:
        """
        Extract ALL filter conditions from question (supports multi-condition)
        Returns list of: {'type': 'null'|'exact'|'id'|'person', 'column': str, 'value': str}

        Supports natural phrasing:
        - "Show bugs with Status QA Completed"
        - "bugs where Priority is null"
        - "issues where Assignee is empty"
        - "bugs have Status QA Completed"
        - "issues have Assignee empty"
        - "bugs with Status QA Completed and Priority Major"
        - Exact ID lookups like "IM-1320"
        - Person queries like "working on sai ram bathula" or "assigned to sairam.bathula"
        """
        lower_q = question.lower().strip()
        # Remove trailing ? for cleaner matching
        lower_q_clean = re.sub(r'\?+\s*$', '', lower_q)
        intents = []
        processed_columns = set()

        # Check for person-related phrasing with expanded activity verbs
        # IMPORTANT: Order matters! Check more specific patterns first to avoid false matches
        # Note: Patterns use greedy (+) not lazy (*?) to capture full multi-word names
        # Stop-words: working, doing, handling, in, from, with, where, that, which, tickets, tasks, bugs, rows, issues
        person_patterns = [
            r'(?:who\s+is|tell\s+me\s+about|show)\s+([\w\s]+?)(?:\s+(?:working|doing|handling|in|from|with|where|that|which|tickets|tasks|bugs|rows|issues)|[?.,]|$)',  # "who is <name>"
            r'(?:what\s+(?:is|are)\s+)?([\w\s]+?)\s+(?:is\s+)?(?:working\s+on|doing|handling|work)',  # "what is <name> doing"
            r'on\s+what\s+(?:is\s+)?([\w\s]+?)\s+(?:is\s+)?working',  # "on what <name> is working"
            r'\bassigned\s+to\s+([\w\s]+?)(?:\s+(?:in|from|with|where|that|which|working|doing|tickets|tasks|bugs|rows|issues)|[?.,]|$)',  # "assigned to <name>"
            r'(?:for|of)\s+([\w\s]+?)(?:\s+(?:working|doing|handling|in|from|with|tickets|tasks|bugs|rows|issues)|[?.,]|$)',  # "for <name>", "of <name>"
            r'([\w\s]+?)\'s\s+(?:tasks|bugs|tickets|work|issues|items)',  # "<name>'s tasks"
        ]

        for pattern in person_patterns:
            match = re.search(pattern, lower_q_clean, re.IGNORECASE)
            if match:
                person_name = match.group(1).strip()
                # Try to find a person column (schema-agnostic, with priority-based detection)
                for doc in self.db.get_all_documents():
                    try:
                        schemas = self.db.get_spreadsheet_schemas(doc.id)
                        for schema in schemas:
                            person_col = self._find_person_column(schema['columns'])
                            if person_col:
                                intents.append({
                                    'type': 'person',
                                    'column': person_col,
                                    'value': person_name
                                })
                                processed_columns.add(person_col.lower())
                                break
                    except:
                        pass
                # Only use first match
                if intents and intents[-1]['type'] == 'person':
                    break

        # 1. Null/empty check patterns: "where|with|have|has <col> is/are null/empty"
        for match in re.finditer(r'(?:where|with|have|has)\s+(\w+)\s+(?:is|are\s+)?(?:is\s+)?(null|empty|blank|missing)\b', lower_q_clean, re.IGNORECASE):
            column = match.group(1).strip()
            null_type = match.group(2).strip()
            col_key = column.lower()
            if col_key not in processed_columns:
                intents.append({
                    'type': null_type,
                    'column': column,
                    'value': None
                })
                processed_columns.add(col_key)

        # 2. Exact value matches WITH operators: "<col> is/= <value>"
        # Capture: "where status is qa completed", "with status = qa completed", "have status = qa completed"
        for match in re.finditer(r'(?:where|with|have|has)\s+(\w+)\s+(?:is|=|equals?)\s+([^\s,;?]+(?:\s+[^\s,;?]+)*?)(?:\s+(?:and|,|;)|$)', lower_q_clean, re.IGNORECASE):
            column = match.group(1).strip()
            value = match.group(2).strip()
            value = re.sub(r'\s+(and|,|;|with|have|has)\s*$', '', value, flags=re.IGNORECASE).strip()
            col_key = column.lower()
            if value and col_key not in processed_columns:
                intents.append({
                    'type': 'exact',
                    'column': column,
                    'value': value
                })
                processed_columns.add(col_key)

        # 3. Exact value matches WITHOUT operators: "with|have <col> <value>"
        # This handles: "with Status QA Completed", "have Status QA Completed", "bugs with Status QA Completed and Priority Major"
        for match in re.finditer(r'(?:with|have|has)\s+(\w+)\s+([^\s,;?]+(?:\s+[^\s,;?]+)*?)(?:\s+(?:and|,|;)|$)', lower_q_clean, re.IGNORECASE):
            column = match.group(1).strip()
            value = match.group(2).strip()
            value = re.sub(r'\s+(and|with|have|has)\s*$', '', value, flags=re.IGNORECASE).strip()
            col_key = column.lower()
            if value and col_key not in processed_columns:
                intents.append({
                    'type': 'exact',
                    'column': column,
                    'value': value
                })
                processed_columns.add(col_key)

        # 4. Multi-condition "and" connector: extract additional filters after "and"
        # Look for: "and <col> <value>" or "and with|have <col> <value>" after first filter
        for match in re.finditer(r'and\s+(?:with|have|has\s+)?(\w+)\s+([^\s,;?]+(?:\s+[^\s,;?]+)*?)(?:\s+(?:and|,|;)|$)', lower_q_clean, re.IGNORECASE):
            column = match.group(1).strip()
            value = match.group(2).strip()
            value = re.sub(r'\s+(and|with|have|has)\s*$', '', value, flags=re.IGNORECASE).strip()
            col_key = column.lower()
            if value and col_key not in processed_columns:
                intents.append({
                    'type': 'exact',
                    'column': column,
                    'value': value
                })
                processed_columns.add(col_key)

        # 5. ID lookup pattern (alphanumeric with dash, like IM-1320, AI-12196, DDI-242)
        id_pattern = r'\b([A-Z]+[\-][0-9]+|[A-Z]+[0-9]+)\b'
        for match in re.finditer(id_pattern, question):
            id_value = match.group(1)
            intents.append({
                'type': 'id',
                'value': id_value
            })

        return intents if intents else []

    def execute_tabular_query(self, question: str, document_id: int,
                             sheet_name: str, use_tier3: bool = False) -> List[Dict[str, Any]]:
        """
        Execute deterministic spreadsheet query with multi-condition support
        Returns all matching rows with row provenance

        use_tier3: If True, use Tier 3 (multi-token ALL) matching for person filters
                   (should only be True on 2nd pass after Tier 1+2 returns 0 rows)
        """
        filter_intents = self.extract_filter_intents(question)
        if not filter_intents:
            return []

        # Get all rows for this sheet
        rows_data = self.db.query_spreadsheet_rows(document_id, sheet_name)

        if not rows_data:
            return []

        # Get columns from schema
        schemas = self.db.get_spreadsheet_schemas(document_id)
        schema = next((s for s in schemas if s['sheet_name'] == sheet_name), None)
        if not schema:
            return []

        columns = schema['columns']

        # Build a map of column matches from filter intents
        matched_filters = {}
        for intent in filter_intents:
            if intent['type'] == 'id':
                # ID lookups don't need column matching
                matched_filters['_id'] = intent
            else:
                # Find matching column for exact/null filters
                filter_column = intent.get('column', '')
                matching_col = None
                for col in columns:
                    if col.lower() == filter_column.lower() or filter_column.lower() in col.lower():
                        matching_col = col
                        break

                if matching_col:
                    matched_filters[matching_col] = intent

        results = []

        for row_info in rows_data:
            row_number = row_info['row_number']
            row_dict = row_info['data']

            # Check all filters (AND logic)
            matches_all = True

            for col, intent in matched_filters.items():
                if col == '_id':
                    # ID lookup: search all columns for the ID value
                    id_found = False
                    for cell_val in row_dict.values():
                        if str(cell_val).upper() == str(intent['value']).upper():
                            id_found = True
                            break
                    if not id_found:
                        matches_all = False
                        break

                elif intent['type'] in ['null', 'empty', 'blank', 'missing']:
                    # Check if value is null/empty (all these types check for emptiness)
                    val = row_dict.get(col)
                    is_empty = val is None or (isinstance(val, str) and not val.strip())
                    if not is_empty:
                        matches_all = False
                        break

                elif intent['type'] == 'exact':
                    # Exact value match (case-insensitive)
                    val = row_dict.get(col, '')
                    if str(val).lower() != str(intent['value']).lower():
                        matches_all = False
                        break

                elif intent['type'] == 'person':
                    # Person filter: 3-tier matching system
                    val = row_dict.get(col, '')
                    query_name = str(intent['value'])

                    # Tier 1: Exact normalized match
                    val_normalized = self._normalize_name(str(val))
                    intent_normalized = self._normalize_name(query_name)

                    tier_match = False
                    if val_normalized == intent_normalized:
                        # Tier 1 match found
                        tier_match = True
                    elif self._matches_by_tokens(query_name, str(val)):
                        # Tier 2: Strict token/prefix match
                        tier_match = True
                    elif use_tier3 and self._matches_all_tokens(query_name, str(val)):
                        # Tier 3: Multi-token ALL fallback (only if explicitly enabled)
                        tier_match = True

                    if not tier_match:
                        matches_all = False
                        break

            if matches_all:
                results.append({
                    'row_number': row_number,
                    'data': row_dict,
                    'provenance': f"Row {row_number}",
                    'columns': columns
                })

        logger.info(f"Tabular query returned {len(results)} matching rows")
        return results

    def execute_tabular_query_multi_sheet(self, question: str,
                                         document_id: int) -> List[Dict[str, Any]]:
        """
        Execute tabular query across ALL sheets in a document
        Returns all matching rows from all sheets with sheet provenance

        Uses 3-tier person matching: if Tier 1+2 returns 0 rows and query has
        multi-token person filter, retries with Tier 3 (ALL token match)
        """
        all_results = []

        # Get all schemas for this document
        schemas = self.db.get_spreadsheet_schemas(document_id)
        if not schemas:
            return []

        # First pass: Execute query on each sheet with Tier 1+2
        for schema in schemas:
            sheet_name = schema['sheet_name']
            sheet_results = self.execute_tabular_query(
                question,
                document_id,
                sheet_name,
                use_tier3=False  # First pass: Tier 1+2 only
            )
            if sheet_results:
                # Tag each result with sheet name for provenance
                for result in sheet_results:
                    result['sheet_name'] = sheet_name
                all_results.extend(sheet_results)

        # If no results and question contains person filter, try Tier 3 (multi-token ALL)
        if not all_results and self._has_person_filter(question):
            logger.debug(f"No Tier 1+2 results for person query, trying Tier 3...")
            for schema in schemas:
                sheet_name = schema['sheet_name']
                sheet_results = self.execute_tabular_query(
                    question,
                    document_id,
                    sheet_name,
                    use_tier3=True  # Second pass: enable Tier 3
                )
                if sheet_results:
                    for result in sheet_results:
                        result['sheet_name'] = sheet_name
                    all_results.extend(sheet_results)

        logger.info(f"Multi-sheet query returned {len(all_results)} total rows from {len(schemas)} sheets")
        return all_results

    def _has_person_filter(self, question: str) -> bool:
        """Check if question contains a person-related filter"""
        lower_q = question.lower()
        person_keywords = ['who is', 'tell me about', 'show', 'assigned to', 'working on', 'doing', 'handling', 'work']
        return any(kw in lower_q for kw in person_keywords)

    def execute_count_aggregation(self, question: str, document_id: int) -> Dict[str, Any]:
        """
        Execute COUNT aggregation across ALL sheets
        Handles: "How many bugs have Status QA Completed?" etc.
        Also handles value-only queries: "How many bugs are Ready to PROD?" (without explicit column)
        Returns: {'type': 'count', 'total': int, 'per_sheet': {sheet_name: count}, 'filter_applied': str}
        """
        # Try to extract filters explicitly mentioned in the question
        filter_intents = self.extract_filter_intents(question)

        # If no explicit filters, check for value-only COUNT pattern
        if not filter_intents:
            # Check for "how many X are <value>" pattern (value-only count)
            # Strip trailing punctuation and extract the value after "is"/"are"/"in"/"with"
            # Match patterns like "how many bugs are Ready to PROD" or "count issues with In Progress"
            # Capture everything between the operator and the end of string (including trailing spaces/punctuation)
            match = re.search(r'\b(how many|count)\s+\w+\s+(?:is|are|in|with)\s+(.+?)(?:\s*[?!.]*\s*$)', question, re.IGNORECASE)
            if match:
                value = match.group(2).strip()
                logger.debug(f"Detected value-only COUNT: value='{value}' in question '{question}'")
                # Try to find which column contains this value
                filter_intents = [{'type': 'exact', 'column': None, 'value': value}]

        # If still no filters, run unfiltered COUNT(*) per sheet
        if not filter_intents:
            schemas = self.db.get_spreadsheet_schemas(document_id)
            if not schemas:
                return {
                    'type': 'count',
                    'total': 0,
                    'per_sheet': {},
                    'filter_applied': 'no filters'
                }

            total_count = 0
            per_sheet = {}
            for schema in schemas:
                sheet_name = schema['sheet_name']
                rows_data = self.db.query_spreadsheet_rows(document_id, sheet_name)
                sheet_count = len(rows_data) if rows_data else 0
                total_count += sheet_count
                per_sheet[sheet_name] = sheet_count

            return {
                'type': 'count',
                'total': total_count,
                'per_sheet': per_sheet,
                'filter_applied': 'no filters'
            }

        # With filters: check if it's a value-only filter (column is None)
        if len(filter_intents) == 1 and filter_intents[0]['column'] is None and filter_intents[0]['value']:
            # Value-only filter: search across all columns and detect which column contains it
            value_to_find = filter_intents[0]['value'].lower()
            value_original = filter_intents[0]['value']
            schemas = self.db.get_spreadsheet_schemas(document_id)
            if not schemas:
                return {
                    'type': 'count',
                    'total': 0,
                    'per_sheet': {},
                    'filter_applied': f'value "{value_original}"'
                }

            total_count = 0
            per_sheet = {}
            detected_column = None  # Will store which column contains this value

            for schema in schemas:
                sheet_name = schema['sheet_name']
                rows_data = self.db.query_spreadsheet_rows(document_id, sheet_name)
                sheet_count = 0

                for row_info in rows_data:
                    row_dict = row_info['data']
                    # Check if any cell contains the value (case-insensitive, exact match)
                    for col, cell_val in row_dict.items():
                        cell_str = str(cell_val).lower().strip()
                        # Try exact match first (case-insensitive)
                        if cell_str == value_to_find:
                            sheet_count += 1
                            # Detect column if not already detected
                            if detected_column is None:
                                detected_column = col
                            break

                total_count += sheet_count
                per_sheet[sheet_name] = sheet_count

            # Format filter description with detected column if found
            if detected_column:
                filter_applied = f"{detected_column} = {value_original}"
            else:
                filter_applied = f'value "{value_original}"'

            return {
                'type': 'count',
                'total': total_count,
                'per_sheet': per_sheet,
                'filter_applied': filter_applied
            }

        # Standard filtering path
        all_results = self.execute_tabular_query_multi_sheet(question, document_id)

        # Count total and per-sheet
        per_sheet = {}
        for result in all_results:
            sheet = result.get('sheet_name', 'Unknown')
            per_sheet[sheet] = per_sheet.get(sheet, 0) + 1

        filter_desc = self._describe_filters(filter_intents)

        return {
            'type': 'count',
            'total': len(all_results),
            'per_sheet': per_sheet,
            'filter_applied': filter_desc
        }

    def execute_group_by_aggregation(self, question: str, document_id: int) -> Dict[str, Any]:
        """
        Execute GROUP BY aggregation across ALL sheets
        Handles: "Count tickets by Status", "Group issues by Priority" etc.
        Returns: {'type': 'group_by', 'group_column': str, 'breakdown': [(value, count), ...], 'per_sheet': {...}}
        """
        # Extract which column to group by from question
        group_column = self._extract_group_by_column(question)
        if not group_column:
            return {'type': 'group_by', 'error': 'Could not determine group column'}

        # Get all schemas
        schemas = self.db.get_spreadsheet_schemas(document_id)
        if not schemas:
            return {'type': 'group_by', 'error': 'No spreadsheet data found'}

        # Find matching column name (case-insensitive)
        matching_column = None
        for schema in schemas:
            for col in schema['columns']:
                if col.lower() == group_column.lower() or group_column.lower() in col.lower():
                    matching_column = col
                    break
            if matching_column:
                break

        if not matching_column:
            return {'type': 'group_by', 'error': f'Column "{group_column}" not found'}

        # Aggregate across all sheets
        breakdown = {}
        per_sheet = {}

        for schema in schemas:
            sheet_name = schema['sheet_name']
            rows_data = self.db.query_spreadsheet_rows(document_id, sheet_name)

            for row_info in rows_data:
                row_dict = row_info['data']
                val = row_dict.get(matching_column, '')
                # Treat None/empty as "empty" bucket
                val_key = val if (val is not None and str(val).strip()) else "[empty]"

                breakdown[val_key] = breakdown.get(val_key, 0) + 1
                per_sheet[sheet_name] = per_sheet.get(sheet_name, 0) + 1

        # Sort by count descending
        sorted_breakdown = sorted(breakdown.items(), key=lambda x: x[1], reverse=True)

        return {
            'type': 'group_by',
            'group_column': matching_column,
            'breakdown': sorted_breakdown,
            'per_sheet': per_sheet
        }

    def execute_sum_aggregation(self, question: str, document_id: int) -> Dict[str, Any]:
        """
        Execute SUM aggregation across ALL sheets
        Handles: "Total <NumericCol>", "Sum of <NumericCol> where <Col> is <Val>"
        Returns: {'type': 'sum', 'total': float, 'row_count': int, 'per_sheet': {...}}
        """
        # Extract which column to sum
        sum_column = self._extract_sum_column(question)
        if not sum_column:
            return {'type': 'sum', 'error': 'Could not determine numeric column'}

        # Get schemas and find matching column
        schemas = self.db.get_spreadsheet_schemas(document_id)
        matching_column = None
        for schema in schemas:
            for col in schema['columns']:
                if col.lower() == sum_column.lower() or sum_column.lower() in col.lower():
                    matching_column = col
                    break
            if matching_column:
                break

        if not matching_column:
            return {'type': 'sum', 'error': f'Column "{sum_column}" not found'}

        # Get filter intents (supports "Sum of X where Y is Z")
        filter_intents = self.extract_filter_intents(question)

        # Sum across all sheets
        total_sum = 0.0
        row_count = 0
        per_sheet = {}

        for schema in schemas:
            sheet_name = schema['sheet_name']
            rows_data = self.db.query_spreadsheet_rows(document_id, sheet_name)
            columns = schema['columns']

            # Build filter map
            matched_filters = {}
            for intent in filter_intents:
                if intent['type'] == 'id':
                    matched_filters['_id'] = intent
                else:
                    filter_column = intent.get('column', '')
                    for col in columns:
                        if col.lower() == filter_column.lower():
                            matched_filters[col] = intent
                            break

            for row_info in rows_data:
                row_dict = row_info['data']

                # Check filters (AND logic)
                matches_all = True
                for col, intent in matched_filters.items():
                    if col == '_id':
                        id_found = any(str(cell_val).upper() == str(intent['value']).upper() for cell_val in row_dict.values())
                        if not id_found:
                            matches_all = False
                            break
                    elif intent['type'] in ['null', 'empty', 'blank', 'missing']:
                        is_empty = row_dict.get(col) is None or (isinstance(row_dict.get(col), str) and not row_dict.get(col).strip())
                        if not is_empty:
                            matches_all = False
                            break
                    elif intent['type'] == 'exact':
                        if str(row_dict.get(col, '')).lower() != str(intent['value']).lower():
                            matches_all = False
                            break

                if matches_all:
                    # Try to extract numeric value
                    val = row_dict.get(matching_column, '')
                    try:
                        numeric_val = float(val) if val is not None and str(val).strip() else 0.0
                        total_sum += numeric_val
                        row_count += 1
                    except (ValueError, TypeError):
                        # Skip non-numeric values
                        pass

                    per_sheet[sheet_name] = per_sheet.get(sheet_name, 0) + 1

        return {
            'type': 'sum',
            'sum_column': matching_column,
            'total': total_sum,
            'row_count': row_count,
            'per_sheet': per_sheet
        }

    def _extract_group_by_column(self, question: str) -> Optional[str]:
        """Extract column name from GROUP BY questions like 'Group by Status'"""
        # Entity-type words that are NOT column names
        entity_words = {'bugs', 'issues', 'tickets', 'records', 'items', 'rows', 'tasks', 'records', 'entries'}

        # Try patterns: "by <column>" or "group by <column>"
        match = re.search(r'(?:by|group\s+by|breakdown\s+(?:of|by))\s+(\w+)', question, re.IGNORECASE)
        if match:
            extracted = match.group(1).lower()
            # Skip entity words, return the first valid column after entity words
            if extracted not in entity_words:
                return match.group(1)
            # If it matched an entity word, look further
            matches = list(re.finditer(r'(?:by|group\s+by|breakdown\s+(?:of|by))\s+(\w+)', question, re.IGNORECASE))
            if len(matches) > 1:
                for m in matches:
                    if m.group(1).lower() not in entity_words:
                        return m.group(1)
        return None

    def _extract_sum_column(self, question: str) -> Optional[str]:
        """Extract column name from SUM questions like 'Total Points' or 'Sum of Revenue'"""
        # Try patterns: "total <column>" or "sum of <column>" or "sum <column>"
        match = re.search(r'(?:total|sum\s+(?:of)?)\s+(\w+)', question, re.IGNORECASE)
        if match:
            return match.group(1)
        return None

    def _describe_filters(self, filter_intents: List[Dict]) -> str:
        """Describe filter intents in human-readable format"""
        if not filter_intents:
            return "no filters"

        parts = []
        for intent in filter_intents:
            if intent['type'] in ['null', 'empty', 'blank', 'missing']:
                parts.append(f"{intent['column']} is empty")
            elif intent['type'] == 'exact':
                parts.append(f"{intent['column']} = {intent['value']}")
            elif intent['type'] == 'id':
                parts.append(f"ID = {intent['value']}")

        return " AND ".join(parts)

    def format_results_as_text(self, results: List[Dict[str, Any]],
                              document_name: str, sheet_name: str = None,
                              question: str = None) -> str:
        """
        Format tabular results as Markdown with intent-aware output modes
        Supports: ids_only, specific_columns, compact_multi_row, full_detail
        """
        if not results:
            default_sheet = sheet_name or "spreadsheet"
            return f"No matching rows found in `{default_sheet}`."

        # Detect output mode
        output_mode = self._detect_output_mode(question or "", len(results))

        # Count total rows and unique sheets
        unique_sheets = set()
        for result in results:
            unique_sheets.add(result.get('sheet_name', sheet_name))

        text_lines = []

        # === IDS-ONLY MODE ===
        if output_mode == 'ids_only':
            # Return only primary ID/key column as compact bullet list
            # Prefer human-readable keys (Issue key, Ticket ID) over numeric IDs (Issue id)
            text_lines.append(f"**Found {len(results)} matching ID(s):**")
            text_lines.append("")
            for result in results:
                row_dict = result['data']
                columns = result['columns']
                result_sheet_name = result.get('sheet_name', sheet_name)

                # Prioritize human-readable key columns over numeric IDs
                # Priority: Issue key, Ticket ID, Key, ID (last resort)
                id_col = None
                priority_names = ['issue key', 'ticket id', 'ticket key', 'key', 'id']
                for pname in priority_names:
                    id_col = next((c for c in columns if c.lower() == pname), None)
                    if id_col:
                        break

                # Fallback: first column with 'key' or 'id' in name
                if not id_col:
                    id_col = next((c for c in columns if 'key' in c.lower()), None)
                if not id_col:
                    id_col = next((c for c in columns if 'id' in c.lower()), columns[0])

                id_val = row_dict.get(id_col, '')

                if id_val:
                    text_lines.append(f"- {id_val} [{result_sheet_name}]")
            return "\n".join(text_lines)

        # === COMPACT MULTI-ROW MODE (3+ rows, smart summary + compact bullets) ===
        if output_mode == 'compact_multi_row':
            text_lines.append(f"**Found {len(results)} matching rows in `{document_name}`**")

            # Build status breakdown summary (if Status column exists)
            status_col = next((c for c in results[0]['columns'] if c.lower() == 'status'), None)
            if status_col:
                status_breakdown = {}
                for result in results:
                    status_val = result['data'].get(status_col, '[empty]')
                    status_breakdown[status_val] = status_breakdown.get(status_val, 0) + 1

                breakdown_parts = []
                for status, count in sorted(status_breakdown.items(), key=lambda x: -x[1]):
                    breakdown_parts.append(f"{status}: {count}")
                text_lines[0] += f" ({', '.join(breakdown_parts)})"

            text_lines.append("")

            # Get high-signal columns (up to 5)
            if results:
                high_signal = self._get_high_signal_columns(results[0]['columns'])
            else:
                high_signal = []

            # Render each row as compact single-line bullet
            for result in results:
                row_number = result['row_number']
                row_dict = result['data']
                columns = result['columns']
                result_sheet_name = result.get('sheet_name', sheet_name)

                # Build compact row display with high-signal columns only
                compact_parts = []
                for col in high_signal:
                    if col in columns:
                        val = row_dict.get(col, '')
                        if val is not None and str(val).strip() and not self._is_noisy_column(col):
                            if isinstance(val, float) and val.is_integer():
                                val = int(val)
                            compact_parts.append(f"{col}: {val}")

                if compact_parts:
                    compact_line = " | ".join(compact_parts)
                    text_lines.append(f"- {compact_line} [{result_sheet_name} | Row {row_number}]")

            return "\n".join(text_lines)

        # === FULL DETAIL MODE (1-2 rows, or user asked for all columns) ===
        # Use original detailed format

        if len(unique_sheets) > 1:
            sheets_str = ", ".join(sorted(unique_sheets))
            text_lines.append(f"**Found {len(results)} matching row(s) in `{document_name}`** (Sheets: {sheets_str}):")
        else:
            display_sheet = sheet_name or (unique_sheets.pop() if unique_sheets else "spreadsheet")
            text_lines.append(f"**Found {len(results)} matching row(s) in `{document_name}` / `{display_sheet}`:**")

        text_lines.append("")  # Blank line after header

        # Check if user explicitly asked for all columns
        ask_all_columns = re.search(r'\b(all\s+columns|full\s+details?|everything|all\s+fields)\b', question or "", re.IGNORECASE)

        for result in results:
            row_number = result['row_number']
            row_dict = result['data']
            columns = result['columns']
            result_sheet_name = result.get('sheet_name', sheet_name)

            # Bold provenance header
            text_lines.append(f"**[{document_name} | Sheet: {result_sheet_name} | Row: {row_number}]**")

            # Format each field as bullet point
            # Hide noisy columns (UUID IDs, timestamps) and noisy values (UUID/hash patterns) unless user asked for all columns
            for col in columns:
                # Show column if: user asked for all columns, OR column is not noisy
                show_column = ask_all_columns or not self._is_noisy_column(col)
                if show_column:
                    val = row_dict.get(col, '')
                    if isinstance(val, float) and val.is_integer():
                        val = int(val)
                    # Skip noisy cell values (UUID patterns) unless user asked for all columns
                    if val is not None and str(val).strip():
                        is_noisy_val = not ask_all_columns and self._is_noisy_cell_value(val)
                        if not is_noisy_val:
                            text_lines.append(f"- **{col}:** {val}")

            text_lines.append("")

        return "\n".join(text_lines)

    def format_aggregation_result_as_text(self, agg_result: Dict[str, Any],
                                         document_name: str) -> str:
        """Format aggregation results as clean Markdown"""
        agg_type = agg_result.get('type')

        if 'error' in agg_result:
            return f"**Error:** {agg_result['error']}"

        if agg_type == 'count':
            total = agg_result['total']
            filter_desc = agg_result.get('filter_applied', 'no filters')
            per_sheet = agg_result.get('per_sheet', {})

            lines = [f"**Count Result ({filter_desc}):**"]
            lines.append(f"- **Total:** {total} rows")
            if per_sheet:
                lines.append("")
                lines.append("**Per Sheet:**")
                for sheet, count in sorted(per_sheet.items()):
                    lines.append(f"- {sheet}: {count} rows")
            return "\n".join(lines)

        elif agg_type == 'group_by':
            group_col = agg_result.get('group_column', 'Unknown')
            breakdown = agg_result.get('breakdown', [])

            lines = [f"**Breakdown by {group_col}:**"]
            if breakdown:
                for value, count in breakdown:
                    lines.append(f"- **{value}:** {count}")
            return "\n".join(lines)

        elif agg_type == 'sum':
            sum_col = agg_result.get('sum_column', 'Unknown')
            total = agg_result.get('total', 0.0)
            row_count = agg_result.get('row_count', 0)
            per_sheet = agg_result.get('per_sheet', {})

            lines = [f"**Sum of {sum_col}:**"]
            lines.append(f"- **Total:** {total}")
            lines.append(f"- **Rows Summed:** {row_count}")
            if per_sheet:
                lines.append("")
                lines.append("**Per Sheet:**")
                for sheet, count in sorted(per_sheet.items()):
                    lines.append(f"- {sheet}: {count} rows")
            return "\n".join(lines)

        return "Unknown aggregation type"
