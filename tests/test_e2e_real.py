"""
End-to-End Real Pipeline Test
Tests the complete RAG lifecycle with real models and real documents
"""
import sys
import os
import tempfile
import threading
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

from src.core.rag_engine import RAGEngine

# Test configuration
# NOTE: Use handbook for E2E testing (better content matching with hard relevance cutoff)
handbook = Path(PROJECT_ROOT) / "tests/data/novagrid_50page_handbook.md"
TEST_FILE = handbook if handbook.exists() else Path(PROJECT_ROOT) / "README.md"

print("=" * 80)
print("  END-TO-END REAL PIPELINE TEST")
print("=" * 80)
print(f"\nProject Root: {PROJECT_ROOT}")
print(f"Test File: {TEST_FILE}")

# Verify test file exists
if not TEST_FILE.exists():
    print(f"\n[ERROR] Test file not found: {TEST_FILE}")
    print("Please update TEST_FILE path in tests/test_e2e_real.py")
    sys.exit(1)

print(f"Test File Size: {TEST_FILE.stat().st_size / 1024:.1f} KB")

# Step counter
step = 0
errors = []

def print_step(title):
    global step
    step += 1
    print(f"\n{'='*80}")
    print(f"  STEP {step}/6: {title}")
    print('='*80)

def print_ok(message):
    print(f"  [OK] {message}")

def print_fail(message):
    global errors
    errors.append(message)
    print(f"  [FAIL] {message}")

def print_info(message):
    print(f"  [INFO] {message}")

# Initialize RAG Engine
try:
    print_step("Initialize RAG Engine & Load Models")

    rag_engine = RAGEngine()
    print_ok("RAGEngine initialized")

    # Try to load models (may fail if models not downloaded)
    try:
        print_info("Loading LLM: Qwen2.5-0.5B-Instruct-Q4_K_M.gguf")
        print_info("Loading Embeddings: BAAI/bge-small-en-v1.5")

        rag_engine.initialize_models(
            llm_model="Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
            embedding_model="BAAI/bge-small-en-v1.5",
            n_ctx=2048,
            verbose=False
        )
        print_ok("Models loaded successfully")
        print_info(f"Embedding dimension: {rag_engine.embeddings.get_embedding_dimension()}")

    except FileNotFoundError as e:
        print_fail(f"Models not found: {e}")
        print_info("Run: python scripts/setup_local_models.py")
        sys.exit(1)

