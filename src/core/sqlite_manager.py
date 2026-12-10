"""
SQLite Database Manager - Single embedded database for all app data
Supports WAL mode, FTS5 for hybrid search, and thread-safe operations
"""
import sqlite3
import os
import json
import re
import numpy as np
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime
import threading
from contextlib import contextmanager
from PyQt6.QtCore import QStandardPaths
from loguru import logger


@dataclass
class Document:
    """Document metadata"""
    id: Optional[int]
    filename: str
    file_path: str
    file_type: str
    file_size: int
    doc_hash: str
    page_count: Optional[int]
    status: str
    error_message: Optional[str]
    created_at: Optional[datetime]
    indexed_at: Optional[datetime]


@dataclass
class Chunk:
    """Chunk with embedding"""
    id: Optional[int]
    document_id: int
    page: Optional[int]
    chunk_index: int
    content: str
    token_count: int
    embedding: np.ndarray
    chunk_type: str = "document"  # "document" or "table_row" or "table_schema"
    metadata: Optional[Dict[str, Any]] = None  # Optional metadata for special chunks


@dataclass
class ChatSession:
    """Chat session"""
    id: Optional[int]
    title: str
    created_at: Optional[datetime]
    updated_at: Optional[datetime]


@dataclass
class ChatMessage:
    """Chat message"""
    id: Optional[int]
    session_id: int
    role: str  # 'user' or 'assistant'
    content: str
    sources_json: Optional[str]
    created_at: Optional[datetime]


