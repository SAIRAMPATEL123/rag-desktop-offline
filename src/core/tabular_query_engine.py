"""
Tabular Query Engine - Deterministic filtering for spreadsheet queries
Handles exact value matching, null checks, ID lookups, and row provenance
"""
import json
import re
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
        Detect if question is a pure tabular filter/null query
        """
        lower_q = question.lower().strip()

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

        for pattern in null_patterns + exact_patterns:
            if re.search(pattern, lower_q, re.IGNORECASE):
                return True

        return False

    def extract_filter_intents(self, question: str) -> List[Dict[str, Any]]:
        """
        Extract ALL filter conditions from question (supports multi-condition)
        Returns list of: {'type': 'null'|'exact'|'id', 'column': str, 'value': str}

        Supports natural phrasing:
        - "Show bugs with Status QA Completed"
        - "bugs where Priority is null"
        - "issues where Assignee is empty"
        - "bugs with Status QA Completed and Priority Major"
        - Exact ID lookups like "IM-1320"
        """
        lower_q = question.lower().strip()
        intents = []
        processed_columns = set()

        # 1. Null/empty check patterns: "where <col> is null/empty" or just "<col> is null/empty"
        # This should NOT match "is" as part of column name
        for match in re.finditer(r'(?:where|with)\s+(\w+)\s+(?:is\s+)?(null|empty|blank|missing)\b', lower_q, re.IGNORECASE):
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
        # Capture: "where status is qa completed", "with status = qa completed"
        # Only match single-word column names with operators to avoid ambiguity
        for match in re.finditer(r'(?:where|with)\s+(\w+)\s+(?:is|=|equals?)\s+([^\s,;?]+(?:\s+[^\s,;?]+)*?)(?:\s+(?:and|,|;|\?)|$)', lower_q, re.IGNORECASE):
            column = match.group(1).strip()
            value = match.group(2).strip()
            value = re.sub(r'\s+(and|,|;|with)\s*$', '', value, flags=re.IGNORECASE).strip()
            col_key = column.lower()
            if value and col_key not in processed_columns:
                intents.append({
                    'type': 'exact',
                    'column': column,
                    'value': value
                })
                processed_columns.add(col_key)

        # 3. Exact value matches WITHOUT operators: "with <col> <value>"
        # This handles: "with Status QA Completed", "bugs with Status QA Completed and Priority Major"
        for match in re.finditer(r'with\s+(\w+)\s+([^\s,;?]+(?:\s+[^\s,;?]+)*?)(?:\s+(?:and|,|;|\?)|$)', lower_q, re.IGNORECASE):
            column = match.group(1).strip()
            value = match.group(2).strip()
            value = re.sub(r'\s+(and|with)\s*$', '', value, flags=re.IGNORECASE).strip()
            col_key = column.lower()
            if value and col_key not in processed_columns:
                intents.append({
                    'type': 'exact',
                    'column': column,
                    'value': value
                })
                processed_columns.add(col_key)

        # 4. Multi-condition "and" connector: extract additional filters after "and"
        # Look for: "and <col> <value>" or "and with <col> <value>" after first filter
        for match in re.finditer(r'and\s+(?:with\s+)?(\w+)\s+([^\s,;?]+(?:\s+[^\s,;?]+)*?)(?:\s+(?:and|,|;|\?)|$)', lower_q, re.IGNORECASE):
            column = match.group(1).strip()
            value = match.group(2).strip()
            value = re.sub(r'\s+(and|with)\s*$', '', value, flags=re.IGNORECASE).strip()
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
