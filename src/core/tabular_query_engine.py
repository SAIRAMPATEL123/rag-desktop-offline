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
        return None

    def extract_filter_intents(self, question: str) -> List[Dict[str, Any]]:
        """
        Extract ALL filter conditions from question (supports multi-condition)
        Returns list of: {'type': 'null'|'exact'|'id', 'column': str, 'value': str}

        Supports natural phrasing:
        - "Show bugs with Status QA Completed"
        - "bugs where Priority is null"
        - "issues where Assignee is empty"
        - "bugs have Status QA Completed"
        - "issues have Assignee empty"
        - "bugs with Status QA Completed and Priority Major"
        - Exact ID lookups like "IM-1320"
        """
        lower_q = question.lower().strip()
        # Remove trailing ? for cleaner matching
        lower_q_clean = re.sub(r'\?+\s*$', '', lower_q)
        intents = []
        processed_columns = set()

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
                             sheet_name: str) -> List[Dict[str, Any]]:
        """
        Execute deterministic spreadsheet query with multi-condition support
        Returns all matching rows with row provenance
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
        """
        all_results = []

        # Get all schemas for this document
        schemas = self.db.get_spreadsheet_schemas(document_id)
        if not schemas:
            return []

        # Execute query on each sheet
        for schema in schemas:
            sheet_name = schema['sheet_name']
            sheet_results = self.execute_tabular_query(
                question,
                document_id,
                sheet_name
            )
            if sheet_results:
                # Tag each result with sheet name for provenance
                for result in sheet_results:
                    result['sheet_name'] = sheet_name
                all_results.extend(sheet_results)

        logger.info(f"Multi-sheet query returned {len(all_results)} total rows from {len(schemas)} sheets")
        return all_results

    def execute_count_aggregation(self, question: str, document_id: int) -> Dict[str, Any]:
        """
        Execute COUNT aggregation across ALL sheets
        Handles: "How many bugs have Status QA Completed?" etc.
        Returns: {'type': 'count', 'total': int, 'per_sheet': {sheet_name: count}, 'filter_applied': str}
        """
        filter_intents = self.extract_filter_intents(question)

        # If no filters, run unfiltered COUNT(*) per sheet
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

        # With filters: use standard filtering path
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
                              document_name: str, sheet_name: str = None) -> str:
        """Format tabular results as Markdown with proper structure to prevent PyQt6 collapse"""
        if not results:
            default_sheet = sheet_name or "spreadsheet"
            return f"No matching rows found in `{default_sheet}`."

        # Count total rows and unique sheets
        unique_sheets = set()
        for result in results:
            unique_sheets.add(result.get('sheet_name', sheet_name))

        # Header: show total count and sheets involved
        # Use backticks for filename so PyQt6 recognizes it as code
        text_lines = []

        if len(unique_sheets) > 1:
            sheets_str = ", ".join(sorted(unique_sheets))
            text_lines.append(f"**Found {len(results)} matching row(s) in `{document_name}`** (Sheets: {sheets_str}):")
        else:
            display_sheet = sheet_name or (unique_sheets.pop() if unique_sheets else "spreadsheet")
            text_lines.append(f"**Found {len(results)} matching row(s) in `{document_name}` / `{display_sheet}`:**")

        text_lines.append("")  # Blank line after header

        for result in results:
            row_number = result['row_number']
            row_dict = result['data']
            columns = result['columns']
            result_sheet_name = result.get('sheet_name', sheet_name)

            # Bold provenance header as Markdown (makes it stand out)
            text_lines.append(f"**[{document_name} | Sheet: {result_sheet_name} | Row: {row_number}]**")

            # Format each field as a Markdown bullet point (prevents collapsing)
            # This is crucial: PyQt6 Markdown will collapse plain lines but NOT bullet points
            for col in columns:
                val = row_dict.get(col, '')
                # Clean whole-number floats
                if isinstance(val, float) and val.is_integer():
                    val = int(val)
                if val is not None and str(val).strip():
                    # Use bold column name and bullet point to prevent Markdown collapse
                    text_lines.append(f"- **{col}:** {val}")

            text_lines.append("")  # Blank line between rows (improves readability)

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