class SQLiteManager:
    """Thread-safe SQLite database manager"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, '_initialized'):
            return

        self._initialized = True
        self._local = threading.local()

        # Use QStandardPaths for writable app data location
        app_data_dir = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )

        # Create directory if it doesn't exist
        os.makedirs(app_data_dir, exist_ok=True)

        self.db_path = os.path.join(app_data_dir, "rag_desktop.db")
        logger.info(f"SQLite database path: {self.db_path}")

        # Initialize database schema
        self._init_schema()

    @contextmanager
    def _get_connection(self):
        """Get thread-local connection"""
        if not hasattr(self._local, 'conn'):
            self._local.conn = sqlite3.connect(
                self.db_path,
                check_same_thread=False,
                timeout=30.0
            )
            self._local.conn.row_factory = sqlite3.Row

            # Enable WAL mode for concurrent access
            self._local.conn.execute("PRAGMA journal_mode=WAL")
            self._local.conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn.execute("PRAGMA foreign_keys=ON")

        try:
            yield self._local.conn
        except Exception as e:
            self._local.conn.rollback()
            raise

    def _init_schema(self):
        """Initialize database schema"""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Documents table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    file_path TEXT UNIQUE NOT NULL,
                    file_type TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    doc_hash TEXT NOT NULL,
                    page_count INTEGER,
                    status TEXT DEFAULT 'processing',
                    error_message TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    indexed_at TIMESTAMP
                )
            """)

            # Chunks table (with BLOB embeddings)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL,
                    page INTEGER,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    token_count INTEGER NOT NULL,
                    embedding BLOB NOT NULL,
                    chunk_type TEXT DEFAULT 'document',
                    metadata_json TEXT,
                    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_chunks_document
                ON chunks(document_id)
            """)

            # FTS5 virtual table for keyword search (synced with chunks)
            cursor.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
                USING fts5(content, content_rowid=id)
            """)

            # Chat sessions table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_sessions_updated
                ON chat_sessions(updated_at DESC)
            """)

            # Chat messages table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sources_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_messages_session
                ON chat_messages(session_id, created_at)
            """)

            # Spreadsheet schemas table (for Excel/CSV metadata)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS spreadsheet_schemas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL,
                    sheet_name TEXT NOT NULL,
                    columns_json TEXT NOT NULL,
                    row_count INTEGER NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_spreadsheet_schemas_document
                ON spreadsheet_schemas(document_id)
            """)

            # Spreadsheet rows table (for Excel/CSV row data)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS spreadsheet_rows (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id INTEGER NOT NULL,
                    sheet_name TEXT NOT NULL,
                    row_number INTEGER NOT NULL,
                    row_json TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
                )
            """)
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_spreadsheet_rows_document
                ON spreadsheet_rows(document_id, sheet_name)
            """)

            # Add migration: Add chunk_type and metadata_json columns if missing
            try:
                cursor.execute("SELECT chunk_type FROM chunks LIMIT 1")
            except Exception:
                # Columns don't exist, add them
                try:
                    cursor.execute("ALTER TABLE chunks ADD COLUMN chunk_type TEXT DEFAULT 'document'")
                except Exception:
                    pass  # Column might already exist
                try:
                    cursor.execute("ALTER TABLE chunks ADD COLUMN metadata_json TEXT")
                except Exception:
                    pass  # Column might already exist

            conn.commit()
            logger.info("Database schema initialized")

    # === Document Operations ===

    def add_document(self, doc: Document) -> int:
        """Add document, return ID"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO documents (filename, file_path, file_type, file_size,
                                     doc_hash, page_count, status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (doc.filename, doc.file_path, doc.file_type, doc.file_size,
                  doc.doc_hash, doc.page_count, doc.status))
            conn.commit()
            return cursor.lastrowid

    def update_document_status(self, doc_id: int, status: str,
                              error_message: Optional[str] = None):
        """Update document status"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if status == 'indexed':
                cursor.execute("""
                    UPDATE documents
                    SET status = ?, error_message = ?, indexed_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (status, error_message, doc_id))
            else:
                cursor.execute("""
                    UPDATE documents
                    SET status = ?, error_message = ?
                    WHERE id = ?
                """, (status, error_message, doc_id))
            conn.commit()

    def get_all_documents(self) -> List[Document]:
        """Get all documents"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM documents ORDER BY created_at DESC
            """)
            rows = cursor.fetchall()
            return [self._row_to_document(row) for row in rows]

    def get_document_by_id(self, doc_id: int) -> Optional[Document]:
        """Get document by ID"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM documents WHERE id = ?", (doc_id,))
            row = cursor.fetchone()
            return self._row_to_document(row) if row else None

    def get_adjacent_chunk(self, document_id: int, chunk_index: int, offset: int = 1) -> Optional[Chunk]:
        """
        Get an adjacent chunk by document_id and chunk_index.

        Args:
            document_id: Document ID
            chunk_index: Current chunk index
            offset: +1 for next, -1 for previous (default +1)

        Returns:
            Adjacent Chunk or None if not found
        """
        target_index = chunk_index + offset
        with self._get_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute("""
                    SELECT id, document_id, page, chunk_index, content, token_count, embedding,
                           chunk_type, metadata_json
                    FROM chunks
                    WHERE document_id = ? AND chunk_index = ?
                    LIMIT 1
                """, (document_id, target_index))
            except Exception:
                # Fallback for older databases without chunk_type column
                cursor.execute("""
                    SELECT id, document_id, page, chunk_index, content, token_count, embedding
                    FROM chunks
                    WHERE document_id = ? AND chunk_index = ?
                    LIMIT 1
                """, (document_id, target_index))

            row = cursor.fetchone()
            return self._row_to_chunk(row) if row else None

    def delete_document(self, doc_id: int) -> int:
        """Delete document and all its chunks, return chunks deleted count"""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Count chunks
            cursor.execute("SELECT COUNT(*) FROM chunks WHERE document_id = ?", (doc_id,))
            chunks_count = cursor.fetchone()[0]

            # Delete document (cascades to chunks via foreign key)
            cursor.execute("DELETE FROM documents WHERE id = ?", (doc_id,))

            # Delete from FTS5 (manual cleanup)
            cursor.execute("""
                DELETE FROM chunks_fts
                WHERE rowid IN (SELECT id FROM chunks WHERE document_id = ?)
            """, (doc_id,))

            conn.commit()
            return chunks_count

    def _row_to_document(self, row) -> Document:
        """Convert SQLite row to Document"""
        return Document(
            id=row['id'],
            filename=row['filename'],
            file_path=row['file_path'],
            file_type=row['file_type'],
            file_size=row['file_size'],
            doc_hash=row['doc_hash'],
            page_count=row['page_count'],
            status=row['status'],
            error_message=row['error_message'],
            created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None,
            indexed_at=datetime.fromisoformat(row['indexed_at']) if row['indexed_at'] else None
        )

    # === Chunk Operations ===

    def add_chunks(self, chunks: List[Chunk]):
        """Add chunks in batch"""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            for chunk in chunks:
                # Serialize embedding to bytes
                embedding_bytes = chunk.embedding.tobytes()
                metadata_json = json.dumps(chunk.metadata) if chunk.metadata else None

                cursor.execute("""
                    INSERT INTO chunks (document_id, page, chunk_index, content,
                                      token_count, embedding, chunk_type, metadata_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (chunk.document_id, chunk.page, chunk.chunk_index,
                      chunk.content, chunk.token_count, embedding_bytes,
                      chunk.chunk_type, metadata_json))

                # Insert into FTS5
                chunk_id = cursor.lastrowid
                cursor.execute("""
                    INSERT INTO chunks_fts (rowid, content) VALUES (?, ?)
                """, (chunk_id, chunk.content))

            conn.commit()
            logger.info(f"Added {len(chunks)} chunks to database")

    def get_chunks_by_document(self, doc_id: int) -> List[Chunk]:
        """Get all chunks for a document"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM chunks WHERE document_id = ? ORDER BY chunk_index
            """, (doc_id,))
            rows = cursor.fetchall()
            return [self._row_to_chunk(row) for row in rows]

    def _row_to_chunk(self, row) -> Chunk:
        """Convert SQLite row to Chunk"""
        # Deserialize embedding from bytes
        embedding = np.frombuffer(row['embedding'], dtype=np.float32)

        # Handle backward compatibility with older database schemas
        try:
            metadata_json = row['metadata_json']
            metadata = json.loads(metadata_json) if metadata_json else None
        except (KeyError, TypeError, IndexError):
            # Older schema without this column
            metadata = None

        try:
            chunk_type = row['chunk_type']
        except (KeyError, TypeError, IndexError):
            # Older schema without this column
            chunk_type = 'document'

        return Chunk(
            id=row['id'],
            document_id=row['document_id'],
            page=row['page'],
            chunk_index=row['chunk_index'],
            content=row['content'],
            token_count=row['token_count'],
            embedding=embedding,
            chunk_type=chunk_type,
            metadata=metadata
        )

    # === Hybrid Search (FTS5 BM25 + Cosine Similarity with RRF) ===

    def search_hybrid(self, query: str, query_embedding: np.ndarray,
                     top_k: int = 20, bm25_weight: float = 0.5,
                     cosine_threshold: float = 0.35, document_ids: Optional[List[int]] = None) -> List[Tuple[Chunk, float]]:
        """
        Hybrid search combining FTS5 BM25 and cosine similarity using RRF
        Filters out low-relevance chunks to prevent multi-document noise

        Args:
            query: Text query
            query_embedding: Query embedding vector
            top_k: Number of results to return
            bm25_weight: Weight for BM25 in RRF (0-1, default 0.5 for equal weighting)
            cosine_threshold: Minimum cosine similarity threshold (0.35 default)
            document_ids: Optional list of document IDs to filter to (None = all documents)

        Returns:
            List of (Chunk, score) tuples sorted by combined score
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # 1. BM25 keyword search via FTS5 (with sanitized query)
            # Extract tokens including hyphenated ones (like IM-1320, AI-12196)
            # Pattern: alphanumeric, plus internal hyphens/underscores
            tokens = re.findall(r"\w+(?:[\-_]\w+)*", query)
            bm25_results = {}

            if tokens:
                # Create FTS5-safe query by wrapping each token in quotes
                # This prevents FTS5 from interpreting - as the NOT operator
                fts_query = " ".join(f'"{token}"' for token in tokens)

                try:
                    # Build WHERE clause for document filtering
                    if document_ids:
                        placeholders = ','.join('?' * len(document_ids))
                        where_clause = f"AND chunks.document_id IN ({placeholders})"
                        query_params = (fts_query, *document_ids, top_k * 2)
                    else:
                        where_clause = ""
                        query_params = (fts_query, top_k * 2)

                    cursor.execute(f"""
                        SELECT chunks.*, chunks_fts.rank as bm25_score
                        FROM chunks_fts
                        JOIN chunks ON chunks.id = chunks_fts.rowid
                        WHERE chunks_fts MATCH ? {where_clause}
                        ORDER BY rank
                        LIMIT ?
                    """, query_params)  # Fetch more for RRF

                    for idx, row in enumerate(cursor.fetchall()):
                        chunk = self._row_to_chunk(row)
                        # BM25 rank (lower is better in FTS5, so invert)
                        bm25_rank = idx + 1
                        bm25_results[chunk.id] = (chunk, bm25_rank)
                except sqlite3.OperationalError as e:
                    logger.warning(f"FTS5 query failed, skipping BM25: {e}")
            else:
                logger.warning("No valid tokens for FTS5, skipping BM25")

            # 2. Cosine similarity search (all chunks, with threshold filtering)
            if document_ids:
                placeholders = ','.join('?' * len(document_ids))
                cursor.execute(f"SELECT * FROM chunks WHERE document_id IN ({placeholders})", document_ids)
            else:
                cursor.execute("SELECT * FROM chunks")

            cosine_results = {}
            similarities = []
            chunk_map = {}

            for row in cursor.fetchall():
                chunk = self._row_to_chunk(row)
                chunk_map[chunk.id] = chunk

                # Compute cosine similarity
                similarity = self._cosine_similarity(query_embedding, chunk.embedding)

                # Filter: only include if above threshold OR has strong BM25 match
                if similarity >= cosine_threshold or chunk.id in bm25_results:
                    similarities.append((chunk.id, similarity))

            # Sort by similarity and assign ranks
            similarities.sort(key=lambda x: x[1], reverse=True)
            for idx, (chunk_id, sim) in enumerate(similarities[:top_k * 2]):
                cosine_rank = idx + 1
                cosine_results[chunk_id] = (chunk_map[chunk_id], cosine_rank)

            # 3. Reciprocal Rank Fusion (RRF)
            k = 60  # RRF constant
            rrf_scores = {}

            # Combine BM25 results
            for chunk_id, (chunk, rank) in bm25_results.items():
                rrf_scores[chunk_id] = rrf_scores.get(chunk_id, 0) + bm25_weight / (k + rank)

            # Combine cosine results
            for chunk_id, (chunk, rank) in cosine_results.items():
                rrf_scores[chunk_id] = rrf_scores.get(chunk_id, 0) + (1 - bm25_weight) / (k + rank)

            # 4. Sort by RRF score and return top-k
            combined_results = []
            for chunk_id, score in sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:top_k]:
                # Get chunk from either result set
                chunk = bm25_results.get(chunk_id, cosine_results.get(chunk_id))[0]
                combined_results.append((chunk, score))

            logger.info(f"Hybrid search returned {len(combined_results)} results (filtered by cosine threshold {cosine_threshold})")
            return combined_results

    def search_cosine_only(self, query_embedding: np.ndarray,
                           top_k: int = 20,
                           threshold: float = 0.3) -> List[Tuple[Chunk, float]]:
        """
        Pure cosine similarity search (fallback if FTS5 fails)

        Args:
            query_embedding: Query embedding vector
            top_k: Number of results
            threshold: Minimum similarity score

        Returns:
            List of (Chunk, score) tuples
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM chunks")

            results = []
            for row in cursor.fetchall():
                chunk = self._row_to_chunk(row)
                similarity = self._cosine_similarity(query_embedding, chunk.embedding)

                if similarity >= threshold:
                    results.append((chunk, similarity))

            # Sort by similarity and return top-k
            results.sort(key=lambda x: x[1], reverse=True)
            return results[:top_k]

    def _cosine_similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        """Compute cosine similarity between two vectors"""
        dot_product = np.dot(a, b)
        norm_a = np.linalg.norm(a)
        norm_b = np.linalg.norm(b)

        if norm_a == 0 or norm_b == 0:
            return 0.0

        return float(dot_product / (norm_a * norm_b))

    # === Chat Session Operations ===

    def create_chat_session(self, title: str) -> int:
        """Create new chat session, return ID"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO chat_sessions (title) VALUES (?)
            """, (title,))
            conn.commit()
            return cursor.lastrowid

    def get_all_chat_sessions(self) -> List[ChatSession]:
        """Get all chat sessions, sorted by most recent"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM chat_sessions ORDER BY updated_at DESC
            """)
            rows = cursor.fetchall()
            return [self._row_to_chat_session(row) for row in rows]

    def update_chat_session_title(self, session_id: int, title: str):
        """Update session title and timestamp"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                UPDATE chat_sessions
                SET title = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (title, session_id))
            conn.commit()

    def delete_chat_session(self, session_id: int):
        """Delete chat session and all messages (cascades)"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
            conn.commit()

    def _row_to_chat_session(self, row) -> ChatSession:
        """Convert SQLite row to ChatSession"""
        return ChatSession(
            id=row['id'],
            title=row['title'],
            created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None,
            updated_at=datetime.fromisoformat(row['updated_at']) if row['updated_at'] else None
        )

    # === Chat Message Operations ===

    def add_chat_message(self, msg: ChatMessage) -> int:
        """Add chat message, return ID"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO chat_messages (session_id, role, content, sources_json)
                VALUES (?, ?, ?, ?)
            """, (msg.session_id, msg.role, msg.content, msg.sources_json))

            # Update session timestamp
            cursor.execute("""
                UPDATE chat_sessions
                SET updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (msg.session_id,))

            conn.commit()
            return cursor.lastrowid

    def get_chat_messages(self, session_id: int) -> List[ChatMessage]:
        """Get all messages for a session"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT * FROM chat_messages
                WHERE session_id = ?
                ORDER BY created_at
            """, (session_id,))
            rows = cursor.fetchall()
            return [self._row_to_chat_message(row) for row in rows]

    def _row_to_chat_message(self, row) -> ChatMessage:
        """Convert SQLite row to ChatMessage"""
        return ChatMessage(
            id=row['id'],
            session_id=row['session_id'],
            role=row['role'],
            content=row['content'],
            sources_json=row['sources_json'],
            created_at=datetime.fromisoformat(row['created_at']) if row['created_at'] else None
        )

    # === Statistics ===

    def get_stats(self) -> Dict[str, Any]:
        """Get database statistics"""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT COUNT(*) FROM documents WHERE status = 'indexed'")
            doc_count = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM chunks")
            chunk_count = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM chat_sessions")
            session_count = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM chat_messages")
            message_count = cursor.fetchone()[0]

            return {
                "documents": doc_count,
                "chunks": chunk_count,
                "chat_sessions": session_count,
                "chat_messages": message_count,
                "db_path": self.db_path
            }

    # === Spreadsheet Operations ===

    def save_spreadsheet_schema(self, document_id: int, sheet_name: str,
                               columns: List[str], row_count: int):
        """Save spreadsheet schema metadata"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            columns_json = json.dumps(columns, default=str)
            cursor.execute("""
                INSERT INTO spreadsheet_schemas (document_id, sheet_name, columns_json, row_count)
                VALUES (?, ?, ?, ?)
            """, (document_id, sheet_name, columns_json, row_count))
            conn.commit()

    def save_spreadsheet_rows(self, document_id: int, sheet_name: str,
                             rows_data: List[Tuple[int, Dict[str, Any]]]):
        """Batch insert spreadsheet rows with safety net for JSON serialization"""
        if not rows_data:
            return

        with self._get_connection() as conn:
            cursor = conn.cursor()
            for row_number, row_dict in rows_data:
                # Use default=str as safety net for unexpected types
                row_json = json.dumps(row_dict, default=str)
                cursor.execute("""
                    INSERT INTO spreadsheet_rows (document_id, sheet_name, row_number, row_json)
                    VALUES (?, ?, ?, ?)
                """, (document_id, sheet_name, row_number, row_json))
            conn.commit()

    def get_spreadsheet_schemas(self, document_id: int) -> List[Dict[str, Any]]:
        """Get all schemas for a document"""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, document_id, sheet_name, columns_json, row_count, created_at
                FROM spreadsheet_schemas
                WHERE document_id = ?
                ORDER BY sheet_name
            """, (document_id,))
            rows = cursor.fetchall()
            return [{
                'id': row[0],
                'document_id': row[1],
                'sheet_name': row[2],
                'columns': json.loads(row[3]),
                'row_count': row[4],
                'created_at': row[5]
            } for row in rows]

    def query_spreadsheet_rows(self, document_id: int, sheet_name: str,
                              filter_col: Optional[str] = None,
                              filter_value: Optional[str] = None) -> List[Dict[str, Any]]:
        """Query spreadsheet rows with optional filtering"""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            if filter_col and filter_value:
                cursor.execute("""
                    SELECT row_number, row_json FROM spreadsheet_rows
                    WHERE document_id = ? AND sheet_name = ?
                    ORDER BY row_number
                """, (document_id, sheet_name))
            else:
                cursor.execute("""
                    SELECT row_number, row_json FROM spreadsheet_rows
                    WHERE document_id = ? AND sheet_name = ?
                    ORDER BY row_number
                """, (document_id, sheet_name))

            rows = cursor.fetchall()
            results = []
            for row_number, row_json in rows:
                row_dict = json.loads(row_json)

                # Apply client-side filtering if needed
                if filter_col and filter_value:
                    col_value = row_dict.get(filter_col, '')
                    if str(col_value).lower() != str(filter_value).lower():
                        continue

                results.append({
                    'row_number': row_number,
                    'data': row_dict
                })

            return results
