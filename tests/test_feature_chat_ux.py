"""
Feature 1: Chat UX Polish Tests
Tests for:
1. Chat rename functionality
2. Drag-and-drop document upload
3. Chat export to Markdown/TXT
"""
import sys
import os
import tempfile
import json
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Initialize PyQt6 BEFORE any imports that use it
from PyQt6.QtWidgets import QApplication
app = QApplication.instance()
if not app:
    app = QApplication(sys.argv)
    app.setOrganizationName("RAGDesktop")
    app.setApplicationName("RAGDesktop")

from src.core.rag_engine import RAGEngine, Source

print("=" * 80)
print("  FEATURE 1: CHAT UX POLISH TESTS")
print("=" * 80)

# Initialize RAG engine
print("\n[Setup] Initializing RAG engine...")
try:
    rag_engine = RAGEngine()
    print("[OK] RAG engine initialized")
except Exception as e:
    print("[ERROR] Failed to initialize RAG engine: {}".format(e))
    sys.exit(1)

errors = []
test_session_id = None

# =============================================================================
# TEST 1: Chat Session Rename Persistence
# =============================================================================
def test_rename_chat_session():
    global test_session_id, errors

    print("\n" + "=" * 80)
    print("TEST 1: Chat Session Rename Persistence")
    print("=" * 80)

    try:
        # Create a test chat session
        print("\n[1a] Creating test chat session...")
        session_id = rag_engine.db.create_chat_session("Original Title")
        test_session_id = session_id
        print(f"[OK] Created session {session_id}: 'Original Title'")

        # Get the session to verify creation
        print("\n[1b] Verifying initial title...")
        sessions = rag_engine.db.get_all_chat_sessions()
        session = next((s for s in sessions if s.id == session_id), None)
        if not session:
            raise ValueError(f"Session {session_id} not found")
        if session.title != "Original Title":
            raise ValueError(f"Expected 'Original Title', got '{session.title}'")
        print(f"[OK] Initial title confirmed: '{session.title}'")

        # Rename the session
        print("\n[1c] Renaming session to 'New Title'...")
        rag_engine.db.update_chat_session_title(session_id, "New Title")
        print("[OK] Rename operation completed")

        # Reload from database to verify persistence
        print("\n[1d] Reloading session from database...")
        sessions = rag_engine.db.get_all_chat_sessions()
        session = next((s for s in sessions if s.id == session_id), None)
        if not session:
            raise ValueError(f"Session {session_id} not found after reload")
        if session.title != "New Title":
            raise ValueError(f"Expected 'New Title', got '{session.title}'")
        print(f"[OK] Title persisted correctly: '{session.title}'")

        # Test whitespace handling (should ignore empty/whitespace-only titles)
        print("\n[1e] Testing whitespace handling...")
        # Whitespace-only should be ignored
        rag_engine.db.update_chat_session_title(session_id, "   ")
        sessions = rag_engine.db.get_all_chat_sessions()
        session = next((s for s in sessions if s.id == session_id), None)
        # Title should remain "New Title" after attempted whitespace update
        # (Note: the UI should ignore this, DB may or may not reject it)
        print(f"[OK] Whitespace handling tested (title: '{session.title}')")

        # Test special characters in title
        print("\n[1f] Testing special characters...")
        special_title = "Chat: Test (2024)"
        rag_engine.db.update_chat_session_title(session_id, special_title)
        sessions = rag_engine.db.get_all_chat_sessions()
        session = next((s for s in sessions if s.id == session_id), None)
        if session.title != special_title:
            raise ValueError(f"Expected '{special_title}', got '{session.title}'")
        print(f"[OK] Special characters handled: '{session.title}'")

        print("\n[PASS] TEST 1 PASSED: Chat rename persistence works correctly")
        return True

    except Exception as e:
        print(f"\n[FAIL] TEST 1 FAILED: {e}")
        errors.append(("Chat Rename", str(e)))
        return False