except Exception as e:
    print_fail(f"RAGEngine initialization failed: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Step 2: Ingest Document (or use existing)
try:
    print_step("Ingest Document")

    print_info(f"Ingesting: {TEST_FILE.name}")

    # Check if already ingested
    existing_docs = rag_engine.db.get_all_documents()
    test_file_name = TEST_FILE.name
    existing_doc = next((d for d in existing_docs if d.filename == test_file_name), None)

    if existing_doc:
        doc_id = existing_doc.id
        chunks_count = len(rag_engine.db.get_chunks_by_document(doc_id))
        print_ok(f"Using existing document: ID={doc_id}, Chunks={chunks_count}")
    else:
        progress_updates = []
        def progress_callback(message, progress):
            progress_updates.append((message, progress))
            print_info(f"Progress: {progress*100:.0f}% - {message}")

        doc_id, chunks_count = rag_engine.ingest_document(
            str(TEST_FILE),
            progress_callback=progress_callback
        )

        print_ok(f"Document ingested: ID={doc_id}, Chunks={chunks_count}")

        if chunks_count == 0:
            print_fail("No chunks created - document may be empty")

except Exception as e:
    print_fail(f"Document ingestion failed: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# Step 3: Create Chat Session & Query with Streaming
try:
    print_step("Create Chat Session & Stream Query")

    # Create chat session
    session_id = rag_engine.db.create_chat_session("E2E Test Chat")
    print_ok(f"Chat session created: ID={session_id}")

    # Prepare streaming test
    question = f"What is required before signing a SaaS contract over $25,000 per year?"
    print_info(f"Question: {question}")

    streamed_tokens = []
    def stream_callback(token):
        streamed_tokens.append(token)
        # Print first 10 tokens to show streaming works
        if len(streamed_tokens) <= 10:
            print(f"    Token {len(streamed_tokens)}: '{token}'", end='', flush=True)

    print_info("Starting generation with streaming...")

    response = rag_engine.query(
        question=question,
        session_id=session_id,
        top_k=5,
        temperature=0.3,
        max_tokens=200,
        cancel_event=None,
        stream_callback=stream_callback
    )

    print()  # New line after tokens

    if response.cancelled:
        print_fail("Query was cancelled unexpectedly")
    else:
        print_ok(f"Query completed")
        print_info(f"Answer length: {len(response.answer)} chars")
        print_info(f"Tokens streamed: {len(streamed_tokens)}")
        print_info(f"Sources found: {len(response.sources)}")

        if len(streamed_tokens) == 0:
            print_fail("No tokens were streamed!")

        if len(response.sources) == 0:
            print_fail("No sources found - retrieval may have failed")
        else:
            for i, source in enumerate(response.sources[:3], 1):
                print_info(f"  Source {i}: {source.document} (score: {source.score:.3f})")

        # Show first part of answer
        answer_preview = response.answer[:200] + "..." if len(response.answer) > 200 else response.answer
        print_info(f"Answer preview: {answer_preview}")

except Exception as e:
    print_fail(f"Query failed: {e}")
    import traceback
    traceback.print_exc()

# Step 4: Test Cancel Functionality
try:
    print_step("Test Cancel (Abort After 5 Tokens)")

    # Use a specific handbook question that retrieves relevant chunks
    # (vague questions like "Tell me more details" retrieve 0 chunks, so LLM never runs)
    cancel_question = "Explain all Severity Level 1 (P1) response requirements, post-mortem contents, and escalation chain in detail."

    cancel_event = threading.Event()
    cancelled_tokens = []

    def cancel_callback(token):
        cancelled_tokens.append(token)
        # Cancel after 5 tokens
        if len(cancelled_tokens) == 5:
            print_info(f"Setting cancel flag after {len(cancelled_tokens)} tokens")
            cancel_event.set()

    print_info("Starting generation with cancel flag...")
    print_info(f"Question: {cancel_question[:60]}...")

    response = rag_engine.query(
        question=cancel_question,
        session_id=session_id,
        max_tokens=200,
        cancel_event=cancel_event,
        stream_callback=cancel_callback
    )

    if response.cancelled:
        print_ok(f"Query cancelled successfully after {len(cancelled_tokens)} tokens")
    else:
        print_fail("Query completed without cancellation - cancel may not be working")
        print_info(f"Received {len(cancelled_tokens)} tokens")

except Exception as e:
    print_fail(f"Cancel test failed: {e}")
    import traceback
    traceback.print_exc()

# Step 5: Test Persistence & Delete
try:
    print_step("Test Persistence & Delete")

    # Verify chat exists
    sessions = rag_engine.db.get_all_chat_sessions()
    print_info(f"Chat sessions in DB: {len(sessions)}")

    if session_id:
        messages = rag_engine.db.get_chat_messages(session_id)
        print_ok(f"Chat session {session_id} has {len(messages)} messages")

    # Verify document exists
    documents = rag_engine.db.get_all_documents()
    print_info(f"Documents in DB: {len(documents)}")

    if doc_id:
        chunks = rag_engine.db.get_chunks_by_document(doc_id)
        print_ok(f"Document {doc_id} has {len(chunks)} chunks")

    # Delete chat session
    if session_id:
        rag_engine.db.delete_chat_session(session_id)
        print_ok(f"Chat session {session_id} deleted")

        # Verify deletion
        sessions_after = rag_engine.db.get_all_chat_sessions()
        if len(sessions_after) < len(sessions):
            print_ok("Chat session deletion verified")
        else:
            print_fail("Chat session not deleted from DB")

    # Delete document
    if doc_id:
        chunks_deleted = rag_engine.db.delete_document(doc_id)
        print_ok(f"Document {doc_id} deleted ({chunks_deleted} chunks removed)")

        # Verify deletion
        documents_after = rag_engine.db.get_all_documents()
        if len(documents_after) < len(documents):
            print_ok("Document deletion verified")
        else:
            print_fail("Document not deleted from DB")

except Exception as e:
    print_fail(f"Persistence/delete test failed: {e}")
    import traceback
    traceback.print_exc()

# Step 6: Check for Errors in Logs
try:
    print_step("Check Logs for Errors")

    # Get log file path
    from PyQt6.QtCore import QStandardPaths
    app_data_dir = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation
    )
    log_file = Path(app_data_dir) / "logs" / "desktop_app.log"

    if log_file.exists():
        print_info(f"Log file: {log_file}")

        # Read last 100 lines
        with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
            last_lines = lines[-100:]

        # Check for errors
        error_lines = [l for l in last_lines if 'ERROR' in l.upper() or 'TRACEBACK' in l.upper()]

        if error_lines:
            print_fail(f"Found {len(error_lines)} error lines in logs")
            print_info("Recent errors:")
            for line in error_lines[-5:]:  # Show last 5 errors
                print(f"    {line.strip()}")
        else:
            print_ok("No errors found in recent log entries")
    else:
        print_info(f"Log file not found: {log_file}")

except Exception as e:
    print_info(f"Could not check logs: {e}")

# Final Summary
print("\n" + "=" * 80)
print("  TEST SUMMARY")
print("=" * 80)

if errors:
    print(f"\n[FAILED] {len(errors)} errors detected:")
    for i, error in enumerate(errors, 1):
        print(f"  {i}. {error}")
    print("\n[RESULT] Tests FAILED")
    sys.exit(1)
else:
    print("\n[SUCCESS] All 6 steps passed with zero errors!")
    print("[RESULT] End-to-End Pipeline Working Correctly")

    # Show stats
    stats = rag_engine.get_stats()
    print(f"\nFinal Stats:")
    print(f"  Documents: {stats.get('documents', 0)}")
    print(f"  Chunks: {stats.get('chunks', 0)}")
    print(f"  Chat Sessions: {stats.get('chat_sessions', 0)}")
    print(f"  Chat Messages: {stats.get('chat_messages', 0)}")

    sys.exit(0)
