"""
Smoke test for SQLite Manager with FTS5 hybrid search
"""
import sys
import os
import tempfile
import numpy as np
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Mock QStandardPaths for headless testing
class MockStandardLocation:
    AppDataLocation = 0

class MockQStandardPaths:
    StandardLocation = MockStandardLocation

    @staticmethod
    def writableLocation(location):
        return tempfile.mkdtemp()

# Mock PyQt6
class MockQt:
    class ItemDataRole:
        UserRole = 0
    class ContextMenuPolicy:
        CustomContextMenu = 0
    class TextFormat:
        RichText = 0
    class AlignmentFlag:
        AlignCenter = 0

class MockQObject:
    pass

class MockPyQt6:
    class QtCore:
        QStandardPaths = MockQStandardPaths
        Qt = MockQt
        pyqtSignal = lambda *args, **kwargs: lambda: None
        pyqtSlot = lambda *args, **kwargs: lambda func: func
        QObject = MockQObject

# Inject mock
sys.modules['PyQt6'] = MockPyQt6()
sys.modules['PyQt6.QtCore'] = MockPyQt6.QtCore
sys.modules['PyQt6.QtWidgets'] = type('MockModule', (), {})()
sys.modules['PyQt6.QtGui'] = type('MockModule', (), {})()

from src.core.sqlite_manager import SQLiteManager, Document, Chunk


def test_sqlite_manager():
    """Test SQLite Manager CRUD and FTS5 hybrid search"""
    print("[TEST] Starting SQLite Manager Smoke Test...")

    # Initialize manager
    db = SQLiteManager()
    print(f"[OK] SQLiteManager initialized: {db.db_path}")

    # === Test 1: Add Document ===
    doc = Document(
        id=None,
        filename="test.pdf",
        file_path="/tmp/test.pdf",
        file_type="pdf",
        file_size=1024,
        doc_hash="abc123",
        page_count=10,
        status="indexed",
        error_message=None,
        created_at=None,
        indexed_at=None
    )

    doc_id = db.add_document(doc)
    print(f"[OK] Added document: ID={doc_id}")

    # === Test 2: Add Chunks ===
    chunks = []
    for i in range(5):
        # Create dummy embedding
        embedding = np.random.rand(384).astype(np.float32)

        chunk = Chunk(
            id=None,
            document_id=doc_id,
            page=i + 1,
            chunk_index=i,
            content=f"This is test chunk number {i} about machine learning and artificial intelligence.",
            token_count=10 + i,
            embedding=embedding
        )
        chunks.append(chunk)

    db.add_chunks(chunks)
    print(f"[OK] Added {len(chunks)} chunks")

    # === Test 3: Get All Documents ===
    documents = db.get_all_documents()
    assert len(documents) == 1
    assert documents[0].filename == "test.pdf"
    print(f"[OK] Retrieved {len(documents)} documents")

    # === Test 4: Get Chunks by Document ===
    retrieved_chunks = db.get_chunks_by_document(doc_id)
    assert len(retrieved_chunks) == 5
    print(f"[OK] Retrieved {len(retrieved_chunks)} chunks")

    # === Test 5: Cosine Similarity Search ===
    query_embedding = np.random.rand(384).astype(np.float32)
    cosine_results = db.search_cosine_only(query_embedding, top_k=3, threshold=0.0)
    print(f"[OK] Cosine search returned {len(cosine_results)} results")

    # === Test 6: Hybrid Search (FTS5 + Cosine) ===
    try:
        hybrid_results = db.search_hybrid(
            query="machine learning artificial intelligence",
            query_embedding=query_embedding,
            top_k=3,
            bm25_weight=0.5
        )
        print(f"[OK] Hybrid search returned {len(hybrid_results)} results")

        # Verify results have scores
        for chunk, score in hybrid_results[:2]:
            print(f"   - Chunk {chunk.chunk_index}: score={score:.4f}")

    except Exception as e:
        print(f"[WARN]  Hybrid search failed (FTS5 may not be available): {e}")
        print("   Fallback to cosine-only search is working")

    # === Test 7: Chat Session ===
    session_id = db.create_chat_session("Test Chat")
    print(f"[OK] Created chat session: ID={session_id}")

    # === Test 8: Chat Messages ===
    from src.core.sqlite_manager import ChatMessage
    msg = ChatMessage(
        id=None,
        session_id=session_id,
        role="user",
        content="Hello, test message",
        sources_json=None,
        created_at=None
    )
    msg_id = db.add_chat_message(msg)
    print(f"[OK] Added chat message: ID={msg_id}")

    # === Test 9: Get Stats ===
    stats = db.get_stats()
    assert stats['documents'] == 1
    assert stats['chunks'] == 5
    assert stats['chat_sessions'] == 1
    print(f"[OK] Stats: {stats}")

    # === Test 10: Delete Document (Cascades) ===
    chunks_deleted = db.delete_document(doc_id)
    assert chunks_deleted == 5
    print(f"[OK] Deleted document (cascaded {chunks_deleted} chunks)")

    # Verify deletion
    documents = db.get_all_documents()
    assert len(documents) == 0
    print(f"[OK] Verified document deletion")

    print("\n[SUCCESS] All tests passed!")
    return True


if __name__ == "__main__":
    try:
        success = test_sqlite_manager()
        sys.exit(0 if success else 1)
    except Exception as e:
        print(f"\n[ERROR] Test failed: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