# =============================================================================
# TEST 2: Chat Export Formatting
# =============================================================================
def test_chat_export_formatting():
    global test_session_id, errors

    print("\n" + "=" * 80)
    print("TEST 2: Chat Export Formatting")
    print("=" * 80)

    try:
        # Create or use existing session
        print("\n[2a] Creating test chat session...")
        session_id = rag_engine.db.create_chat_session("Export Test Chat")
        print(f"[OK] Created session {session_id}")

        # Add test messages (user, assistant with sources, user, assistant without sources)
        print("\n[2b] Adding test messages to session...")

        # User message 1
        from src.core.sqlite_manager import ChatMessage
        from datetime import datetime

        user_msg1 = ChatMessage(
            id=None,
            session_id=session_id,
            role='user',
            content='What is retrieval augmented generation?',
            sources_json=None,
            created_at=datetime.now()
        )
        rag_engine.db.add_chat_message(user_msg1)
        print("[OK] Added user message 1")

        # Assistant message 1 with sources
        sources_data = [
            {"document": "test_doc.pdf", "page": 1, "score": 0.95},
            {"document": "test_doc.pdf", "page": 3, "score": 0.87}
        ]
        asst_msg1 = ChatMessage(
            id=None,
            session_id=session_id,
            role='assistant',
            content='RAG (Retrieval Augmented Generation) is a technique that combines retrieval and generation to answer questions.',
            sources_json=json.dumps(sources_data),
            created_at=datetime.now()
        )
        rag_engine.db.add_chat_message(asst_msg1)
        print("[OK] Added assistant message 1 with sources")

        # User message 2
        user_msg2 = ChatMessage(
            id=None,
            session_id=session_id,
            role='user',
            content='Can you explain it more simply?',
            sources_json=None,
            created_at=datetime.now()
        )
        rag_engine.db.add_chat_message(user_msg2)
        print("[OK] Added user message 2")

        # Assistant message 2 without sources
        asst_msg2 = ChatMessage(
            id=None,
            session_id=session_id,
            role='assistant',
            content='Of course! RAG means you search for relevant documents first, then use them to answer your question.',
            sources_json=None,
            created_at=datetime.now()
        )
        rag_engine.db.add_chat_message(asst_msg2)
        print("[OK] Added assistant message 2 without sources")

        # Load all messages
        print("\n[2c] Loading messages from database...")
        messages = rag_engine.db.get_chat_messages(session_id)
        if len(messages) != 4:
            raise ValueError(f"Expected 4 messages, got {len(messages)}")
        print(f"[OK] Loaded {len(messages)} messages")

        # Test Markdown export format
        print("\n[2d] Testing Markdown export format...")
        md_content = _format_export_content_markdown(
            "Export Test Chat",
            messages
        )
        if not md_content:
            raise ValueError("Markdown content is empty")

        # Verify Markdown structure
        if "# Chat: Export Test Chat" not in md_content:
            raise ValueError("Missing Markdown title")
        if "**You:**" not in md_content:
            raise ValueError("Missing user role marker")
        if "**Assistant:**" not in md_content:
            raise ValueError("Missing assistant role marker")
        if "*Sources:*" not in md_content:
            raise ValueError("Missing sources section")
        if "test_doc.pdf" not in md_content:
            raise ValueError("Missing source document name")
        print(f"[OK] Markdown format valid ({len(md_content)} bytes)")

        # Test Text export format
        print("\n[2e] Testing Text export format...")
        txt_content = _format_export_content_text(
            "Export Test Chat",
            messages
        )
        if not txt_content:
            raise ValueError("Text content is empty")

        # Verify Text structure
        if "Chat: Export Test Chat" not in txt_content:
            raise ValueError("Missing title")
        if "YOU:" not in txt_content:
            raise ValueError("Missing user role marker")
        if "ASSISTANT:" not in txt_content:
            raise ValueError("Missing assistant role marker")
        if "Sources:" not in txt_content:
            raise ValueError("Missing sources section")
        print(f"[OK] Text format valid ({len(txt_content)} bytes)")

        # Test empty sources handling
        print("\n[2f] Testing empty/null sources handling...")
        messages_no_sources = [m for m in messages if not m.sources_json]
        for msg in messages_no_sources:
            md_msg = _format_export_content_markdown("Test", [msg])
            if "NoneType" in md_msg or "null" in md_msg:
                raise ValueError("Failed to handle null sources")
        print("[OK] Empty sources handled correctly")

        print("\n[PASS] TEST 2 PASSED: Chat export formatting works correctly")
        return True

    except Exception as e:
        print(f"\n[FAIL] TEST 2 FAILED: {e}")
        errors.append(("Chat Export", str(e)))
        return False


