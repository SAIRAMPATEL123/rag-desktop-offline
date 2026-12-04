# APP_BLUEPRINT.md - Offline Desktop RAG Master Blueprint
**Generated:** 2026-12-04  
**Status:** Production Ready - All E2E tests passing  
**Model:** Haiku 4.5

---

## 1. Project Structure - Active Files

```
rag-lines/
├── config/
│   ├── __init__.py
│   └── config.py                   # Pydantic BaseSettings (Config singleton)
│
├── src/
│   ├── __init__.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── sqlite_manager.py        # SQLite + FTS5 hybrid search, singleton
│   │   ├── embedded_llm.py          # llama-cpp-python wrapper, singleton
│   │   ├── embedded_embeddings.py   # fastembed (ONNX) wrapper, singleton
│   │   └── rag_engine.py            # Main orchestrator, singleton
│   │
│   └── ingestion/
│       ├── __init__.py
│       ├── document_loader.py       # Multi-format extraction (PDF/DOCX/MD/TXT/HTML/JSON)
│       └── chunker.py               # SemanticChunker (token-aware, semantic boundaries)
│
├── desktop_app/
│   ├── __init__.py
│   ├── main.py                      # PyQt6 entry point, initializes MainWindow
│   │
│   ├── ui/
│   │   ├── __init__.py
│   │   ├── main_window.py           # 3-panel layout (sidebar | chat | stacked secondary)
│   │   ├── chat_widget.py           # Streaming chat bubbles, auto-titling, session management
│   │   ├── sidebar_widget.py        # Session list, view toggle (Chats/Docs/Settings)
│   │   ├── documents_manager.py     # Upload, delete, ingestion progress
│   │   └── settings_widget.py       # RAG tunable parameters (chunk size, temp, top_k, etc.)
│   │
│   ├── workers/
│   │   ├── __init__.py
│   │   ├── chat_worker.py           # QRunnable: query + streaming via pyqtSignal
│   │   └── ingestion_worker.py      # QRunnable: document loading + embedding
│   │
│   └── build/
│       └── README_BUILD.md          # PyInstaller bundling instructions
│
├── scripts/
│   └── setup_local_models.py        # One-time model download (LLM + embeddings)
│
├── tests/
│   ├── __init__.py
│   ├── test_e2e_real.py             # End-to-end pipeline: ingest, query, cancel, persist
│   └── test_smoke.py                # Basic SQLite + FTS5 syntax test
│
├── models/
│   ├── .gitkeep
│   ├── Qwen2.5-0.5B-Instruct-Q4_K_M.gguf  # (not in repo, user downloads)
│   └── fastembed/                   # (auto-created by fastembed on first run)
│
├── .env                             # Environment variables (optional)
├── .env.example                     # Template
├── .gitignore                       # Models, data, build, __pycache__
├── requirements.txt                 # ~80 MB footprint (no PyTorch)
└── README.md                        # Project overview
```

**Active Files Summary:** 30 files total (60% reduction from original codebase)

---

## 2. Core Classes & Public Methods (Internal API)

### 2.1 RAGEngine (`src/core/rag_engine.py`) - Singleton

Main orchestrator for document ingestion and question answering.

```python
class RAGEngine:
    @staticmethod
    def __new__(cls) -> RAGEngine  # Singleton pattern with thread-safe lock
    
    def __init__(self):
        self.db: SQLiteManager
        self.llm: EmbeddedLLM
        self.embeddings: EmbeddedEmbeddings
        self.chunk_size: int = 512
        self.chunk_overlap: int = 50
        self.top_k: int = 20
        self.similarity_threshold: float = 0.3
        self.temperature: float = 0.3
        self.max_tokens: int = 512
    
    # === Initialization ===
    def initialize_models(
        self,
        llm_model: str = "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
        embedding_model: str = "BAAI/bge-small-en-v1.5",
        n_ctx: int = 2048,
        verbose: bool = False
    ) -> None:
        """Load LLM and embedding models into memory"""
    
    def is_ready(self) -> bool:
        """Check if both LLM and embeddings are initialized"""
    
    # === Document Ingestion ===
    def ingest_document(
        self,
        file_path: str,
        progress_callback: Optional[Callable[[str, float], None]] = None
    ) -> Tuple[int, int]:
        """
        Ingest document: load → chunk → embed → store
        
        Returns: (document_id, chunks_count)
        Progress callback receives (message, progress_0_to_1)
        
        Raises: FileNotFoundError, ValueError (file size, unsupported format)
        """
    
    # === Query & Search ===
    def query(
        self,
        question: str,
        session_id: Optional[int] = None,
        top_k: Optional[int] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
        stream_callback: Optional[Callable[[str], None]] = None
    ) -> RAGResponse:
        """
        Answer question via RAG pipeline:
        1. Embed query
        2. Hybrid search (FTS5 BM25 + cosine similarity via RRF)
        3. Build prompt with context
        4. Generate answer (token streaming)
        5. Store in chat history
        
        Returns: RAGResponse(question, answer, sources, cancelled)
        
        stream_callback: Called for each generated token
        cancel_event: Set by caller to abort generation
        """
    
    # === Configuration ===
    def update_config(self, **kwargs) -> None:
        """Update configuration: chunk_size, chunk_overlap, top_k, similarity_threshold, temperature, max_tokens"""
    
    def get_config(self) -> Dict[str, Any]:
        """Get current configuration dict"""
    
    def get_stats(self) -> Dict[str, Any]:
        """Get database stats: documents count, chunks count, chat sessions, chat messages"""
```

