"""
Test document-scoped chat functionality
Tests RAG isolation, tabular isolation, @filename parsing, and compound query isolation
"""
import sys
import json
import re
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
import os

# Create isolated test database with unique timestamp
import time
unique_id = f"{os.getpid()}_{int(time.time() * 1000)}"
test_db_path = Path(tempfile.gettempdir()) / f"rag_test_scoping_{unique_id}.db"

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
print("  TEST: DOCUMENT-SCOPED CHAT & FILTERING")
print("=" * 100)

# Create test files with overlapping data
print("\n[1/6] Creating test spreadsheets with overlapping keywords...")

# Document A: alpha_tasks.xlsx
test_file_a = Path(tempfile.gettempdir()) / f"alpha_tasks_{os.getpid()}.xlsx"
wb_a = Workbook()
ws_a = wb_a.active
ws_a.title = "Tasks"
ws_a.append(["Task ID", "Status", "Priority", "Assignee"])
ws_a.append(["T-001", "Open", "High", "Alice"])
ws_a.append(["T-002", "In Progress", "Medium", "Bob"])
ws_a.append(["T-003", "Open", "Low", "Charlie"])
wb_a.save(str(test_file_a))

# Document B: beta_issues.xlsx (with SAME column names, overlapping Status values)
test_file_b = Path(tempfile.gettempdir()) / f"beta_issues_{os.getpid()}.xlsx"
wb_b = Workbook()
ws_b = wb_b.active
ws_b.title = "Issues"
ws_b.append(["Task ID", "Status", "Priority", "Assignee"])
ws_b.append(["I-101", "Open", "Critical", "Dave"])
ws_b.append(["I-102", "Open", "High", "Eve"])
ws_b.append(["I-103", "Closed", "Low", "Frank"])
wb_b.save(str(test_file_b))

print(f"Doc A: {test_file_a}")
print(f"Doc B: {test_file_b}")

# Initialize RAG engine
print("\n[2/6] Initializing RAG engine...")
try:
    rag = RAGEngine()
    rag.initialize_models()

    # Ingest both documents
    print("Ingesting Document A...")
    doc_a_id, _ = rag.ingest_document(str(test_file_a))
    print(f"  Doc A ID: {doc_a_id}")

    print("Ingesting Document B...")
    doc_b_id, _ = rag.ingest_document(str(test_file_b))
    print(f"  Doc B ID: {doc_b_id}")
except Exception as e:
    print(f"ERROR: {e}")
    sys.exit(1)

# TEST 1: Tabular isolation - COUNT with document_ids=[A]
print("\n[3/6] Testing TABULAR ISOLATION...")
test_cases = [
    {
        "question": "How many tasks have Status Open?",
        "document_ids": [doc_a_id],
        "expected_count": 2,  # T-001, T-003 from Doc A
        "test_name": "COUNT on Doc A only",
    },
    {
        "question": "How many tasks have Status Open?",
        "document_ids": [doc_b_id],
        "expected_count": 2,  # I-101, I-102 from Doc B
        "test_name": "COUNT on Doc B only",
    },
    {
        "question": "How many tasks have Status Open?",
        "document_ids": None,  # Unscoped
        "expected_count": 4,  # Both docs
        "test_name": "COUNT unscoped (all docs)",
    }
]

tabular_pass = 0
for test in test_cases:
    try:
        response = rag.query(test["question"], document_ids=test["document_ids"])
        answer = response.answer.lower()

        # Extract count from answer - look for "total: X" or "total:** X" pattern (accounting for markdown/line breaks)
        # Remove markdown symbols and normalize
        answer_clean = answer.replace('**', '').replace('\n', ' ')
        total_match = re.search(r'total:?\s*(\d+)', answer_clean)
        if total_match:
            count = int(total_match.group(1))
            if count == test["expected_count"]:
                print(f"[OK] {test['test_name']}")
                print(f"     Got {count} (expected {test['expected_count']})")
                tabular_pass += 1
            else:
                print(f"[XX] {test['test_name']}")
                print(f"     Got {count} (expected {test['expected_count']}): {answer[:70]}")
        else:
            print(f"[XX] {test['test_name']} (no count found)")
            print(f"     Answer: {answer_clean[:70]}")
    except Exception as e:
        print(f"[XX] {test['test_name']} (error: {str(e)[:60]})")

# TEST 2: Empty document_ids
print("\n[4/6] Testing EMPTY DOCUMENT_IDS...")
try:
    response = rag.query("How many tasks?", document_ids=[])
    if "no documents are selected" in response.answer.lower():
        print(f"[OK] Empty document_ids returns no-selection message")
        print(f"     Response: {response.answer[:70]}...")
        tabular_pass += 1
    else:
        print(f"[XX] Empty document_ids should return no-selection message")
        print(f"     Got: {response.answer[:70]}...")
except Exception as e:
    print(f"[XX] Error: {str(e)[:60]}")

# TEST 3: @filename parsing with edge cases (F7)
print("\n[5/6] Testing @FILENAME MENTION PARSING (F7 EDGE CASES)...")

# Create test file with spaces in name for edge case testing
test_file_spaces = Path(tempfile.gettempdir()) / f"my tasks_{os.getpid()}.xlsx"
wb_spaces = Workbook()
ws_spaces = wb_spaces.active
ws_spaces.title = "Tasks"
ws_spaces.append(["Task ID", "Status", "Priority", "Assignee"])
ws_spaces.append(["SP-001", "Open", "High", "Sam"])
wb_spaces.save(str(test_file_spaces))