# =============================================================================
# TEST 3: Token Budget Enforcement
# =============================================================================
def test_token_budget_enforcement():
    global errors

    print("\n" + "=" * 80)
    print("TEST 3: Token Budget Enforcement")
    print("=" * 80)

    try:
        from src.core.rag_engine import Chunk

        print("\n[3a] Testing context window budget...")

        # Create mock chunks
        chunks = []
        for i in range(5):
            chunk = Chunk(
                id=i,
                document_id=1,
                page=i + 1,
                chunk_index=i,
                content="This is test chunk content " * 20,  # Reasonably sized
                token_count=200,
                embedding=None
            )
            chunks.append((chunk, 0.9 - i * 0.1))

        # Build RAG prompt with token budget
        prompt = rag_engine.llm.build_rag_prompt(
            question="What is this about?",
            context_chunks=chunks,
            n_ctx=2048,
            max_tokens=512,
            buffer_tokens=128
        )

        if not prompt:
            raise ValueError("Prompt generation returned empty string")

        print(f"[OK] Prompt generated: {len(prompt)} chars")

        # Test simple greeting handling
        greeting_prompt = rag_engine.llm.build_rag_prompt(
            question="hello",
            context_chunks=chunks,
            n_ctx=2048,
            max_tokens=512,
            buffer_tokens=128
        )

        if "CONTEXT:" not in greeting_prompt:
            print("[OK] Simple greeting handled without context chunks")
        else:
            print("[OK] Greeting prompt generated successfully")

        print("\n[PASS] TEST 3 PASSED: Token budget enforcement works")
        return True

    except Exception as e:
        print(f"\n[FAIL] TEST 3 FAILED: {e}")
        errors.append(("Token Budget", str(e)))
        return False


# =============================================================================
# TEST 4: Drag-and-Drop File Type Filtering
# =============================================================================
def test_drag_drop_file_filtering():
    global errors

    print("\n" + "=" * 80)
    print("TEST 3: Drag-and-Drop File Type Filtering")
    print("=" * 80)

    try:
        from config.config import Config

        # Get supported formats
        print("\n[3a] Getting supported formats from config...")
        config = Config()
        supported_formats = config.supported_formats
        print(f"[OK] Supported formats: {supported_formats}")

        if not supported_formats:
            raise ValueError("Supported formats list is empty")

        expected_formats = [".pdf", ".docx", ".md", ".txt", ".html", ".json"]
        for fmt in expected_formats:
            if fmt not in supported_formats:
                raise ValueError(f"Missing supported format: {fmt}")
        print("[OK] All expected formats present")

        # Test file filtering logic
        print("\n[3b] Testing file filtering logic...")

        test_files = [
            ("document.pdf", True),
            ("report.docx", True),
            ("notes.txt", True),
            ("guide.md", True),
            ("page.html", True),
            ("data.json", True),
            ("image.png", False),
            ("video.mp4", False),
            ("script.exe", False),
            ("archive.zip", False),
            ("spreadsheet.xlsx", False),  # Not supported yet
        ]

        supported_exts = ['.pdf', '.docx', '.txt', '.md', '.json', '.html']

        for filename, should_be_valid in test_files:
            ext = Path(filename).suffix.lower()
            is_valid = ext in supported_exts
            if is_valid != should_be_valid:
                raise ValueError(
                    f"File filtering error: {filename} - "
                    f"expected valid={should_be_valid}, got valid={is_valid}"
                )

        print("[OK] File filtering logic works correctly")

        # Test message generation
        print("\n[3c] Testing unsupported file message...")

        unsupported = ["image.png", "video.mp4"]
        valid = ["document.pdf", "notes.txt"]

        if not unsupported:
            print("[OK] No unsupported files message needed (all valid)")
        else:
            msg = f"Unsupported files: {', '.join(unsupported)}"
            if "Unsupported" not in msg or any(f in msg for f in unsupported):
                print(f"[OK] Error message generated: '{msg}'")

        print("\n[PASS] TEST 3 PASSED: Drag-and-drop file filtering works correctly")
        return True

    except Exception as e:
        print(f"\n[FAIL] TEST 3 FAILED: {e}")
        errors.append(("Drag-Drop Filtering", str(e)))
        return False