**Dataclasses:**
```python
@dataclass
class Source:
    document: str
    page: Optional[int]
    content: str
    score: float

@dataclass
class RAGResponse:
    question: str
    answer: str
    sources: List[Source]
    cancelled: bool = False
```

---

### 2.2 SQLiteManager (`src/core/sqlite_manager.py`) - Singleton

Thread-safe SQLite database manager with FTS5 hybrid search.

```python
class SQLiteManager:
    @staticmethod
    def __new__(cls) -> SQLiteManager  # Singleton with thread-safe lock
    
    def __init__(self):
        self.db_path: str  # Resolved from QStandardPaths.AppDataLocation/rag_desktop.db
        self._local: threading.local  # Thread-local connections
    
    # === Document Operations ===
    def add_document(self, doc: Document) -> int:
        """Insert document record, return ID"""
    
    def update_document_status(
        self,
        doc_id: int,
        status: str,
        error_message: Optional[str] = None
    ) -> None:
        """Update status ('processing' | 'indexed' | 'error'), set indexed_at timestamp if indexed"""
    
    def get_all_documents(self) -> List[Document]:
        """Return all documents ordered by created_at DESC"""
    
    def get_document_by_id(self, doc_id: int) -> Optional[Document]:
        """Fetch single document or None"""
    
    def delete_document(self, doc_id: int) -> int:
        """Delete document and all chunks (cascades), return chunks_count deleted"""
    
    # === Chunk Operations ===
    def add_chunks(self, chunks: List[Chunk]) -> None:
        """Batch insert chunks with embeddings (BLOB). Also syncs to chunks_fts (FTS5)"""
    
    def get_chunks_by_document(self, doc_id: int) -> List[Chunk]:
        """Fetch all chunks for document ordered by chunk_index"""
    
    # === Hybrid Search (RRF: Reciprocal Rank Fusion) ===
    def search_hybrid(
        self,
        query: str,
        query_embedding: np.ndarray,
        top_k: int = 20,
        bm25_weight: float = 0.5
    ) -> List[Tuple[Chunk, float]]:
        """
        Hybrid search:
        1. FTS5 BM25 on chunks_fts (query tokenized, quoted, sanitized)
        2. Cosine similarity on embeddings
        3. RRF (k=60) fusion: score = bm25_weight/(k+rank_bm25) + (1-bm25_weight)/(k+rank_cosine)
        
        Returns: Sorted list [(Chunk, rrf_score), ...] up to top_k
        
        Fallback: If no BM25 results, uses cosine-only
        """
    
    def search_cosine_only(
        self,
        query_embedding: np.ndarray,
        top_k: int = 20,
        threshold: float = 0.3
    ) -> List[Tuple[Chunk, float]]:
        """Pure cosine similarity (fallback if FTS5 fails)"""
    
    # === Chat Session Operations ===
    def create_chat_session(self, title: str) -> int:
        """Create new chat session, return ID"""
    
    def get_all_chat_sessions(self) -> List[ChatSession]:
        """Return all sessions ordered by updated_at DESC"""
    
    def update_chat_session_title(self, session_id: int, title: str) -> None:
        """Update title and timestamp"""
    
    def delete_chat_session(self, session_id: int) -> None:
        """Delete session and all messages (cascades)"""
    
    # === Chat Message Operations ===
    def add_chat_message(self, msg: ChatMessage) -> int:
        """Insert message, update session timestamp, return ID"""
    
    def get_chat_messages(self, session_id: int) -> List[ChatMessage]:
        """Fetch messages for session ordered by created_at"""
    
    # === Statistics ===
    def get_stats(self) -> Dict[str, Any]:
        """Return counts: documents (indexed), chunks, chat_sessions, chat_messages, db_path"""
```

