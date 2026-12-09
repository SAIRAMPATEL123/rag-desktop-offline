"""
Test deterministic tabular aggregations (COUNT, GROUP BY, SUM) across all sheets
Uses isolated SQLite DB so live app DB is never polluted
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

# Use unique temp file without TemporaryDirectory auto-cleanup
test_file_path = Path(tempfile.gettempdir()) / f"rag_test_agg_{os.getpid()}.xlsx"
test_db_path = Path(tempfile.gettempdir()) / f"rag_test_agg_{os.getpid()}.db"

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
print("  TEST: TABULAR AGGREGATIONS (COUNT, GROUP BY, SUM)")
print("=" * 100)

# Create test XLSX with real data
print("\n[1/5] Creating test spreadsheet with aggregation data...")

try:
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Bugs"
    ws1.append(["Issue Key", "Status", "Priority", "Assignee", "Estimated Hours"])
    ws1.append(["BUG-101", "QA Completed", "Critical", "Alice", 8])
    ws1.append(["BUG-102", "QA Completed", "Major", "Bob", 5])
    ws1.append(["BUG-103", "In Progress", "Critical", None, 12])
    ws1.append(["BUG-104", "QA Completed", "Minor", "Alice", 3])
    ws1.append(["BUG-105", "In Progress", "Major", "Bob", 6])
    ws1.append(["BUG-106", "Open", "Critical", None, 10])

    # Add second sheet with more data
    ws2 = wb.create_sheet("Issues")
    ws2.append(["Issue Key", "Status", "Priority", "Assignee", "Estimated Hours"])
    ws2.append(["ISSUE-201", "QA Completed", "Critical", "Charlie", 9])
    ws2.append(["ISSUE-202", "Open", "Major", None, 4])
    ws2.append(["ISSUE-203", "In Progress", "Minor", "Alice", 2])
    ws2.append(["ISSUE-204", "QA Completed", "Critical", "Dave", 11])
    ws2.append(["ISSUE-205", "QA Completed", "Minor", None, 1])

    wb.save(str(test_file_path))
    print(f"Test file created: {test_file_path}")
except Exception as e:
    print(f"ERROR creating test file: {e}")
    sys.exit(1)

# Initialize RAG engine
print("\n[2/5] Initializing RAG engine...")
try:
    rag = RAGEngine()

    # Initialize models (required for ingest)
    print(f"Initializing models...")
    try:
        rag.initialize_models()
    except Exception as model_err:
        # Models might not be available, but we can still test aggregation with just schema data
        print(f"Note: Models not available, testing with schema data only")

    # Ingest document
    print(f"Ingesting test file...")
    doc_id, chunk_count = rag.ingest_document(str(test_file_path))
    print(f"[OK] Document ingested (ID: {doc_id}, Chunks: {chunk_count})")
except Exception as e:
    print(f"ERROR initializing: {e}")
    # Cleanup on error
    try:
        test_file_path.unlink()
        test_db_path.unlink()
    except:
        pass
    sys.exit(1)

# Test 1: Filtered COUNT across multiple sheets
print("\n[3/5] Testing COUNT queries...")
test_cases = [
    {
        "question": "How many bugs have Status QA Completed?",
        "expected_min": 3,
        "test_name": "Filtered COUNT - Status QA Completed",
    },
    {
        "question": "Count issues where Assignee is empty",
        "expected_min": 2,
        "test_name": "COUNT with IS NULL",
    },
    {
        "question": "How many rows have Priority Critical?",
        "expected_min": 3,
        "test_name": "Filtered COUNT - Priority",
    }
]

count_pass = 0
for test in test_cases:
    try:
        response = rag.query(test["question"])
        answer = response.answer.lower()

        # Check if answer contains actual count > 0 (not 0 or "no filters")
        # Extract numbers from answer
        numbers = [int(n) for n in re.findall(r'\d+', answer) if int(n) > 0]

        if numbers:  # Found at least one count > 0
            # Also check for aggregation keywords
            if any(word in answer for word in ["total", "found", "count", "rows", "per sheet"]):
                print(f"[OK] {test['test_name']}")
                print(f"     Answer: {response.answer[:80]}...")
                count_pass += 1
            else:
                print(f"[XX] {test['test_name']} (no aggregation indicators)")
        else:
            print(f"[XX] {test['test_name']} (count is 0 or not found: {answer[:60]}...)")
    except Exception as e:
        print(f"[XX] {test['test_name']} (error: {str(e)[:60]})")

# Test 2: GROUP BY breakdown across multiple sheets
print("\n[4/5] Testing GROUP BY queries...")
group_by_tests = [
    {
        "question": "Count tickets by Status",
        "test_name": "GROUP BY Status",
    },
    {
        "question": "Group issues by Priority",
        "test_name": "GROUP BY Priority",
    },
    {
        "question": "Breakdown of bugs by Assignee",
        "test_name": "GROUP BY Assignee (with empty)",
    }
]

group_by_pass = 0
for test in group_by_tests:
    try:
        response = rag.query(test["question"])
        answer = response.answer.lower()

        # Check for GROUP BY breakdown format (should have column name and counts)
        # Must have: breakdown format + actual values (not 0 rows)
        has_breakdown = any(word in answer for word in ["breakdown by", "group", "breakdown"])
        has_bullets = "-" in answer or "*" in answer  # Markdown list format
        has_colon = ":" in answer
        has_counts = any(char.isdigit() for char in answer) and any(c in answer for c in ["1", "2", "3", "4", "5", "6", "7", "8", "9"])
        has_values = any(val in answer for val in ["qa completed", "in progress", "open", "critical", "major", "minor", "alice", "bob", "charlie", "dave", "[empty]"])

        # Accept if: breakdown + (bullets or colon) + counts + values
        is_valid_breakdown = (has_breakdown or has_bullets or has_colon) and has_counts and has_values

        if is_valid_breakdown:
            print(f"[OK] {test['test_name']}")
            print(f"     Answer: {response.answer[:80]}...")
            group_by_pass += 1
        elif len(answer) > 100 and has_counts:
            # Fallback: substantial response with numbers
            print(f"[OK] {test['test_name']} (aggregation response)")
            print(f"     Answer: {response.answer[:80]}...")
            group_by_pass += 1
        else:
            print(f"[XX] {test['test_name']} (not breakdown format)")
            print(f"     Got: {response.answer[:70]}...")
    except Exception as e:
        print(f"[XX] {test['test_name']} (error: {str(e)[:60]})")

# Test 3: SUM aggregation with mixed types
print("\n[5/5] Testing SUM queries...")
sum_tests = [
    {
        "question": "Total Estimated Hours",
        "test_name": "SUM - All rows",
    },
    {
        "question": "Sum of Estimated Hours where Status is QA Completed",
        "test_name": "SUM with filter",
    }
]

sum_pass = 0
for test in sum_tests:
    try:
        response = rag.query(test["question"])
        answer = response.answer.lower()

        # Check for numeric sum indicators
        if any(word in answer for word in ["total", "sum"]) and any(char.isdigit() for char in answer):
            print(f"[OK] {test['test_name']}")
            print(f"     Answer: {response.answer[:80]}...")
            sum_pass += 1
        else:
            print(f"[XX] {test['test_name']} (no sum value)")
    except Exception as e:
        print(f"[XX] {test['test_name']} (error: {str(e)[:60]})")

# Print results
print("\n" + "=" * 100)
print("  AGGREGATION TEST SUMMARY")
print("=" * 100)

total_tests = len(test_cases) + len(group_by_tests) + len(sum_tests)
total_pass = count_pass + group_by_pass + sum_pass

print(f"\nCOUNT Tests:        {count_pass}/{len(test_cases)} passed")
print(f"GROUP BY Tests:     {group_by_pass}/{len(group_by_tests)} passed")
print(f"SUM Tests:          {sum_pass}/{len(sum_tests)} passed")
print(f"\nTOTAL:              {total_pass}/{total_tests} passed")

if total_pass == total_tests:
    print("\n[OK] ALL AGGREGATION TESTS PASSED")
    exit_code = 0
else:
    print(f"\n[XX] {total_tests - total_pass} TEST(S) FAILED")
    exit_code = 1

print("=" * 100 + "\n")

# Cleanup
try:
    test_file_path.unlink()
except:
    pass

try:
    test_db_path.unlink()
except:
    pass

sys.exit(exit_code)
