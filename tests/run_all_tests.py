"""
Unified regression test runner - Compile all Python files and run all test suites
Prints clean summary table with elapsed time per suite and exits with code 0 only if all pass
"""
import sys
import py_compile
import subprocess
import time
from pathlib import Path
from typing import List, Tuple

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

def compile_python_files() -> Tuple[bool, int, int]:
    """
    Compile all Python files under src/, desktop_app/, and tests/
    Returns: (success, total_files, failed_files)
    """
    print("=" * 80)
    print("  STEP 1: COMPILE ALL PYTHON FILES")
    print("=" * 80)

    dirs_to_check = [
        PROJECT_ROOT / "src",
        PROJECT_ROOT / "desktop_app",
        PROJECT_ROOT / "tests",
    ]

    py_files = []
    for directory in dirs_to_check:
        if directory.exists():
            py_files.extend(directory.glob("**/*.py"))

    total_files = len(py_files)
    failed_files = 0
    failed_list = []

    print(f"\nCompiling {total_files} Python files...\n")

    for py_file in sorted(py_files):
        try:
            py_compile.compile(str(py_file), doraise=True)
            print(f"[OK] {py_file.relative_to(PROJECT_ROOT)}")
        except py_compile.PyCompileError as e:
            print(f"[FAIL] {py_file.relative_to(PROJECT_ROOT)}")
            print(f"  Error: {e}")
            failed_files += 1
            failed_list.append(str(py_file.relative_to(PROJECT_ROOT)))

    print()
    if failed_files > 0:
        print(f"[COMPILE FAILED] {failed_files}/{total_files} files had errors")
        for f in failed_list:
            print(f"  - {f}")
        return False, total_files, failed_files
    else:
        print(f"[COMPILE PASSED] All {total_files} files compiled successfully")
        return True, total_files, failed_files


def run_test_suite(test_file: str) -> Tuple[bool, float, str]:
    """
    Run a single test suite and return (success, elapsed_time, output_snippet)
    """
    test_path = PROJECT_ROOT / "tests" / test_file
    if not test_path.exists():
        return False, 0.0, f"Test file not found: {test_file}"

    # Use venv Python if available, otherwise fall back to current interpreter
    venv_python = PROJECT_ROOT / "venv" / "Scripts" / "python.exe"
    python_exe = str(venv_python) if venv_python.exists() else sys.executable

    start_time = time.time()
    try:
        result = subprocess.run(
            [python_exe, str(test_path)],
            capture_output=True,
            text=True,
            timeout=300  # 5 minute timeout per suite
        )
        elapsed = time.time() - start_time

        # Check for success (exit code 0 or test output containing "PASS")
        success = result.returncode == 0
        output = result.stdout + result.stderr

        # Extract last line or summary from output
        lines = output.strip().split('\n')
        summary = lines[-1] if lines else "No output"

        return success, elapsed, summary
    except subprocess.TimeoutExpired:
        elapsed = time.time() - start_time
        return False, elapsed, "TIMEOUT: Test suite exceeded 5 minute limit"
    except Exception as e:
        elapsed = time.time() - start_time
        return False, elapsed, f"ERROR: {str(e)}"


def run_all_tests() -> bool:
    """
    Run all test suites and print summary table
    Returns: True if all pass, False otherwise
    """
    print("\n" + "=" * 80)
    print("  STEP 2: RUN ALL TEST SUITES")
    print("=" * 80)

    # List of test files to run (in consistent order)
    test_files = [
        "test_smoke.py",                 # Smoke test: basic SQLite + FTS5
        "test_rag_accuracy.py",          # F2 Chunking boundaries
        "test_query_decomposer.py",      # Query decomposition
        "test_excel_csv.py",             # Document parsing
        "test_multisheet_aggregation.py", # Multi-sheet aggregations
        "test_7_queries.py",             # End-to-end query pipeline
        "test_tabular_aggregations.py",  # Tabular filtering & person matching
        "test_doc_scoping.py",           # F7 Document scoping (@filename edge cases)
        "test_output_formatting.py",     # R10 Output formatting + F7.1 Natural queries
        "test_e2e_real.py",              # Full end-to-end with real models
    ]

    results = []
    total_time = 0.0

    print(f"\nRunning {len(test_files)} test suites...\n")

    for test_file in test_files:
        print(f"Running {test_file}...")
        success, elapsed, summary = run_test_suite(test_file)
        results.append((test_file, success, elapsed, summary))
        total_time += elapsed
        status = "[PASS]" if success else "[FAIL]"
        print(f"  {status} ({elapsed:.2f}s)")
        print(f"  {summary[:70]}...")
        print()

    # Print summary table
    print("\n" + "=" * 80)
    print("  TEST SUMMARY")
    print("=" * 80)

    # Table header
    print(f"\n{'Test Suite':<40} {'Status':<10} {'Time (s)':<12}")
    print("-" * 62)

    passed = 0
    failed = 0

    for test_file, success, elapsed, _ in results:
        status = "PASS" if success else "FAIL"
        status_symbol = "[OK]" if success else "[XX]"
        print(f"{status_symbol} {test_file:<36} {status:<10} {elapsed:>10.2f}s")
        if success:
            passed += 1
        else:
            failed += 1

    print("-" * 62)
    print(f"{'TOTAL':<40} {passed}/{len(test_files)} passed  {total_time:>10.2f}s")

    # Print detailed failures if any
    if failed > 0:
        print("\n" + "=" * 80)
        print("  FAILURES")
        print("=" * 80)
        for test_file, success, elapsed, summary in results:
            if not success:
                print(f"\n[FAIL] {test_file}")
                print(f"  {summary}")

    print("\n" + "=" * 80)

    # Return success only if all suites passed
    all_passed = failed == 0
    if all_passed:
        print("  [OK] ALL TEST SUITES PASSED")
    else:
        print(f"  [XX] {failed} TEST SUITE(S) FAILED")
    print("=" * 80 + "\n")

    return all_passed


def main():
    """Main entry point"""
    # Step 1: Compile
    compile_ok, total_files, failed_files = compile_python_files()
    if not compile_ok:
        sys.exit(1)

    # Step 2: Run tests
    tests_ok = run_all_tests()

    # Exit with appropriate code
    sys.exit(0 if tests_ok else 1)


if __name__ == "__main__":
    main()