**Dataclasses:**
```python
@dataclass
class Document:
    id: Optional[int]
    filename: str
    file_path: str
    file_type: str
    file_size: int
    doc_hash: str
    page_count: Optional[int]
    status: str  # 'processing', 'indexed', 'error'
    error_message: Optional[str]
    created_at: Optional[datetime]
    indexed_at: Optional[datetime]

@dataclass
class Chunk:
    id: Optional[int]
    document_id: int
    page: Optional[int]
    chunk_index: int
    content: str
    token_count: int
    embedding: np.ndarray  # Serialized to BLOB in DB

@dataclass
class ChatSession:
    id: Optional[int]
    title: str
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

@dataclass
class ChatMessage:
    id: Optional[int]
    session_id: int
    role: str  # 'user' or 'assistant'
    content: str
    sources_json: Optional[str]  # JSON array of {document, page, score}
    created_at: Optional[datetime]
```

---

### 2.3 EmbeddedLLM (`src/core/embedded_llm.py`) - Singleton

llama-cpp-python wrapper with streaming and cancel support.

```python
class EmbeddedLLM:
    @staticmethod
    def __new__(cls) -> EmbeddedLLM  # Singleton with thread-safe lock
    
    def __init__(self):
        self.llm: Optional[Llama]  # llama-cpp-python.Llama object
        self.model_path: Optional[str]
        self._inference_lock: threading.Lock  # Serialize inference calls
    
    def initialize(
        self,
        model_name: str = "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
        n_ctx: int = 2048,
        n_threads: Optional[int] = None,
        n_batch: int = 256,
        verbose: bool = False
    ) -> None:
        """
        Load GGUF model from project_root/models/ or PyInstaller bundle.
        
        Raises: FileNotFoundError, ImportError, (other initialization errors)
        """
    
    def generate(
        self,
        prompt: str,
        max_tokens: int = 512,
        temperature: float = 0.3,
        top_p: float = 0.9,
        stop: Optional[list] = None,
        cancel_event: Optional[threading.Event] = None,
        stream_callback: Optional[Callable[[str], None]] = None
    ) -> str:
        """
        Generate text with streaming and cancel support.
        
        Uses: self.llm.create_chat_completion(
            messages=[{"role": "system", ...}, {"role": "user", ...}],
            stream=True,
            repeat_penalty=1.15,  # Prevents repetition loops
            ...
        )
        
        Returns: Full generated text (empty string if cancelled)
        
        stream_callback: Called with each token; check cancel_event before emitting
        cancel_event: Set by caller to abort (checked every token)
        """
    
    def generate_stream(
        self,
        prompt: str,
        max_tokens: int = 512,
        temperature: float = 0.3,
        top_p: float = 0.9,
        stop: Optional[list] = None,
        cancel_event: Optional[threading.Event] = None
    ) -> Generator[str, None, None]:
        """Generator version: yields tokens. Cancel check inside loop."""
    
    def build_rag_prompt(
        self,
        question: str,
        context_chunks: list,
        max_context_tokens: int = 1500
    ) -> str:
        """
        Format RAG prompt with context from retrieved chunks.
        
        Input: context_chunks = [(Chunk, score), ...]
        Output: Formatted prompt with system + context + question
        """
    
    def is_initialized(self) -> bool:
        """Check if model is loaded"""
    
    def unload(self) -> None:
        """Unload model from memory"""
```

---

### 2.4 EmbeddedEmbeddings (`src/core/embedded_embeddings.py`) - Singleton

fastembed (ONNX) wrapper for local embeddings.

```python
class EmbeddedEmbeddings:
    @staticmethod
    def __new__(cls) -> EmbeddedEmbeddings  # Singleton
    
    def __init__(self):
        self.model: Optional[TextEmbedding]  # fastembed.TextEmbedding
        self.model_name: Optional[str]
        self.embedding_dim: Optional[int]
    
    def initialize(
        self,
        model_name: str = "BAAI/bge-small-en-v1.5",
        cache_dir: Optional[str] = None
    ) -> None:
        """
        Load embedding model from local cache (models/fastembed/).
        Auto-creates cache_dir if missing.
        
        Raises: ImportError (fastembed not installed), FileNotFoundError (model not in cache)
        """
    
    def embed(self, texts: List[str]) -> np.ndarray:
        """
        Generate embeddings for multiple texts.
        
        Returns: np.ndarray shape (len(texts), embedding_dim) dtype float32
        """
    
    def embed_single(self, text: str) -> np.ndarray:
        """
        Single text embedding.
        
        Returns: np.ndarray shape (embedding_dim,) dtype float32
        """
    
    def embed_query(self, text: str) -> np.ndarray:
        """Alias for embed_single (for RAG queries)"""
    
    def embed_documents(
        self,
        texts: List[str],
        batch_size: int = 32
    ) -> List[np.ndarray]:
        """
        Batch embed documents with optional batching.
        
        Returns: List[np.ndarray] with same order as texts
        """
    
    def get_embedding_dimension(self) -> int:
        """Return embedding dimensionality"""
    
    def is_initialized(self) -> bool:
        """Check if model is loaded"""
```

---

### 2.5 DocumentLoader (`src/ingestion/document_loader.py`)

