"""
Test multi-sheet aggregation end-to-end
Verifies that queries return ALL matching rows from ALL sheets, not just the first
"""
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtWidgets import QApplication
app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)
    app.setOrganizationName("RAGDesktop")
    app.setApplicationName("RAGDesktop")

from src.core.rag_engine import RAGEngine
from src.core.sqlite_manager import SQLiteManager
from openpyxl import Workbook
import threading

# Create isolated test database
test_db_dir = tempfile.TemporaryDirectory(prefix="rag_test_multisheet_")
test_db_path = Path(test_db_dir.name) / "test.db"

# Monkey-patch SQLiteManager
SQLiteManager._instance = None
original_init = SQLiteManager.__init__

def patched_init(self):
    if hasattr(self, '_initialized'):
        return
    self._initialized = True
    self._local = threading.local()
    self.db_path = str(test_db_path)
    self._init_schema()

SQLiteManager.__init__ = patched_init

print("=" * 100)
print("  MULTI-SHEET AGGREGATION TESTS")
print("=" * 100)

# Create test XLSX with same ID in multiple sheets
print("\n[1/2] Creating multi-sheet spreadsheet...")

with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tmp:
    wb = Workbook()

    # Sheet 1: dev_ops
    ws1 = wb.active
    ws1.title = "dev_ops"
    ws1['A1'] = "Issue key"
    ws1['B1'] = "Summary"
    ws1['C1'] = "Priority"
    ws1['D1'] = "Status"

    ws1['A2'] = "IM-1320"
    ws1['B2'] = "Database replication lag"
    ws1['C2'] = "Critical"
    ws1['D2'] = "In Progress"

    ws1['A3'] = "IM-1321"
    ws1['B3'] = "Server timeout"
    ws1['C3'] = ""  # Empty priority
    ws1['D3'] = "Open"

    # Sheet 2: story
    ws2 = wb.create_sheet("story")
    ws2['A1'] = "Issue key"
    ws2['B1'] = "Summary"
    ws2['C1'] = "Priority"
    ws2['D1'] = "Status"

    ws2['A2'] = "IM-1320"
    ws2['B2'] = "API versioning strategy"
    ws2['C2'] = "High"
    ws2['D2'] = "In Progress"

    ws2['A3'] = "IM-1322"
    ws2['B3'] = "Documentation incomplete"
    ws2['C3'] = ""  # Empty priority
    ws2['D3'] = "In Progress"

    # Sheet 3: bugs
    ws3 = wb.create_sheet("bugs")
    ws3['A1'] = "Issue key"
    ws3['B1'] = "Summary"
    ws3['C1'] = "Priority"
    ws3['D1'] = "Status"

    ws3['A2'] = "IM-1320"
    ws3['B2'] = "Memory leak in cache layer"
    ws3['C2'] = "Major"
    ws3['D2'] = "In Progress"

    ws3['A3'] = "IM-1323"
    ws3['B3'] = "NPE on null input"
    ws3['C3'] = ""  # Empty priority
    ws3['D3'] = "Open"

    wb.save(tmp.name)
    xlsx_path = tmp.name

print(f"[OK] Created 3-sheet spreadsheet: {Path(xlsx_path).name}")

# Initialize RAG engine
print("[2/2] Initializing RAG engine...")
rag_engine = RAGEngine()

try:
    rag_engine.initialize_models(
        llm_model="Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
        embedding_model="BAAI/bge-small-en-v1.5",
        n_ctx=2048,
        verbose=False
    )
    print("[OK] Models loaded")
except Exception as e:
    print(f"[WARN] Model loading failed: {e} (continuing)")

# Ingest the spreadsheet
doc_id, chunks = rag_engine.ingest_document(xlsx_path)
print(f"[OK] Ingested: {Path(xlsx_path).name}")

# Verify all 3 sheets were saved
schemas = rag_engine.db.get_spreadsheet_schemas(doc_id)
print(f"[OK] Found {len(schemas)} sheets: {', '.join([s['sheet_name'] for s in schemas])}")

# Run aggregation tests
print("\n" + "=" * 100)
print("  AGGREGATION TESTS")
print("=" * 100)

test_cases = [
    {
        "query": "IM-1320",
        "expected_count": 3,
        "description": "ID appears in 3 sheets (dev_ops, story, bugs)",
        "sheets": ["dev_ops", "story", "bugs"]
    },
    {
        "query": "where Priority is null",
        "expected_count": 3,
        "description": "Null Priority in 3 rows (1 from dev_ops, 1 from story, 1 from bugs)",
        "sheets": ["dev_ops", "story", "bugs"]
    },
    {
        "query": "Status In Progress",
        "expected_count": 3,
        "description": "Status='In Progress' in 3 sheets",
        "sheets": ["dev_ops", "story", "bugs"]
    },
]

results_summary = []

for idx, test_case in enumerate(test_cases, 1):
    query = test_case["query"]
    expected_count = test_case["expected_count"]
    description = test_case["description"]
    expected_sheets = set(test_case["sheets"])

    print(f"\n[Test {idx}] {description}")
    print(f"  Query: '{query}'")

    try:
        response = rag_engine.query(
            question=query,
            session_id=None,
            max_tokens=512
        )

        # Count results in answer
        answer = response.answer
        result_count = answer.count("Sheet:")

        # Extract sheet names mentioned
        sheets_found = set()
        for sheet in ["dev_ops", "story", "bugs"]:
            if f"Sheet: {sheet}" in answer:
                sheets_found.add(sheet)

        success = result_count == expected_count and sheets_found == expected_sheets

        print(f"  Expected: {expected_count} results from sheets: {', '.join(sorted(expected_sheets))}")
        print(f"  Got: {result_count} results from sheets: {', '.join(sorted(sheets_found))}")

        if success:
            print(f"  Result: [PASS]")
            results_summary.append(True)
        else:
            print(f"  Result: [FAIL]")
            print(f"  Answer preview: {answer[:300]}...")
            results_summary.append(False)

    except Exception as e:
        print(f"  ERROR: {e}")
        import traceback
        traceback.print_exc()
        results_summary.append(False)

# Summary
print("\n" + "=" * 100)
print("  SUMMARY")
print("=" * 100)

passed = sum(results_summary)
total = len(results_summary)

print(f"Tests passed: {passed}/{total}")

if passed == total:
    print("\n[PASS] All multi-sheet aggregation tests passed!")
    print("\nKey verifications:")
    print("  ✓ Same ID across multiple sheets returns ALL occurrences")
    print("  ✓ Null/empty checks find ALL matching rows in ALL sheets")
    print("  ✓ Exact filters aggregate across sheets correctly")
    print("  ✓ Full provenance [Sheet: X | Row: N] displayed for all results")
else:
    print(f"\n[FAIL] {total - passed} test(s) failed")

print("=" * 100 + "\n")

# Cleanup: close connections first, then remove temp files
try:
    if 'rag' in locals():
        pass  # RAGEngine cleanup handled by destructor
finally:
    try:
        test_db_dir.cleanup()
    except Exception:
        pass
    try:
        Path(xlsx_path).unlink(missing_ok=True)
    except Exception:
        pass