try:
    doc_spaces_id, _ = rag.ingest_document(str(test_file_spaces))
except:
    doc_spaces_id = None

at_mention_tests = [
    {
        "question": f"@alpha_tasks Count tasks by Status",
        "expected_doc_ids": [doc_a_id],
        "test_name": "@filename basic parsing",
    },
    {
        "question": f"@nonexistent_file What is in here",
        "expected_doc_ids": [],
        "test_name": "@filename unknown graceful handling",
        "should_fail_gracefully": True,
    },
    {
        "question": f"@alpha_tasks @beta_issues Count all tasks",
        "expected_doc_ids": [doc_a_id, doc_b_id],
        "test_name": "@filename multi-doc scope combining",
    }
]

# Add spaces test - filename parsing should work with spaces
if doc_spaces_id:
    at_mention_tests.extend([
        {
            "question": f"@my_tasks Count tasks",
            "expected_doc_ids": [doc_spaces_id],
            "test_name": "@filename with spaces in name (F7 edge case)",
        },
        {
            "question": f"@my tasks Count tasks",
            "expected_doc_ids": [doc_spaces_id],
            "test_name": "@filename literal spaces (F7 edge case)",
        },
        {
            "question": f'@"my tasks_{os.getpid()}.xlsx" Count tasks',
            "expected_doc_ids": [doc_spaces_id],
            "test_name": "@filename quoted with full extension (F7 edge case)",
        },
    ])

at_mention_pass = 0
for test in at_mention_tests:
    try:
        cleaned, doc_ids = rag.query_decomposer.parse_at_mentions(test["question"])

        # Check cleaned question (no @mention)
        has_no_mention = "@" not in cleaned
        # Check doc_ids match
        ids_match = set(doc_ids) == set(test["expected_doc_ids"])

        should_fail = test.get("should_fail_gracefully", False)
        is_optional = test.get("optional", False)

        if should_fail:
            # For graceful handling, just check that it doesn't crash
            print(f"[OK] {test['test_name']} (handled gracefully)")
            print(f"     Cleaned: '{cleaned}', DocIDs: {doc_ids}")
            at_mention_pass += 1
        elif has_no_mention and ids_match:
            print(f"[OK] {test['test_name']}")
            print(f"     Cleaned: '{cleaned}', DocIDs: {doc_ids}")
            at_mention_pass += 1
        else:
            print(f"[XX] {test['test_name']}")
            print(f"     Cleaned: '{cleaned}', DocIDs: {doc_ids}")
    except Exception as e:
        print(f"[XX] {test['test_name']} (error: {str(e)[:60]})")

# TEST 4: GROUP BY isolation
print("\n[6/6] Testing GROUP BY ISOLATION...")
groupby_pass = 0
try:
    response_a = rag.query("Count tasks by Status", document_ids=[doc_a_id])
    response_b = rag.query("Count tasks by Status", document_ids=[doc_b_id])

    # Check responses have correct statuses
    answer_a_lower = response_a.answer.lower()
    answer_b_lower = response_b.answer.lower()

    # Doc A should have: Open (2), In Progress (1)
    # Doc B should have: Open (2), Closed (1)

    has_in_progress_a = "in progress" in answer_a_lower
    has_closed_b = "closed" in answer_b_lower
    has_no_closed_a = "closed" not in answer_a_lower
    has_no_in_progress_b = "in progress" not in answer_b_lower

    if has_in_progress_a and has_closed_b and has_no_closed_a and has_no_in_progress_b:
        print(f"[OK] GROUP BY isolation works")
        print(f"     Doc A contains 'In Progress': {has_in_progress_a}")
        print(f"     Doc B contains 'Closed': {has_closed_b}")
        print(f"     Doc A does NOT contain 'Closed': {has_no_closed_a}")
        print(f"     Doc B does NOT contain 'In Progress': {has_no_in_progress_b}")
        groupby_pass += 1
    else:
        print(f"[XX] GROUP BY isolation failed")
        print(f"     Doc A: {answer_a_lower[:80]}...")
        print(f"     Doc B: {answer_b_lower[:80]}...")
except Exception as e:
    print(f"[XX] GROUP BY isolation (error: {str(e)[:60]})")

# Print summary
print("\n" + "=" * 100)
print("  TEST SUMMARY")
print("=" * 100)

total_tabular = len(test_cases) + 1  # COUNT tests + empty test
total_at_mention = len(at_mention_tests)
total_groupby = 1

total_all = total_tabular + total_at_mention + total_groupby
total_pass = tabular_pass + at_mention_pass + groupby_pass

print(f"\nTABULAR ISOLATION:  {tabular_pass}/{total_tabular} passed")
print(f"@FILENAME PARSING: {at_mention_pass}/{total_at_mention} passed")
print(f"GROUP BY:          {groupby_pass}/{total_groupby} passed")
print(f"\nTOTAL:             {total_pass}/{total_all} passed")

if total_pass == total_all:
    print("\n[OK] ALL DOCUMENT SCOPING TESTS PASSED")
    exit_code = 0
else:
    print(f"\n[XX] {total_all - total_pass} TEST(S) FAILED")
    exit_code = 1

print("=" * 100 + "\n")

# Cleanup
try:
    test_file_a.unlink()
except:
    pass

try:
    test_file_b.unlink()
except:
    pass

try:
    test_db_path.unlink()
except:
    pass

sys.exit(exit_code)