Multi-format document extraction (no singletons).

```python
class DocumentLoader:
    def __init__(self):
        self.config: Config  # From get_config()
    
    def load_documents(self, path: str) -> List[Document]:
        """Load from directory (recursive) or single file"""
    
    def load_file(self, file_path: str) -> Document:
        """
        Public method: load single file based on suffix.
        
        Supported: .pdf, .docx, .md, .txt, .html, .json
        Max file size: 50 MB (configurable)
        
        Returns: Document(content, source, doc_type, metadata)
        
        Raises: ValueError (file size, unsupported format), FileNotFoundError, PdfReadError, etc.
        """
    
    # Private methods for each format:
    def _load_pdf(self, file_path: str) -> Document:
        """
        PyPDF2 extraction with page markers [PAGE N].
        Detects encrypted PDFs, image-based PDFs (warns if >50% pages empty).
        """
    
    def _load_docx(self, file_path: str) -> Document:
        """python-docx extraction"""
    
    def _load_markdown(self, file_path: str) -> Document:
        """Plain text extraction"""
    
    def _load_text(self, file_path: str) -> Document:
        """Plain text with encoding detection"""
    
    def _load_html(self, file_path: str) -> Document:
        """BeautifulSoup extraction (strips tags)"""
    
    def _load_json(self, file_path: str) -> Document:
        """Extract text values from JSON"""
```

**Dataclass:**
```python
@dataclass
class Document:
    content: str
    source: str  # Filename
    doc_type: str  # 'pdf', 'docx', 'text', etc.
    metadata: Dict[str, Any]  # File stats, encoding, page_count, etc.
```

---

### 2.6 SemanticChunker (`src/ingestion/chunker.py`)

Token-aware semantic chunking.

```python
class SemanticChunker(TokenAwareChunker):
    def __init__(self, chunk_size: int = None, overlap: int = None):
        """
        chunk_size: tokens (default 512 from config)
        overlap: tokens (default 50 from config)
        
        Note: Parent TokenAwareChunker handles token counting
        """
    
    def chunk(self, documents) -> List[Chunk]:
        """
        Input: str, Document, or List[Document]
        
        Process:
        1. Split by paragraphs (\n\n)
        2. For each paragraph:
           - Extract page marker [PAGE N]
           - Tokenize (whitespace split)
           - If adding paragraph exceeds chunk_size, save current chunk
           - Apply overlap (last N tokens from previous chunk)
           - Add paragraph tokens to current chunk
        3. Save final chunk
        
        Returns: List[Chunk] with metadata (token_count, page, doc_hash, version)
        """

@dataclass
class Chunk:
    text: str
    chunk_id: str  # Format: "{doc_hash}_{chunk_index:04d}"
    source: str
    chunk_index: int
    metadata: dict  # token_count, doc_type, page, doc_hash, version, etc.
```

---

## 3. Database Schema & Storage Paths

### 3.1 Storage Location

```
Windows AppData: C:\Users\{username}\AppData\Roaming\RAGDesktop\RAGDesktop\
├── rag_desktop.db           # SQLite database (created on app start)
└── logs/
    └── desktop_app.log      # Application logs (loguru)
```

**Code that sets path:**
```python
# src/core/sqlite_manager.py:88-95
app_data_dir = QStandardPaths.writableLocation(
    QStandardPaths.StandardLocation.AppDataLocation
)
# QStandardPaths resolves to:
# Windows: C:\Users\{username}\AppData\Roaming\RAGDesktop\RAGDesktop\

os.makedirs(app_data_dir, exist_ok=True)
self.db_path = os.path.join(app_data_dir, "rag_desktop.db")
```

### 3.2 SQLite Schema

#### Table: `documents`
```sql
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    filename TEXT NOT NULL,
    file_path TEXT UNIQUE NOT NULL,
    file_type TEXT NOT NULL,                -- 'pdf', 'docx', etc.
    file_size INTEGER NOT NULL,             -- Bytes
    doc_hash TEXT NOT NULL,                 -- SHA256 first 8 chars
    page_count INTEGER,                     -- For PDFs
    status TEXT DEFAULT 'processing',       -- 'processing', 'indexed', 'error'
    error_message TEXT,                     -- If status='error'
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    indexed_at TIMESTAMP                    -- Set when status='indexed'
)
```

#### Table: `chunks`
```sql
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL,
    page INTEGER,                           -- Page number (for PDFs)
    chunk_index INTEGER NOT NULL,           -- Sequential index within document
    content TEXT NOT NULL,                  -- Chunk text
    token_count INTEGER NOT NULL,           -- Approximate token count
    embedding BLOB NOT NULL,                -- np.ndarray serialized to bytes
    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE
)

CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id)
```

