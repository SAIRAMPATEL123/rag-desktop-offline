"""
Test Query Decomposer - Compound query splitting and routing
Tests decomposition logic, non-splitting guards, and multi-route orchestration
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from PyQt6.QtWidgets import QApplication
app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)
    app.setOrganizationName("RAGDesktop")
    app.setApplicationName("RAGDesktop")

from src.core.query_decomposer import QueryDecomposer
from src.core.sqlite_manager import SQLiteManager

print("=" * 80)
print("  QUERY DECOMPOSER TESTS")
print("=" * 80)

db = SQLiteManager()
decomposer = QueryDecomposer(db)

# Test 1: Compound query splitting with "and what is"
print("\n" + "=" * 80)
print("TEST 1: Compound query splitting - 'and what is' connector")
print("=" * 80)

question1 = "Give me all bugs where Resolution is empty and what is the sabbatical policy?"
result1 = decomposer.decompose(question1)

print(f"Input: {question1}")
print(f"[OK] Decomposed into {len(result1)} sub-queries")

for i, sub in enumerate(result1):
    print(f"[OK] Part {i+1}: '{sub['text']}'")
    print(f"     Type: {sub['type']}, Intent: {sub['intent']}")

if len(result1) == 2:
    print("[PASS] Correctly split into 2 sub-queries")
else:
    print(f"[FAIL] Expected 2 sub-queries, got {len(result1)}")

# Test 2: Non-splitting guard - single tabular filter
print("\n" + "=" * 80)
print("TEST 2: Non-splitting guard - 'and' within single tabular filter")
print("=" * 80)

question2 = "Show bugs with Status QA Completed and Priority Medium"
result2 = decomposer.decompose(question2)

print(f"Input: {question2}")
print(f"[OK] Decomposed into {len(result2)} sub-query/queries")

for i, sub in enumerate(result2):
    print(f"[OK] Part {i+1}: '{sub['text']}'")
    print(f"     Type: {sub['type']}, Intent: {sub['intent']}")

if len(result2) == 1:
    print("[PASS] Correctly kept as single query (no split)")
else:
    print(f"[FAIL] Expected 1 query, got {len(result2)}")

# Test 3: Semicolon separator
print("\n" + "=" * 80)
print("TEST 3: Semicolon separator splits into independent questions")
print("=" * 80)

question3 = "List all users with Degree BTech; What is the vacation policy?"
result3 = decomposer.decompose(question3)

print(f"Input: {question3}")
print(f"[OK] Decomposed into {len(result3)} sub-queries")

if len(result3) == 2:
    print("[PASS] Correctly split on semicolon")
else:
    print(f"[FAIL] Expected 2 sub-queries, got {len(result3)}")

# Test 4: Multiple questions (multiple "?")
print("\n" + "=" * 80)
print("TEST 4: Multiple questions split correctly")
print("=" * 80)

question4 = "Who is assigned to bug BUG-001? What is the status?"
result4 = decomposer.decompose(question4)

print(f"Input: {question4}")
print(f"[OK] Decomposed into {len(result4)} sub-queries")

if len(result4) == 2:
    print("[PASS] Correctly split on multiple questions")
else:
    print(f"[FAIL] Expected 2 sub-queries, got {len(result4)}")

# Test 5: Classification - Tabular exact
print("\n" + "=" * 80)
print("TEST 5: Classification - Tabular exact filter detection")
print("=" * 80)

test_questions = [
    ("bugs where Resolution is empty", "tabular_exact"),
    ("users with degree BTech", "tabular_exact"),
    ("what is the company policy on sabbaticals", "rag_semantic"),
    ("explain the process for onboarding", "rag_semantic"),
]

for q, expected_type in test_questions:
    classified_type = decomposer._classify_question(q)
    status = "[OK]" if classified_type == expected_type else "[FAIL]"
    print(f"{status} '{q}'")
    print(f"     Expected: {expected_type}, Got: {classified_type}")

passed_classifications = sum(
    1 for q, expected in test_questions
    if decomposer._classify_question(q) == expected
)

if passed_classifications == len(test_questions):
    print("[PASS] All classifications correct")
else:
    print(f"[FAIL] {passed_classifications}/{len(test_questions)} classifications correct")

# Test 6: Intent extraction
print("\n" + "=" * 80)
print("TEST 6: Intent extraction from questions")
print("=" * 80)

intent_questions = [
    ("bugs where status is empty", "null_check"),
    ("show all bugs", "list_filter"),
    ("users with degree BTech", "exact_filter"),
]

for q, expected_intent in intent_questions:
    intent = decomposer._extract_intent(q)
    status = "[OK]" if intent == expected_intent else "[FAIL]"
    print(f"{status} '{q}'")
    print(f"     Expected: {expected_intent}, Got: {intent}")

# Test 7: "and also" connector
print("\n" + "=" * 80)
print("TEST 7: 'and also' connector detection")
print("=" * 80)

question7 = "List all issues in progress and also what is the release schedule?"
result7 = decomposer.decompose(question7)

print(f"Input: {question7}")
print(f"[OK] Decomposed into {len(result7)} sub-queries")

if len(result7) == 2:
    print("[PASS] Correctly split on 'and also'")
    for i, sub in enumerate(result7):
        print(f"     Part {i+1}: {sub['text']}")
else:
    print(f"[FAIL] Expected 2 sub-queries, got {len(result7)}")

# Test 8: "and please" connector
print("\n" + "=" * 80)
print("TEST 8: 'and please' connector detection")
print("=" * 80)

question8 = "Show bugs with status in progress and please explain the escalation process"
result8 = decomposer.decompose(question8)

print(f"Input: {question8}")
print(f"[OK] Decomposed into {len(result8)} sub-query/queries")

if len(result8) == 2:
    print("[PASS] Correctly split on 'and please'")
else:
    print(f"[FAIL] Expected 2 sub-queries, got {len(result8)}")

# Test 9: Dependent pronoun guard - prevent splitting on pronouns referring back
print("\n" + "=" * 80)
print("TEST 9: Dependent pronoun guard - pronouns referring to Part 1")
print("=" * 80)

pronoun_test_cases = [
    ("Where does ticket IM-1320 appear, what is its summary, and what is its status?",
     1,
     "Should NOT split - 'its' refers back to IM-1320"),

    ("Which bug is about ROKU tax refund, and what is its status and assignee?",
     1,
     "Should NOT split - 'its' refers back to the bug"),

    ("Where are all issues with Status Open, what is their priority, and who is assigned?",
     1,
     "Should NOT split - 'their' refers back to issues"),

    ("Show all bugs with Priority Critical and also what is the capital of France?",
     2,
     "SHOULD split - independent question (no pronoun reference)"),

    ("What is ticket IM-1320? Its summary says it is critical.",
     1,
     "Should NOT split - 'Its' at start of second sentence refers back"),

    ("Find the ticket about payment, that one seems urgent.",
     1,
     "Should NOT split - 'that' refers back to the ticket"),
]

print(f"[OK] Testing {len(pronoun_test_cases)} pronoun-dependent cases...\n")

pronoun_pass = 0
for query, expected_parts, description in pronoun_test_cases:
    decomposed = decomposer.decompose(query)
    actual_parts = len(decomposed)

    if actual_parts == expected_parts:
        status = "[PASS]"
        pronoun_pass += 1
    else:
        status = "[FAIL]"

    print(f"{status} '{query[:60]}...'")
    print(f"       Expected: {expected_parts} query/queries, Got: {actual_parts}")
    print(f"       Reason: {description}")
    if actual_parts != expected_parts:
        for i, part in enumerate(decomposed, 1):
            print(f"         Part {i}: {part['text']}")
    print()

if pronoun_pass == len(pronoun_test_cases):
    print(f"[PASS] All {len(pronoun_test_cases)} dependent pronoun tests passed")
else:
    print(f"[FAIL] {len(pronoun_test_cases) - pronoun_pass} test(s) failed")

# Final Summary
print("\n" + "=" * 80)
print("  TEST SUMMARY")
print("=" * 80)
print("[SUCCESS] Query Decomposer tests completed!")
print("Tests verify:")
print("  1. Compound query splitting on 'and what is'")
print("  2. Non-splitting guard for single tabular filters")
print("  3. Semicolon separator")
print("  4. Multiple question splitting")
print("  5. Tabular vs semantic classification")
print("  6. Intent extraction")
print("  7. 'and also' connector")
print("  8. 'and please' connector")
print("  9. Dependent pronoun guard (its, their, that, this, etc.)")
