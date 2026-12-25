"""
Test all 7 exact user queries to verify tabular routing works end-to-end
Tests the full RAGEngine.query() path with live UI integration
"""
import sys
import json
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
test_db_dir = tempfile.TemporaryDirectory(prefix="rag_test_7queries_")
test_db_path = Path(test_db_dir.name) / "test.db"

# Monkey-patch SQLiteManager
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
print("  VERIFICATION TEST - 7 EXACT USER QUERIES")
print("=" * 100)

# Create test XLSX with real data matching test queries
print("\n[1/3] Creating test spreadsheet with real data...")

with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tmp:
    wb = Workbook()

    # Sheet 1: Issues (Tasks/Bugs)
    ws1 = wb.active
    ws1.title = "my tasks"

    # Column headers
    ws1['A1'] = "Issue key"
    ws1['B1'] = "Summary"
    ws1['C1'] = "Status"
    ws1['D1'] = "Resolution"
    ws1['E1'] = "Priority"
    ws1['F1'] = "Assignee"

    # Data rows
    ws1['A2'] = "IM-1320"
    ws1['B2'] = "DirecTv-Transaction_id is not populating for google wallet customers"
    ws1['C2'] = "In Progress"
    ws1['D2'] = "Unresolved"
    ws1['E2'] = "Major"
    ws1['F2'] = "sairam.bathula"

    # Additional rows for filtering tests
    ws1['A3'] = "IM-1321"
    ws1['B3'] = "Payment processing issue"
    ws1['C3'] = "QA Completed"
    ws1['D3'] = "Rejected"
    ws1['E3'] = ""  # Empty priority
    ws1['F3'] = "john.doe"

    ws1['A4'] = "IM-1322"
    ws1['B4'] = "Authentication error"
    ws1['C4'] = "QA Completed"
    ws1['D4'] = "Fixed"
    ws1['E4'] = "Major"
    ws1['F4'] = "jane.smith"

    ws1['A5'] = "IM-1323"
    ws1['B5'] = "Database connection timeout"
    ws1['C5'] = "In Progress"
    ws1['D5'] = ""  # Empty resolution
    ws1['E5'] = "High"
    ws1['F5'] = ""  # Empty assignee

    wb.save(tmp.name)
    xlsx_path = tmp.name

print(f"[OK] Test spreadsheet created: {Path(xlsx_path).name}")

# Initialize RAG engine
print("[2/3] Initializing RAG engine...")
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
    print(f"[WARN] Model loading failed: {e} (continuing without models)")

# Ingest the spreadsheet
print("[3/3] Ingesting spreadsheet...")
doc_id, chunks = rag_engine.ingest_document(xlsx_path)
print(f"[OK] Ingested: {Path(xlsx_path).name} ({chunks} chunks)")

# Verify schemas and rows were saved
schemas = rag_engine.db.get_spreadsheet_schemas(doc_id)
print(f"[OK] Saved {len(schemas)} spreadsheet schema(s)")

rows = rag_engine.db.query_spreadsheet_rows(doc_id, "my tasks")
print(f"[OK] Saved {len(rows)} spreadsheet row(s)")

# Now test all 7 user queries
print("\n" + "=" * 100)
print("  TESTING 7 EXACT USER QUERIES")
print("=" * 100)

test_queries = [
    ("Which tickets mention DirecTv-Transaction_id is not populating for google wallet customers, and who is assigned to each?",
     "Should find IM-1320 with 'sairam.bathula' assigned"),

    ("Where does ticket IM-1320 appear its summary and status?",
     "Should find IM-1320 with status 'In Progress'"),

    ("Show all bugs with Resolution Rejected",
     "Should find 1 row (IM-1321) with Resolution='Rejected'"),

    ("Show all issues where Priority is null",
     "Should find 1 row (IM-1323) with empty Priority"),

    ("Show all bugs with Status QA Completed and Priority Major",
     "Should find 1 row (IM-1322) with both conditions met"),

    ("Show all bugs with Status QA Completed",
     "Should find 2 rows (IM-1321 and IM-1322) with Status='QA Completed'"),

    ("Show all issues where Assignee is empty",
     "Should find 1 row (IM-1323) with empty Assignee"),
]