#### Virtual Table: `chunks_fts` (FTS5)
```sql
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts
USING fts5(content, content_rowid=id)

-- Purpose: Full-text search for BM25 ranking
-- Synced manually in add_chunks() and delete_document()
```

#### Table: `chat_sessions`
```sql
CREATE TABLE IF NOT EXISTS chat_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,                    -- Auto-updated from first message
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)

CREATE INDEX IF NOT EXISTS idx_sessions_updated ON chat_sessions(updated_at DESC)
```

#### Table: `chat_messages`
```sql
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role TEXT NOT NULL,                     -- 'user' or 'assistant'
    content TEXT NOT NULL,
    sources_json TEXT,                      -- JSON: [{document, page, score}, ...]
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
)

CREATE INDEX IF NOT EXISTS idx_messages_session ON chat_messages(session_id, created_at)
```

### 3.3 Data Persistence on App Close

**NO user data is deleted on exit.** All data is persisted in SQLite:

1. **Documents** remain in `documents` table
2. **Chunks** remain in `chunks` table with embeddings
3. **Chat sessions** remain in `chat_sessions` table
4. **Chat messages** remain in `chat_messages` table

**Cleanup only occurs via UI:**
- Delete Document button → Cascades chunks and FTS5 entries
- Delete Chat button → Cascades messages

---

## 4. UI Architecture & Signals

### 4.1 Widget Hierarchy

```
QMainWindow (MainWindow)
├── QWidget (central)
│   └── QHBoxLayout (main_layout)
│       ├── QWidget (SidebarWidget) - fixed width 250px
│       │   └── QVBoxLayout
│       │       ├── QPushButton ("+ New Chat")
│       │       ├── QVBoxLayout (view_layout)
│       │       │   ├── QPushButton ("💬 Chats") - checkable, toggled
│       │       │   ├── QPushButton ("📂 Documents") - checkable, toggled
│       │       │   └── QPushButton ("⚙️ Settings") - checkable, toggled
│       │       ├── QListWidget (sessions_list)
│       │       └── QStretch
│       │
│       └── QStackedWidget (content_stack) - 3 pages
│           ├── ChatWidget (index 0)
│           │   ├── QFrame (title_bar) - displays session title
│           │   ├── QScrollArea (messages area)
│           │   │   └── QWidget (messages_widget)
│           │   │       └── QVBoxLayout (messages_layout)
│           │   │           ├── [MessageBubble (user), MessageBubble (assistant), ...] *dynamic
│           │   │           └── QStretch (keeps bubbles at top)
│           │   │
│           │   └── QFrame (input_frame)
│           │       └── QHBoxLayout
│           │           ├── QTextEdit (input_box)
│           │           └── QVBoxLayout (buttons_layout)
│           │               ├── QPushButton ("Send")
│           │               └── QPushButton ("🛑 Stop") - hidden by default
│           │
│           ├── DocumentsManager (index 1)
│           │   ├── Upload area
│           │   └── Documents list
│           │
│           └── SettingsWidget (index 2)
│               └── Parameter sliders/spinboxes
```

### 4.2 Signal/Slot Flow

#### **Sending a Chat Message**

1. **User clicks Send or presses Ctrl+Enter**
   ```
   ChatWidget._on_send() triggered
   ├─ Disable input, show Stop button
   ├─ [IF title == "New Chat"] 
   │  ├─ Auto-title: title = question[:40]
   │  ├─ Update SQLite: update_chat_session_title()
   │  └─ Emit: session_title_updated → MainWindow._on_session_title_updated()
   │      └─ Sidebar.refresh_sessions()
   │
   ├─ Add user message bubble
   ├─ Create empty assistant bubble (for streaming)
   │
   ├─ Create ChatWorker (QRunnable)
   │  ├─ Connect: signals.token_received → _on_token_received()
   │  ├─ Connect: signals.finished → _on_chat_finished()
   │  ├─ Connect: signals.error → _on_chat_error()
   │  └─ Start: QThreadPool.globalInstance().start(worker)
   │
   └─ Worker.run() (background thread)
      ├─ Call: rag_engine.query(stream_callback=...)
      │  ├─ Embed query
      │  ├─ Hybrid search (FTS5 BM25 + cosine)
      │  ├─ For each token from LLM:
      │  │  ├─ Call: stream_callback(token)
      │  │  │  └─ Emit: token_received(token) → _on_token_received()
      │  │  │     └─ MessageBubble.append_text(token)
      │  │  └─ Check: cancel_event.is_set()
      │  │
      │  └─ Store chat message in SQLite
      │
      ├─ Emit: finished(response) → _on_chat_finished()
      │  ├─ Delete streaming bubble
      │  ├─ Add new bubble with final answer + sources
      │  └─ Re-enable input
      │
      └─ On error: Emit error(message) → _on_chat_error()
         └─ Show QMessageBox, delete bubble, re-enable input
   ```

