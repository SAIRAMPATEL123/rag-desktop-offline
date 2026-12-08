"""
Spreadsheet Parser - Row-aware Excel/CSV ingestion with zero cross-row bleed
Supports .xlsx (openpyxl), .csv (native), and multi-sheet handling
Schema-agnostic: handles arbitrary columns, types, and edge cases
"""
import csv
import json
import math
from datetime import datetime, date, time
from decimal import Decimal
from pathlib import Path
from typing import List, Tuple, Dict, Any, Optional
from loguru import logger


def _normalize_cell_value(val: Any) -> Any:
    """
    Convert any cell value to JSON-safe primitive
    Handles datetime, Decimal, NaN, bytes, and edge cases
    """
    if val is None:
        return None

    # datetime / date / time
    if isinstance(val, datetime):
        if val.hour == 0 and val.minute == 0 and val.second == 0:
            return val.strftime("%Y-%m-%d")
        return val.isoformat()
    elif isinstance(val, date):
        return val.strftime("%Y-%m-%d")
    elif isinstance(val, time):
        return val.isoformat()

    # Decimal
    elif isinstance(val, Decimal):
        # Convert to int if whole number, else float
        if val % 1 == 0:
            return int(val)
        return float(val)

    # Float with NaN/Inf
    elif isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
        return val

    # Boolean
    elif isinstance(val, bool):
        return val

    # Bytes
    elif isinstance(val, bytes):
        return val.decode('utf-8', errors='replace')

    # String, int, etc.
    elif isinstance(val, (str, int)):
        return val

    # Fallback: convert to string
    else:
        return str(val)