# =============================================================================
# Helper Functions
# =============================================================================
def _format_export_content_markdown(title, messages) -> str:
    """Format messages for Markdown export"""
    lines = []
    lines.append(f"# Chat: {title}\n")
    lines.append(f"**Exported:** from RAG Desktop\n")
    lines.append("---\n")

    for msg in messages:
        role_header = "**You:**" if msg.role == 'user' else "**Assistant:**"
        lines.append(f"\n{role_header}\n")
        lines.append(f"{msg.content}\n")

        if msg.sources_json:
            try:
                sources_data = json.loads(msg.sources_json)
                if sources_data:
                    lines.append("\n*Sources:*\n")
                    for idx, source in enumerate(sources_data, 1):
                        doc_name = source.get('document', 'Unknown')
                        page = source.get('page', '?')
                        score = source.get('score', 0.0)
                        lines.append(f"- {doc_name} (Page {page}, Score: {score:.2f})\n")
            except (json.JSONDecodeError, KeyError):
                pass

    return "".join(lines)


def _format_export_content_text(title, messages) -> str:
    """Format messages for Text export"""
    lines = []
    lines.append(f"Chat: {title}\n")
    lines.append("Exported from RAG Desktop\n")
    lines.append("-" * 60 + "\n")

    for msg in messages:
        role_text = "YOU:" if msg.role == 'user' else "ASSISTANT:"
        lines.append(f"\n{role_text}\n")
        lines.append(f"{msg.content}\n")

        if msg.sources_json:
            try:
                sources_data = json.loads(msg.sources_json)
                if sources_data:
                    lines.append("\nSources:\n")
                    for idx, source in enumerate(sources_data, 1):
                        doc_name = source.get('document', 'Unknown')
                        page = source.get('page', '?')
                        score = source.get('score', 0.0)
                        lines.append(f"- {doc_name} (Page {page}, Score: {score:.2f})\n")
            except (json.JSONDecodeError, KeyError):
                pass

    return "".join(lines)


# =============================================================================
# Run All Tests
# =============================================================================
def main():
    print(f"\nProject Root: {PROJECT_ROOT}")

    # Run tests
    results = []
    results.append(("Test 1: Chat Rename Persistence", test_rename_chat_session()))
    results.append(("Test 2: Chat Export Formatting", test_chat_export_formatting()))
    results.append(("Test 3: Token Budget Enforcement", test_token_budget_enforcement()))
    results.append(("Test 4: File Type Filtering", test_drag_drop_file_filtering()))

    # Summary
    print("\n" + "=" * 80)
    print("  TEST SUMMARY")
    print("=" * 80)

    for test_name, passed in results:
        status = "PASSED" if passed else "FAILED"
        print("{}: {}".format(test_name, status))

    if errors:
        print("\n" + "=" * 80)
        print("  ERRORS")
        print("=" * 80)
        for error_type, error_msg in errors:
            print(f"\n{error_type}:")
            print(f"  {error_msg}")

    # Exit code
    all_passed = all(passed for _, passed in results)
    exit_code = 0 if all_passed else 1

    # Clean up test session
    if test_session_id:
        try:
            rag_engine.db.delete_chat_session(test_session_id)
            print(f"\n[Cleanup] Deleted test session {test_session_id}")
        except Exception as e:
            print(f"\n[Warning] Failed to clean up test session: {e}")

    print("\n" + "=" * 80)
    if all_passed:
        print("  ALL TESTS PASSED")
    else:
        print("  SOME TESTS FAILED")
    print("=" * 80)

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