#### **Canceling Generation (Stop Button)**

1. **User clicks Stop button**
   ```
   ChatWidget._on_stop() triggered
   ├─ Set: cancel_event.set()
   │
   └─ Worker.run() detects cancel_event
      ├─ LLM generation loop checks: if cancel_event.is_set() return ""
      ├─ Stream callback returns early (doesn't emit tokens)
      └─ Emit: finished(response with cancelled=True)
         └─ _on_chat_finished() does NOT replace bubble (keeps partial answer)
   ```

#### **Deleting a Chat Session**

1. **User right-clicks chat in sidebar → Delete**
   ```
   SidebarWidget._delete_session(session_id) triggered
   ├─ Show QMessageBox confirmation
   ├─ If Yes:
   │  ├─ Delete from SQLite: delete_chat_session(session_id)
   │  │  └─ Cascades: messages deleted
   │  │
   │  ├─ Emit: session_deleted(session_id)
   │  │  └─ MainWindow._on_session_deleted()
   │  │     ├─ If session_id == current_session_id:
   │  │     │  └─ Create new chat
   │  │     │
   │  │     └─ Refresh sidebar
   │  │
   │  └─ refresh_sessions()
   │     └─ Reload QListWidget from database
   │
   └─ If No: (dialog dismissed)
   ```

#### **Uploading a Document**

1. **User selects file(s) in DocumentsManager**
   ```
   DocumentsManager.on_file_selected(file_path) triggered
   ├─ Show progress dialog
   ├─ Create IngestionWorker(rag_engine, file_path)
   │  ├─ Connect: signals.progress → on_progress()
   │  │  └─ Update progress bar + message
   │  ├─ Connect: signals.finished → on_finished()
   │  │  └─ Refresh documents list
   │  └─ Connect: signals.error → on_error()
   │     └─ Show error dialog
   │
   ├─ Start: QThreadPool.globalInstance().start(worker)
   │
   └─ Worker.run() (background thread)
      ├─ Call: rag_engine.ingest_document(file_path, progress_callback=...)
      │  ├─ Load document (DocumentLoader._load_*)
      │  ├─ Emit: progress("Loading...", 0.0) → Dialog update
      │  ├─ Chunk document (SemanticChunker.chunk())
      │  ├─ Emit: progress("Embedding...", 0.4) → Dialog update
      │  ├─ Generate embeddings (EmbeddedEmbeddings.embed_documents())
      │  ├─ Emit: progress("Storing...", 0.7) → Dialog update
      │  ├─ Store in SQLite (add_chunks)
      │  │  └─ Also syncs to FTS5 (chunks_fts)
      │  └─ Emit: progress("Indexed", 1.0) → Dialog update
      │
      ├─ Emit: finished(doc_id, chunks_count)
      │  └─ Refresh documents list in UI
      │
      └─ On error: Emit error(message)
         └─ Show QMessageBox, update SQLite status='error'
   ```

#### **Deleting a Document**

1. **User clicks delete on document in DocumentsManager**
   ```
   DocumentsManager.on_delete_document(doc_id) triggered
   ├─ Show confirmation dialog
   ├─ If Yes:
   │  ├─ Delete from SQLite: delete_document(doc_id)
   │  │  ├─ Delete document record
   │  │  ├─ Cascade: delete all chunks
   │  │  └─ Manual cleanup: delete from chunks_fts
   │  │
   │  └─ Refresh documents list
   │
   └─ If No: (dialog dismissed)
   ```

#### **Switching Views (Chats / Documents / Settings)**

1. **User clicks view button in sidebar**
   ```
   SidebarWidget._on_view_change("chats"|"documents"|"settings") triggered
   ├─ Update button states (setChecked)
   ├─ Emit: view_changed(view_name)
   │  └─ MainWindow._on_view_changed(view_name)
   │     ├─ If "chats": content_stack.setCurrentWidget(chat_widget)
   │     ├─ If "documents": 
   │     │  ├─ content_stack.setCurrentWidget(docs_widget)
   │     │  └─ docs_widget.refresh()
   │     │
   │     └─ If "settings": content_stack.setCurrentWidget(settings_widget)
   │
   └─ Stacked widget switches pages
   ```

### 4.3 Custom Classes

#### **MessageBubble (QFrame)**
```python
class MessageBubble(QFrame):
    def __init__(self, role: str, content: str, sources: list = None):
        self.role: str  # 'user' or 'assistant'
        self.content: str
        self.sources: list  # List[Source]
    
    def _setup_ui(self):
        # Style based on role
        # Content in QTextBrowser (read-only)
        # Sources in collapsible QTextBrowser
    
    def _toggle_sources(self) -> None:
        # Toggle sources visibility
    
    def append_text(self, text: str) -> None:
        # For streaming: append token and update QTextBrowser
```