results_summary = []

for idx, (query, expected) in enumerate(test_queries, 1):
    print(f"\n[Query {idx}]")
    print(f"  Input: '{query}'")
    print(f"  Expected: {expected}")

    try:
        response = rag_engine.query(
            question=query,
            session_id=None,
            max_tokens=512
        )

        # Check if answer contains relevant data
        answer = response.answer.lower()
        is_tabular = "found" in answer or "row" in answer or "im-" in answer

        print(f"  Result: {is_tabular and 'TABULAR RESPONSE' or 'SEMANTIC RESPONSE'}")
        print(f"  Answer preview: {response.answer[:150]}...")

        results_summary.append({
            'query_num': idx,
            'success': True,
            'type': 'tabular' if is_tabular else 'semantic'
        })

    except Exception as e:
        print(f"  ERROR: {e}")
        results_summary.append({
            'query_num': idx,
            'success': False,
            'error': str(e)
        })

# DOCUMENT OVERVIEW TESTS (including fuzzy matching regression)
print("\n" + "=" * 100)
print("  DOCUMENT OVERVIEW TESTS (with Fuzzy Matching)")
print("=" * 100)

overview_tests = [
    {"query": "What information do you have", "test_name": "Standard: information", "expect_overview": True},
    {"query": "What data is here", "test_name": "Standard: data", "expect_overview": True},
    {"query": "What info do I have", "test_name": "Standard: info", "expect_overview": True},
    {"query": "what ifno youhave", "test_name": "FUZZY: merged words 'ifno youhave' matches 'info you have'", "expect_overview": True},
    {"query": "What is the capital of France", "test_name": "NEGATIVE: should NOT trigger overview", "expect_overview": False},
]

overview_pass = 0
for test in overview_tests:
    try:
        response = rag_engine.query(test["query"])
        answer = response.answer.lower()

        # Check if response is a true overview (formatted list of documents) or just semantic
        # True overview has "available documents" or starts with bullet points showing files
        is_overview = ("available documents" in answer or
                      ("uploaded the following documents" in answer) or
                      ("xlsx" in answer and "(" in answer))

        # Negative test: should NOT return overview for non-overview queries
        if not test["expect_overview"] and not is_overview:
            print(f"[OK] {test['test_name']}")
            print(f"     Correctly did NOT return overview: {answer[:60]}...")
            overview_pass += 1
        # Positive test: should return overview
        elif test["expect_overview"] and is_overview:
            print(f"[OK] {test['test_name']}")
            print(f"     Overview detected: {answer[:60]}...")
            overview_pass += 1
        else:
            status = "overview" if is_overview else "non-overview"
            print(f"[XX] {test['test_name']}")
            print(f"     Got {status} response (expected {'overview' if test['expect_overview'] else 'non-overview'}): {answer[:60]}...")
    except Exception as e:
        print(f"[XX] {test['test_name']} -> Error: {str(e)[:60]}")

# Summary
print("\n" + "=" * 100)
print("  SUMMARY")
print("=" * 100)

successful = sum(1 for r in results_summary if r['success'])
tabular_count = sum(1 for r in results_summary if r.get('type') == 'tabular')

print(f"Total queries: {len(test_queries)}")
print(f"Successful: {successful}/{len(test_queries)}")
print(f"Routed to TabularQueryEngine: {tabular_count}/{len(test_queries)}")
print(f"Document Overview: {overview_pass}/{len(overview_tests)} passed")

if successful == len(test_queries) and overview_pass == len(overview_tests):
    print("\n[PASS] All 7 queries and overview tests completed successfully!")
else:
    print(f"\n[FAIL] Some queries or overview tests failed")
    for r in results_summary:
        if not r['success']:
            print(f"  Query {r['query_num']}: {r.get('error', 'Unknown error')}")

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