class SpreadsheetParser:
    """Parse Excel and CSV files into row-aware chunks"""

    def __init__(self, max_rows_per_sheet: int = 5000):
        self.max_rows_per_sheet = max_rows_per_sheet

    def parse_file(self, file_path: str) -> Dict[str, Any]:
        """
        Parse Excel or CSV file and return structured data

        Returns:
            {
                'sheets': [
                    {
                        'name': str,
                        'columns': [str],
                        'rows': [(row_number, {col: val})],
                        'schema_chunk': str
                    }
                ]
            }
        """
        file_path = Path(file_path)
        file_type = file_path.suffix.lower()

        if file_type == '.xlsx':
            return self._parse_xlsx(file_path)
        elif file_type == '.csv':
            return self._parse_csv(file_path)
        else:
            raise ValueError(f"Unsupported file type: {file_type}")

    def _parse_xlsx(self, file_path: Path) -> Dict[str, Any]:
        """Parse XLSX file using openpyxl"""
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise ImportError("openpyxl not installed. Install with: pip install openpyxl")

        sheets = []
        workbook = load_workbook(file_path, read_only=True, data_only=True)

        for sheet_name in workbook.sheetnames:
            sheet = workbook[sheet_name]
            rows_list = []

            # Collect all non-empty rows
            all_rows = []
            for row in sheet.iter_rows(values_only=True):
                if row and any(cell is not None for cell in row):
                    all_rows.append(row)

            if not all_rows:
                continue

            # Detect header row (first row with >= 2 non-empty cells)
            header_row_idx = 0
            for idx, row in enumerate(all_rows):
                non_empty_count = sum(1 for cell in row if cell is not None)
                if non_empty_count >= 2:
                    header_row_idx = idx
                    break

            # Build headers with deduplication and blank name handling
            raw_headers = [str(cell).strip() if cell is not None else "" for i, cell in enumerate(all_rows[header_row_idx])]
            header = []
            seen_headers = {}
            for i, h in enumerate(raw_headers):
                if not h:
                    h = f"Column_{i+1}"
                if h in seen_headers:
                    # Deduplicate: add suffix
                    count = seen_headers[h] + 1
                    seen_headers[h] = count
                    h = f"{h}_{count}"
                else:
                    seen_headers[h] = 0
                header.append(h)

            # Process data rows (skip spacer rows, preserve sparse rows)
            data_start_idx = header_row_idx + 1
            excel_row_number = header_row_idx + 2  # Excel is 1-indexed, +1 for header

            for row_idx in range(data_start_idx, len(all_rows)):
                row_data = all_rows[row_idx]
                excel_row_number = header_row_idx + 2 + (row_idx - data_start_idx)

                # Build row dict (keep sparse rows) with normalized values
                row_dict = {}
                for col_idx, cell_value in enumerate(row_data):
                    if col_idx < len(header):
                        col_name = header[col_idx]
                        # Normalize cell value to JSON-safe type
                        row_dict[col_name] = _normalize_cell_value(cell_value)

                # Skip completely blank rows
                if not any(v is not None and str(v).strip() for v in row_dict.values()):
                    continue

                rows_list.append((excel_row_number, row_dict))

                # Cap rows per sheet
                if len(rows_list) >= self.max_rows_per_sheet:
                    logger.warning(f"Sheet {sheet_name} exceeded {self.max_rows_per_sheet} rows, stopping")
                    break

            # Build schema chunk
            value_counts = {}
            for col in header:
                col_values = {}
                for _, row_dict in rows_list:
                    val = row_dict.get(col)
                    if val is not None:
                        val_str = str(val).strip()
                        if val_str:
                            col_values[val_str] = col_values.get(val_str, 0) + 1

                # Collect low-cardinality (<=20 unique) for schema
                if len(col_values) <= 20:
                    value_counts[col] = col_values

            schema_text = f"Sheet: {sheet_name}\nColumns: {', '.join(header)}\nRows: {len(rows_list)}\n"
            if value_counts:
                schema_text += "\nValue Distribution:\n"
                for col, values in value_counts.items():
                    schema_text += f"  {col}: {', '.join(f'{v}({c})' for v, c in sorted(values.items(), key=lambda x: -x[1])[:10])}\n"

            sheets.append({
                'name': sheet_name,
                'columns': header,
                'rows': rows_list,
                'schema_chunk': schema_text
            })

        workbook.close()
        return {'sheets': sheets}

    def _parse_csv(self, file_path: Path) -> Dict[str, Any]:
        """Parse CSV file with encoding detection"""
        sheets = []

        # Try utf-8-sig first, fallback to latin-1
        for encoding in ['utf-8-sig', 'utf-8', 'latin-1']:
            try:
                with open(file_path, 'r', encoding=encoding, newline='') as f:
                    reader = csv.reader(f)
                    all_rows = list(reader)
                break
            except (UnicodeDecodeError, UnicodeError):
                continue
        else:
            raise ValueError(f"Could not decode CSV file: {file_path}")

        if not all_rows:
            return {'sheets': []}

        # Remove completely empty rows at start
        first_non_empty = 0
        for idx, row in enumerate(all_rows):
            if any(cell.strip() for cell in row):
                first_non_empty = idx
                break

        all_rows = all_rows[first_non_empty:]

        if not all_rows:
            return {'sheets': []}

        # First row with >= 2 non-empty cells is header
        header_row_idx = 0
        for idx, row in enumerate(all_rows):
            non_empty_count = sum(1 for cell in row if cell.strip())
            if non_empty_count >= 2:
                header_row_idx = idx
                break

        # Build headers with deduplication and blank name handling
        raw_headers = [cell.strip() for cell in all_rows[header_row_idx]]
        header = []
        seen_headers = {}
        for i, h in enumerate(raw_headers):
            if not h:
                h = f"Column_{i+1}"
            if h in seen_headers:
                count = seen_headers[h] + 1
                seen_headers[h] = count
                h = f"{h}_{count}"
            else:
                seen_headers[h] = 0
            header.append(h)

        rows_list = []
        data_start_idx = header_row_idx + 1

        for row_idx in range(data_start_idx, len(all_rows)):
            row_data = all_rows[row_idx]
            csv_row_number = header_row_idx + 2 + (row_idx - data_start_idx)

            # Build row dict with normalized values
            row_dict = {}
            for col_idx, cell_value in enumerate(row_data):
                if col_idx < len(header):
                    col_name = header[col_idx]
                    # Normalize and strip
                    row_dict[col_name] = _normalize_cell_value(cell_value.strip() if cell_value else None)

            # Skip completely blank rows
            if not any(v for v in row_dict.values()):
                continue

            rows_list.append((csv_row_number, row_dict))

            # Cap rows
            if len(rows_list) >= self.max_rows_per_sheet:
                logger.warning(f"CSV exceeded {self.max_rows_per_sheet} rows, stopping")
                break

        # Build schema chunk
        value_counts = {}
        for col in header:
            col_values = {}
            for _, row_dict in rows_list:
                val = row_dict.get(col, '')
                if val:
                    col_values[val] = col_values.get(val, 0) + 1

            if len(col_values) <= 20:
                value_counts[col] = col_values

        schema_text = f"Sheet: {file_path.stem}\nColumns: {', '.join(header)}\nRows: {len(rows_list)}\n"
        if value_counts:
            schema_text += "\nValue Distribution:\n"
            for col, values in value_counts.items():
                schema_text += f"  {col}: {', '.join(f'{v}({c})' for v, c in sorted(values.items(), key=lambda x: -x[1])[:10])}\n"

        sheets.append({
            'name': file_path.stem,
            'columns': header,
            'rows': rows_list,
            'schema_chunk': schema_text
        })

        return {'sheets': sheets}

    def serialize_rows_as_chunks(self, sheets_data: List[Dict[str, Any]],
                                 filename: str) -> List[Tuple[str, Dict[str, Any]]]:
        """
        Convert parsed sheets into 1-chunk-per-row + 1-schema-chunk-per-sheet

        Returns:
            [(chunk_text, metadata), ...]
        """
        chunks = []

        for sheet_info in sheets_data:
            sheet_name = sheet_info['name']
            columns = sheet_info['columns']
            rows = sheet_info['rows']

            # 1. Add schema chunk
            schema_chunk = sheet_info['schema_chunk']
            metadata = {
                'chunk_type': 'table_schema',
                'sheet_name': sheet_name,
                'filename': filename
            }
            chunks.append((schema_chunk, metadata))

            # 2. Add one chunk per row
            for row_number, row_dict in rows:
                # Format row as "Col1: Val1 | Col2: Val2 | ..."
                row_parts = []
                for col in columns:
                    val = row_dict.get(col)
                    if val is not None and str(val).strip():
                        row_parts.append(f"{col}: {val}")

                # Build chunk text
                chunk_text = f"[Document: {filename} | Sheet: {sheet_name} | Row: {row_number}]\n"
                chunk_text += " | ".join(row_parts)

                # If single row exceeds 256 tokens, split within row (rare case)
                # For now, assume row fits in chunk

                metadata = {
                    'chunk_type': 'table_row',
                    'sheet_name': sheet_name,
                    'row_number': row_number,
                    'filename': filename,
                    'columns': columns
                }
                chunks.append((chunk_text, metadata))

        return chunks