#### **ChatSignals (QObject)**
```python
class ChatSignals(QObject):
    token_received = pyqtSignal(str)      # Emitted per token
    finished = pyqtSignal(object)          # Emitted on completion (RAGResponse)
    error = pyqtSignal(str)                # Emitted on error
```

#### **IngestionSignals (QObject)**
```python
class IngestionSignals(QObject):
    progress = pyqtSignal(str, float)      # (message, progress_0_to_1)
    finished = pyqtSignal(int, int)        # (doc_id, chunks_count)
    error = pyqtSignal(str)                # (error_message)
```

---

## 5. Models, Dependencies & Footprint

### 5.1 Model Files

#### **LLM Model**
```
Path: models/Qwen2.5-0.5B-Instruct-Q4_K_M.gguf
Size: ~380 MB
Format: GGUF (llama.cpp quantized)
Provider: Alibaba Qwen team
Quantization: Q4_K_M (4-bit mixed)
Context: 2048 tokens (default)
Threads: cpu_count() / 2 (conservative, e.g., 6 on 12-core)

Loading: Resolved by EmbeddedLLM._get_model_path()
├─ PyInstaller bundle: sys._MEIPASS/models/
└─ Development: project_root/models/
```

#### **Embedding Model**
```
Path: models/fastembed/BAAI/bge-small-en-v1.5/
Size: ~30 MB
Format: ONNX (onnxruntime)
Provider: HuggingFace (BAAI)
Dimensions: 384
Auto-downloaded: First run via fastembed.TextEmbedding()
Cache directory: Resolved by EmbeddedEmbeddings._get_model_cache_dir()
```

### 5.2 Dependencies (`requirements.txt`)

```
Total installed: ~80 MB (excluding models)

DESKTOP UI:
├─ PyQt6>=6.8.0              # Desktop UI framework
└─ psutil==5.9.6             # Optional: system monitoring

EMBEDDED LLM:
├─ llama-cpp-python==0.3.8   # llama.cpp Python bindings (CPU prebuilt wheels)
└─ [from: https://abetlen.github.io/llama-cpp-python/whl/cpu]

EMBEDDED EMBEDDINGS:
├─ fastembed>=0.5.0          # ONNX embeddings (no PyTorch)
├─ onnxruntime~=1.17         # ONNX Runtime (CPU, ~10 MB)
└─ huggingface-hub           # Model downloads (dependency of fastembed)

DATABASE & MATH:
├─ numpy>=2.0,<3             # Arrays, cosine similarity
└─ [sqlite3: built into Python]

DOCUMENT PROCESSING:
├─ PyPDF2>=3.0.1             # PDF extraction (~2 MB, replaces PyPDF4)
├─ python-docx==1.1.0        # DOCX parsing
├─ beautifulsoup4==4.12.2    # HTML parsing
├─ lxml>=4.9.3               # XML/HTML
├─ markdown2==2.4.10         # Markdown
└─ chardet==5.2.0            # Encoding detection

UTILITIES:
├─ python-dotenv==1.0.0      # .env file support
├─ loguru==0.7.2             # Structured logging
├─ pydantic>=2.0.0           # Settings validation
└─ pydantic-settings>=2.0.0   # Environment settings

REMOVED HEAVY DEPS (savings ~1.25 GB):
├─ torch (800 MB) → Replaced with ONNX Runtime
├─ sentence-transformers (200 MB) → Replaced with fastembed
├─ langchain (50 MB) → No external LLM APIs
├─ fastapi (20 MB) → No server
├─ chromadb (100 MB) → Replaced with SQLite
└─ streamlit (50 MB) → Removed web UI
```

### 5.3 Supported File Types

```python
config.supported_formats = [".pdf", ".docx", ".md", ".txt", ".html", ".json"]

Loading behavior:
├─ .pdf     → PyPDF2 extraction, page markers [PAGE N]
├─ .docx    → python-docx paragraph extraction
├─ .md      → Plain text (Markdown kept as-is)
├─ .txt     → Plain text with chardet encoding detection
├─ .html    → BeautifulSoup tag stripping
└─ .json    → Extract all text values from JSON structure

Max file size: 50 MB (config.max_file_size)
Supported encodings: Detected automatically via chardet
Image-based PDFs: Detected (warns if >50% pages empty)
```

---

## 6. Current Gaps & Hardcoded Limits

### 6.1 UI Features Not Implemented

| Feature | Status | Note |
|---------|--------|------|
| **Chat rename** | ❌ Missing | Only auto-title from first message |
| **User message bubble visibility** | ✅ Working | Displays immediately on Send |
| **Export chat** | ❌ Missing | No markdown/PDF export |
| **Full-screen mode** | ❌ Missing | Fixed 1400x900 window |
| **Search within chat** | ❌ Missing | No Ctrl+F in messages |
| **Document file types** | ❌ Partial | No Excel (.xlsx), CSV, images, PowerPoint |
| **OCR for scanned PDFs** | ❌ Missing | Only warns about image-based PDFs |
| **Undo/redo** | ❌ Missing | No action history |
| **Multi-select documents** | ❌ Missing | Delete one at a time |
| **Drag-drop upload** | ❌ Missing | File browser only |

### 6.2 Hardcoded Values

```python
# LLM Defaults (config.py)
llm_model = "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf"      # Hardcoded filename
llm_n_ctx = 2048                                      # Context window
llm_temperature = 0.3                                 # Conservative
llm_top_p = 0.9                                       # Nucleus sampling
llm_max_tokens = 512                                  # Per response

# Embeddings (config.py)
embedding_model = "BAAI/bge-small-en-v1.5"            # Hardcoded model
embedding_batch_size = 32                             # Batch for embedding

# Chunking (config.py)
chunk_size = 512                                      # Tokens
chunk_overlap = 50                                    # Tokens

# Retrieval (config.py)
retrieval_top_k = 20                                  # Chunks to retrieve
retrieval_score_threshold = 0.3                       # (NOT USED for hybrid)
bm25_weight = 0.5                                     # Equal BM25 + cosine

# Hybrid Search (sqlite_manager.py:402)
rrf_k = 60                                            # RRF fusion constant

# LLM Inference (embedded_llm.py)
repeat_penalty = 1.15                                 # Prevents repetition loops
n_threads = cpu_count() / 2                           # Conservative CPU usage

# UI (chat_widget.py)
auto_title_length = 40                                # First 40 chars of question

# Document Processing (config.py)
max_file_size = 52428800                              # 50 MB
empty_page_threshold = 0.5                            # 50% = likely scanned

# Sidebar (sidebar_widget.py:223)
title_truncate = 40                                   # Chars in list display
```

### 6.3 Known Limitations

| Limitation | Impact | Workaround |
|-----------|--------|-----------|
| **Single LLM model** | Can't swap models | Edit config.py, restart app |
| **Synchronous embedding** | Blocks UI during large batches | Batch size tuned to 32 |
| **SQLite single connection per thread** | No multi-threaded writes | Thread-local connections, inference lock |
| **No model caching** | Re-embeddings computed every query | (By design for accuracy) |
| **No document versioning** | Old docs replaced, can't rollback | Archive manually before delete |
| **Text extraction only** | Scanned PDFs fail silently | Recommend OCR before upload |
| **~2s LLM startup latency** | First inference slower | (Cold start, unavoidable) |
| **No multi-language support** | English-only by default | Embedding model is multilingual (untested) |

### 6.4 Resource Constraints

```
Minimum System:
├─ RAM: 8 GB (4 GB LLM + 2 GB embeddings + 2 GB app)
├─ CPU: 2 cores minimum (6+ recommended)
├─ Disk: 500 MB (models) + documents storage
└─ OS: Windows 10+ (via PyQt6)

App Footprint:
├─ Installed packages: ~80 MB
├─ LLM model: ~380 MB
├─ Embedding model: ~30 MB
├─ Database: Grows with documents (1 KB per token)
└─ Total: ~500 MB base + user data

Performance Targets:
├─ First chat query: ~2-3 seconds (LLM cold start)
├─ Subsequent queries: ~1-2 seconds (inference on 2 cores)
├─ Document upload (10 MB): ~10-15 seconds (embedding batch)
├─ Streaming tokens: 1-2 tokens/second (slow model, respects context)
└─ Chat history load: <100ms (SQLite indexed)
```

---

## 7. Summary Table

| Component | Status | Key Detail |
|-----------|--------|-----------|
| **RAG Pipeline** | ✅ Production | E2E test: 6/6 steps passing |
| **LLM Generation** | ✅ Fixed (Session 2) | Chat completion, repeat penalty=1.15 |
| **Hybrid Search** | ✅ Fixed (Session 2) | FTS5 sanitized, RRF fusion |
| **Chat UI** | ✅ Fixed (Session 2) | Auto-titling, streaming display |
| **Document Ingestion** | ✅ Working | PDF + 5 formats, page markers |
| **PDF Extraction** | ✅ Working | Real invoice data verified in DB |
| **SQLite + FTS5** | ✅ Fixed (Session 2) | Query syntax fixed, cascading deletes |
| **Persistence** | ✅ Working | AppData storage, no data loss on exit |
| **Cancel/Stop** | ✅ Working | Threading event, 5-token abort verified |
| **UI Responsiveness** | ✅ Working | Background workers, no main-thread blocks |
| **Performance** | ⚠️ Acceptable | ~1-2s per query (small model) |
| **Code Quality** | ✅ Good | Singleton patterns, thread-safe locks |

---

**End of APP_BLUEPRINT.md**

Generated by Principal Software Architect | 2026-12-04
