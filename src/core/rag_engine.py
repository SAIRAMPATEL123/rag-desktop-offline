"""
RAG Engine - Main orchestrator for document ingestion and question answering
Integrates SQLite, embeddings, and LLM with hybrid search
"""
import os
import hashlib
import threading
from pathlib import Path
from typing import List, Dict, Any, Optional, Callable, Tuple
from dataclasses import dataclass
from loguru import logger

from src.core.sqlite_manager import SQLiteManager, Document, Chunk, ChatMessage
from src.core.embedded_llm import EmbeddedLLM
from src.core.embedded_embeddings import EmbeddedEmbeddings
from src.core.reranker import CrossEncoderReranker
from src.core.query_decomposer import QueryDecomposer
from src.core.tabular_query_engine import TabularQueryEngine


@dataclass
class Source:
    """Source citation"""
    document: str
    page: Optional[int]
    content: str
    score: float


@dataclass
class RAGResponse:
    """RAG query response"""
    question: str
    answer: str
    sources: List[Source]
    cancelled: bool = False


class RAGEngine:
    """
    Main RAG engine - singleton, thread-safe

    Features:
    - Document ingestion with chunking and embedding
    - Hybrid search (FTS5 BM25 + cosine similarity via RRF)
    - LLM generation with streaming and cancel support
    - Chat session management
    """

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

        # Initialize components
        self.db = SQLiteManager()
        self.llm = EmbeddedLLM()
        self.embeddings = EmbeddedEmbeddings()
        self.reranker = CrossEncoderReranker()  # Cross-encoder for semantic reranking
        self.query_decomposer = QueryDecomposer(self.db)
        self.tabular_engine = TabularQueryEngine(self.db)

        # Configuration (defaults)
        self.chunk_size = 256  # Reduced for better precision
        self.chunk_overlap = 40  # Reduced overlap with smaller chunks
        self.top_k = 20
        self.similarity_threshold = 0.3
        self.temperature = 0.1  # Lower temperature for factual precision
        self.max_tokens = 512

        logger.info("RAG Engine initialized")

    def initialize_models(self,
                         llm_model: str = "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
                         embedding_model: str = "BAAI/bge-small-en-v1.5",
                         n_ctx: int = 2048,
                         verbose: bool = False):
        """
        Initialize LLM and embedding models

        Args:
            llm_model: GGUF model filename
            embedding_model: Embedding model name
            n_ctx: LLM context window
            verbose: Enable verbose logging

        Raises:
            FileNotFoundError: If models not found in local directory
        """
        logger.info("Initializing models...")

        # Initialize embedding model first (faster)
        try:
            self.embeddings.initialize(model_name=embedding_model)
        except Exception as e:
            logger.error(f"Failed to initialize embedding model: {e}")
            raise

        # Initialize LLM
        try:
            self.llm.initialize(
                model_name=llm_model,
                n_ctx=n_ctx,
                verbose=verbose
            )
        except Exception as e:
            logger.error(f"Failed to initialize LLM: {e}")
            raise

        logger.info("All models initialized successfully")

    def is_ready(self) -> bool:
        """Check if engine is ready (models loaded)"""
        return self.llm.is_initialized() and self.embeddings.is_initialized()

    # === Document Ingestion ===

    def ingest_document(self,
                       file_path: str,
                       progress_callback: Optional[Callable[[str, float], None]] = None) -> Tuple[int, int]:
        """
        Ingest a document: load → chunk → embed → store
        Supports both regular documents (PDF, DOCX, etc.) and spreadsheets (XLSX, CSV)

        Args:
            file_path: Path to document
            progress_callback: Optional callback(message, progress_0_to_1)

        Returns:
            (document_id, chunks_count)

        Raises:
            FileNotFoundError: If file doesn't exist
            ValueError: If unsupported file type
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {file_path}")

        file_path = os.path.abspath(file_path)
        filename = Path(file_path).name
        file_type = Path(file_path).suffix.lower().lstrip('.')
        file_size = os.path.getsize(file_path)

        logger.info(f"Ingesting document: {filename}")

        # Check if this is a spreadsheet
        if file_type in ['xlsx', 'csv']:
            return self._ingest_spreadsheet(file_path, progress_callback)

        # Progress: 0% - Starting
        if progress_callback:
            progress_callback(f"Loading {filename}...", 0.0)

        # 1. Load document
        try:
            from src.ingestion.document_loader import DocumentLoader
            loader = DocumentLoader()
            doc_text = loader.load_file(file_path)
        except Exception as e:
            logger.error(f"Failed to load document: {e}")
            # Store error in database
            doc_hash = self._compute_hash(file_path)
            doc = Document(
                id=None,
                filename=filename,
                file_path=file_path,
                file_type=file_type,
                file_size=file_size,
                doc_hash=doc_hash,
                page_count=None,
                status='error',
                error_message=str(e),
                created_at=None,
                indexed_at=None
            )
            doc_id = self.db.add_document(doc)
            raise

        # Progress: 20% - Loaded
        if progress_callback:
            progress_callback(f"Chunking {filename}...", 0.2)

        # 2. Chunk document
        try:
            from src.ingestion.chunker import SemanticChunker
            chunker = SemanticChunker(
                chunk_size=self.chunk_size,
                overlap=self.chunk_overlap
            )
            text_chunks = chunker.chunk(doc_text)
        except Exception as e:
            logger.error(f"Failed to chunk document: {e}")
            raise

        logger.info(f"Created {len(text_chunks)} chunks")

        # Progress: 40% - Chunked
        if progress_callback:
            progress_callback(f"Embedding {filename}...", 0.4)

        # 3. Generate embeddings
        try:
            chunk_texts = [chunk.text for chunk in text_chunks]
            embeddings = self.embeddings.embed_documents(chunk_texts, batch_size=32)
        except Exception as e:
            logger.error(f"Failed to generate embeddings: {e}")
            raise

        # Progress: 70% - Embedded
        if progress_callback:
            progress_callback(f"Storing {filename}...", 0.7)

        # 4. Store in database
        doc_hash = self._compute_hash(file_path)

        # Add document record
        doc = Document(
            id=None,
            filename=filename,
            file_path=file_path,
            file_type=file_type,
            file_size=file_size,
            doc_hash=doc_hash,
            page_count=None,  # TODO: Extract from PDF metadata
            status='processing',
            error_message=None,
            created_at=None,
            indexed_at=None
        )

        doc_id = self.db.add_document(doc)

        # Add chunks with embeddings
        db_chunks = []
        for idx, (text_chunk, embedding) in enumerate(zip(text_chunks, embeddings)):
            chunk = Chunk(
                id=None,
                document_id=doc_id,
                page=text_chunk.metadata.get('page'),
                chunk_index=idx,
                content=text_chunk.text,
                token_count=text_chunk.metadata.get('token_count', len(text_chunk.text) // 4),
                embedding=embedding
            )
            db_chunks.append(chunk)

        self.db.add_chunks(db_chunks)

        # Update document status
        self.db.update_document_status(doc_id, 'indexed')

        # Progress: 100% - Complete
        if progress_callback:
            progress_callback(f"Indexed {filename}", 1.0)

        logger.info(f"Document ingested successfully: {filename} ({len(db_chunks)} chunks)")

        return doc_id, len(db_chunks)

    def _compute_hash(self, file_path: str) -> str:
        """Compute SHA256 hash of file (first 8 chars)"""
        hasher = hashlib.sha256()
        with open(file_path, 'rb') as f:
            # Read in chunks to handle large files
            for chunk in iter(lambda: f.read(4096), b''):
                hasher.update(chunk)
        return hasher.hexdigest()[:8]

    # === Query & Search ===

    def query(self,
             question: str,
             session_id: Optional[int] = None,
             top_k: Optional[int] = None,
             temperature: Optional[float] = None,
             max_tokens: Optional[int] = None,
             cancel_event: Optional[threading.Event] = None,
             stream_callback: Optional[Callable[[str], None]] = None,
             document_ids: Optional[List[int]] = None) -> RAGResponse:
        """
        Answer a question using RAG pipeline

        Pipeline:
        1. Check for simple greeting (skip retrieval if detected)
        2. Embed query
        3. Hybrid search (FTS5 BM25 + cosine similarity via RRF)
        4. Filter by similarity threshold
        5. Build prompt with context
        6. Generate answer with LLM (streaming)
        7. Store in chat history (if session_id provided)

        Args:
            document_ids: Optional list of document IDs to scope search to.
                         If None (default), searches all documents.
                         If empty list, returns message indicating no documents selected.

        Args:
            question: User question
            session_id: Chat session ID (optional, for history)
            top_k: Number of chunks to retrieve
            temperature: LLM temperature
            max_tokens: Max tokens to generate
            cancel_event: Cancel flag
            stream_callback: Token stream callback

        Returns:
            RAGResponse with answer and sources
        """
        if not self.is_ready():
            raise RuntimeError("RAG engine not ready. Initialize models first.")

        # Check if document_ids is explicitly empty (no documents selected)
        if document_ids is not None and len(document_ids) == 0:
            response = RAGResponse(
                question=question,
                answer="No documents are selected for search. Please select one or more documents to query.",
                sources=[],
                cancelled=False
            )
            if session_id:
                self._store_chat_message(session_id, question, response.answer, [])
            return response

        top_k = top_k or self.top_k
        temperature = temperature or self.temperature
        max_tokens = max_tokens or self.max_tokens

        # Parse @filename mentions and extract document_ids from them
        cleaned_question, at_mention_doc_ids = self.query_decomposer.parse_at_mentions(question)
        if at_mention_doc_ids:
            # If @mention provides document_ids, use them (or intersect with UI-selected)
            if document_ids:
                # Intersect: only documents mentioned in both
                document_ids = [d for d in document_ids if d in at_mention_doc_ids]
            else:
                # Use only @mention documents
                document_ids = at_mention_doc_ids
            question = cleaned_question  # Use cleaned question without @mentions

        logger.info(f"Query: {question[:100]}... (document_ids={document_ids})")

        # 0. Check for document listing questions (typo-tolerant, explicit phrases only)
        normalized = question.lower().strip().rstrip('.,!?;:')

        # Match ONLY explicit "list documents" / "show files" type questions
        # Phrases: "list", "show", "what documents", "which documents", "what files", etc.
        listing_patterns = {
            'list documents', 'list files', 'list docs', 'list pdfs',
            'show documents', 'show files', 'show docs', 'show pdfs',
            'what documents', 'what files', 'what docs',
            'which documents', 'which files', 'which docs',
            'documents uploaded', 'files uploaded',
            'what have you uploaded', 'what do i have uploaded',
            'files i have uploaded', 'files i\'ve ingested', 'files have you ingested',
        }

        # Tabular filter keywords that indicate a spreadsheet query, not document listing
        tabular_keywords = {
            'where', 'with', 'status', 'bugs', 'issues', 'rows',
            'empty', 'null', 'missing', 'blank', 'assigned', 'assignee',
        }

        # Check if normalized question contains tabular keywords (don't treat as document listing)
        has_tabular_keywords = any(keyword in normalized for keyword in tabular_keywords)

        # Check if normalized question contains any explicit listing pattern
        is_listing_question = any(pattern in normalized for pattern in listing_patterns)

        # Only treat as document listing if it has explicit document/file noun AND no tabular keywords
        if is_listing_question and not has_tabular_keywords:
            logger.info(f"Detected document listing question")

            # Fetch all indexed documents from database
            try:
                all_docs = self.db.get_all_documents()
                if not all_docs:
                    answer = "No documents have been uploaded yet. Please upload some documents first."
                else:
                    # Build a clean bulleted list
                    doc_lines = []
                    for doc in all_docs:
                        if doc.status == 'indexed':
                            # Format: "filename (PDF, 3 pages)" or "filename (Type)"
                            file_type = doc.file_type.upper() if doc.file_type else "File"
                            if doc.page_count:
                                doc_info = f"{doc.filename} ({file_type}, {doc.page_count} pages)"
                            else:
                                doc_info = f"{doc.filename} ({file_type})"
                            doc_lines.append(doc_info)

                    if doc_lines:
                        answer = "You have uploaded the following documents:\n\n" + "\n".join(f"• {line}" for line in doc_lines)
                    else:
                        answer = "No documents have been indexed yet."

                response = RAGResponse(
                    question=question,
                    answer=answer,
                    sources=[],  # No sources for document listing
                    cancelled=False
                )

                # Store in chat history
                if session_id:
                    self._store_chat_message(session_id, question, answer, [])

                return response
            except Exception as e:
                logger.error(f"Failed to list documents: {e}")
                # Fall through to normal RAG pipeline if error

        # 1. Check for simple greetings (no retrieval needed)
        simple_greetings = {'hi', 'hello', 'hey', 'good morning', 'good evening', 'thanks', 'thank you', 'bye'}

        if normalized in simple_greetings:
            logger.info(f"Detected greeting: {normalized}")

            # Build greeting prompt without context
            prompt = self.llm.build_rag_prompt(
                question=question,
                context_chunks=[],
                n_ctx=2048,
                max_tokens=max_tokens,
                buffer_tokens=128,
                doc_names=None
            )

            # Generate greeting response
            try:
                answer = self.llm.generate(
                    prompt=prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    cancel_event=cancel_event,
                    stream_callback=stream_callback
                )
                cancelled = cancel_event and cancel_event.is_set()
                if cancelled:
                    answer = "[Generation cancelled by user]"
            except Exception as e:
                logger.error(f"LLM generation failed: {e}")
                answer = f"Error generating answer: {e}"
                cancelled = False

            # Return response with no sources
            response = RAGResponse(
                question=question,
                answer=answer,
                sources=[],
                cancelled=cancelled
            )

            if session_id and not cancelled:
                self._store_chat_message(session_id, question, answer, [])

            return response

        # 1. Decompose compound queries and route to appropriate engines
        sub_queries = self.query_decomposer.decompose(question)

        if len(sub_queries) > 1:
            # Multi-route orchestration
            return self._handle_multi_route_query(
                sub_queries, session_id, temperature, max_tokens,
                cancel_event, stream_callback
            )

        # Single query - check if document_overview, tabular, otherwise use RAG pipeline
        if sub_queries and sub_queries[0]['type'] == 'document_overview':
            # Return document overview summary
            try:
                all_docs = self.db.get_all_documents()
                if not all_docs:
                    answer = "No documents have been uploaded yet."
                else:
                    doc_lines = []
                    for doc in all_docs:
                        if doc.status == 'indexed':
                            file_type = doc.file_type.upper() if doc.file_type else "File"
                            doc_info = f"**{doc.filename}** ({file_type}"

                            # Add sheet info for spreadsheets
                            try:
                                schemas = self.db.get_spreadsheet_schemas(doc.id)
                                if schemas:
                                    sheet_names = ", ".join(s['sheet_name'] for s in schemas)
                                    doc_info += f", sheets: {sheet_names}"
                            except:
                                pass

                            # Add page/chunk count
                            if doc.page_count:
                                doc_info += f", {doc.page_count} pages"

                            doc_info += ")"
                            doc_lines.append(doc_info)

                    if doc_lines:
                        answer = "**Available Documents:**\n\n" + "\n".join(f"• {line}" for line in doc_lines)
                    else:
                        answer = "No indexed documents found."

                response = RAGResponse(
                    question=question,
                    answer=answer,
                    sources=[],
                    cancelled=False
                )

                if session_id:
                    self._store_chat_message(session_id, question, answer, [])

                return response
            except Exception as e:
                logger.error(f"Failed to get document overview: {e}")
                # Fall through to normal pipeline

        elif sub_queries and sub_queries[0]['type'] == 'tabular_exact':
            # Route single tabular query to TabularQueryEngine
            try:
                # First check if this is an aggregation query
                agg_type = self.tabular_engine.detect_aggregation_type(question)

                if agg_type:
                    # Handle aggregation query
                    all_agg_results = []
                    docs = self.db.get_all_documents()
                    # Filter to scoped documents if specified
                    if document_ids:
                        docs = [d for d in docs if d.id in document_ids]

                    for doc in docs:
                        schemas = self.db.get_spreadsheet_schemas(doc.id)
                        if not schemas:
                            continue

                        # Execute appropriate aggregation
                        if agg_type == 'count':
                            agg_result = self.tabular_engine.execute_count_aggregation(question, doc.id)
                        elif agg_type == 'group_by':
                            agg_result = self.tabular_engine.execute_group_by_aggregation(question, doc.id)
                        elif agg_type in ['sum', 'avg']:
                            agg_result = self.tabular_engine.execute_sum_aggregation(question, doc.id)
                        else:
                            agg_result = None

                        if agg_result:
                            agg_result['document_name'] = doc.filename
                            all_agg_results.append(agg_result)

                    # Format aggregation results as Markdown
                    if all_agg_results:
                        # For COUNT aggregations with multiple documents, combine totals
                        if agg_type == 'count' and len(all_agg_results) > 1:
                            # Combine counts from all documents
                            combined_total = sum(r.get('total', 0) for r in all_agg_results)
                            combined_per_sheet = {}
                            # For filter label, find the first non-empty one
                            combined_filter = 'no filters'
                            for agg_result in all_agg_results:
                                if not combined_filter.startswith('no filters') and agg_result.get('filter_applied'):
                                    combined_filter = agg_result.get('filter_applied')
                                    break
                                for sheet, count in agg_result.get('per_sheet', {}).items():
                                    combined_per_sheet[sheet] = combined_per_sheet.get(sheet, 0) + count

                            # For value-only counts, prefer the filter_applied that has a column detected
                            for agg_result in all_agg_results:
                                filter_label = agg_result.get('filter_applied', '')
                                if filter_label and ' = ' in filter_label:  # Has "Column = Value" format
                                    combined_filter = filter_label
                                    break

                            answer = f"""**Count Result ({combined_filter}):**
- **Total:** {combined_total} rows

**Per Sheet:**"""
                            for sheet, count in sorted(combined_per_sheet.items()):
                                answer += f"\n- {sheet}: {count} rows"
                        else:
                            # Single document or scoped query: show individual results
                            formatted_lines = []
                            for agg_result in all_agg_results:
                                doc_name = agg_result['document_name']
                                formatted = self.tabular_engine.format_aggregation_result_as_text(agg_result, doc_name)
                                if len(all_agg_results) > 1:
                                    formatted_lines.append(f"**From {doc_name}:**")
                                    formatted_lines.append(formatted)
                                else:
                                    formatted_lines.append(formatted)
                            answer = "\n\n".join(formatted_lines)

                        response = RAGResponse(
                            question=question,
                            answer=answer,
                            sources=[],
                            cancelled=False
                        )

                        if session_id:
                            self._store_chat_message(session_id, question, answer, [])

                        return response
                else:
                    # Regular tabular filter query
                    all_results = []
                    docs = self.db.get_all_documents()
                    # Filter to scoped documents if specified
                    if document_ids:
                        docs = [d for d in docs if d.id in document_ids]

                    # Search across all documents and sheets
                    for doc in docs:
                        schemas = self.db.get_spreadsheet_schemas(doc.id)
                        if schemas:
                            # Get results from all sheets in this document
                            doc_results = self.tabular_engine.execute_tabular_query_multi_sheet(
                                question,
                                doc.id
                            )
                            if doc_results:
                                # Tag each result with document name for provenance
                                for result in doc_results:
                                    result['document_name'] = doc.filename
                                all_results.extend(doc_results)

                # If we found any results, format and return
                if all_results:
                    # Group by document if multiple documents
                    if len({r['document_name'] for r in all_results}) > 1:
                        # Multiple documents: format with document labels
                        formatted_lines = []
                        for result in all_results:
                            doc_name = result['document_name']
                            sheet_name = result.get('sheet_name', 'Sheet')
                            row_number = result['row_number']
                            row_dict = result['data']
                            columns = result['columns']

                            formatted_lines.append(f"[{doc_name} | Sheet: {sheet_name} | Row: {row_number}]")
                            for col in columns:
                                val = row_dict.get(col, '')
                                if isinstance(val, float) and val.is_integer():
                                    val = int(val)
                                if val is not None and str(val).strip():
                                    formatted_lines.append(f"  {col}: {val}")
                            formatted_lines.append("")
                        formatted = f"Found {len(all_results)} matching rows:\n\n" + "\n".join(formatted_lines)
                    else:
                        # Single document: use standard formatting with intent-aware modes
                        doc_name = all_results[0]['document_name']
                        formatted = self.tabular_engine.format_results_as_text(all_results, doc_name, question=question)

                    response = RAGResponse(
                        question=question,
                        answer=formatted,
                        sources=[],
                        cancelled=False
                    )
                    if session_id:
                        self._store_chat_message(session_id, question, formatted, [])
                    logger.info(f"Tabular query returned {len(all_results)} rows from {len({r['document_name'] for r in all_results})} document(s)")
                    return response
            except Exception as e:
                logger.warning(f"Tabular routing failed: {e}, falling back to RAG")
                import traceback
                traceback.print_exc()
                # Fall through to RAG pipeline

        # Single semantic query - use existing RAG pipeline
        # 2. Embed query
        try:
            query_embedding = self.embeddings.embed_query(question)
        except Exception as e:
            logger.error(f"Failed to embed query: {e}")
            raise

        # 2. Hybrid search (FTS5 BM25 + cosine similarity via RRF)
        # Retrieve top 15 candidates for cross-encoder reranking
        try:
            # Try hybrid search first (get top 15 for reranking)
            search_results = self.db.search_hybrid(
                query=question,
                query_embedding=query_embedding,
                top_k=15,  # Retrieve more candidates for reranking
                bm25_weight=0.5,  # Equal weighting for BM25 and cosine
                cosine_threshold=0.35,  # Filter low-relevance chunks
                document_ids=document_ids  # Apply document scope
            )

            # Fallback to cosine-only if FTS5 fails
            if not search_results:
                logger.warning("Hybrid search returned no results, falling back to cosine-only")
                search_results = self.db.search_cosine_only(
                    query_embedding=query_embedding,
                    top_k=15,  # Get top 15 for reranking
                    threshold=self.similarity_threshold
                )

        except Exception as e:
            logger.error(f"Search failed: {e}")
            # Fallback to cosine-only
            search_results = self.db.search_cosine_only(
                query_embedding=query_embedding,
                top_k=15,  # Get top 15 for reranking
                threshold=self.similarity_threshold
            )

        logger.info(f"Retrieved {len(search_results)} candidates for reranking")

        # 2b. Cross-encoder reranking for semantic relevance
        if search_results and self.reranker.is_available():
            # Extract chunk texts for reranking
            candidate_texts = [chunk.content for chunk, _ in search_results]
            candidate_chunks = [chunk for chunk, _ in search_results]

            # Rerank with cross-encoder
            reranked = self.reranker.rerank(question, candidate_texts)
            logger.info(f"Reranked {len(reranked)} chunks by semantic relevance")

            # Apply HARD relevance cutoff: keep only chunks with score >= 0.0
            # Cross-encoder scores range from ~-10 (irrelevant) to ~+15 (highly relevant)
            # Only semantically relevant chunks (score >= 0.0) are used for LLM context
            filtered_results = []
            if reranked:
                for idx, score in reranked:
                    if score >= 0.0 and idx < len(candidate_chunks):
                        filtered_results.append((candidate_chunks[idx], score))

            search_results = filtered_results[:5]  # Keep only top 5 after hard cutoff
            logger.info(f"After hard relevance cutoff (score >= 0.0): {len(search_results)} chunks")

            # 2c. Neighbor-chunk expansion for cut-off lists/rules
            # (SKIP for spreadsheet rows to prevent cross-row bleed)
            # Aggressively expand: for each chunk that passed hard cutoff, fetch next chunk from same doc
            # This ensures multi-part rules, lists, and heading+body pairs stay intact
            expanded_results = []
            seen_indices = set()

            for chunk, score in search_results:
                expanded_results.append((chunk, score))
                seen_indices.add((chunk.document_id, chunk.chunk_index))

                # NEVER apply neighbor expansion to table rows (prevents Row N+1 bleed)
                if chunk.chunk_type == "table_row":
                    continue

                # Fetch next chunk from same document (neighbor expansion)
                # This is aggressive: always try to get the following chunk to complete multi-part rules
                if len(expanded_results) < 5:  # Still room to add
                    neighbor = self.db.get_adjacent_chunk(chunk.document_id, chunk.chunk_index, offset=1)
                    if neighbor and (neighbor.document_id, neighbor.chunk_index) not in seen_indices:
                        # Always expand if next chunk from same doc (not scored separately, just continuation)
                        expanded_results.append((neighbor, score))  # Same score as parent
                        seen_indices.add((neighbor.document_id, neighbor.chunk_index))
                        logger.debug(f"Neighbor expansion: added chunk {neighbor.chunk_index} after {chunk.chunk_index}")

            search_results = expanded_results
            logger.info(f"After neighbor expansion: {len(search_results)} chunks")
        else:
            # No reranker available, fall back to top 5 from initial retrieval
            search_results = search_results[:5]
            logger.warning("Cross-encoder unavailable; using top 5 from BM25+cosine")

        # 3. Use search results directly (RRF already ranked them)
        # Note: Don't apply similarity threshold to hybrid RRF scores (different scale than cosine)
        if not search_results:
            # No relevant information found
            answer = "I don't have enough relevant information in the documents to answer this question."
            sources = []

            response = RAGResponse(
                question=question,
                answer=answer,
                sources=sources,
                cancelled=False
            )

            # Store in chat history
            if session_id:
                self._store_chat_message(session_id, question, answer, sources)

            return response

        # 4. Build doc_names map and track which chunks to use
        doc_names = {}
        chunks_to_use = []

        for chunk, score in search_results:
            if chunk.document_id not in doc_names:
                doc = self.db.get_document_by_id(chunk.document_id)
                doc_names[chunk.document_id] = doc.filename if doc else f"Document #{chunk.document_id}"
            chunks_to_use.append((chunk, score))

        # 4. Build prompt with context (enforce token budget)
        # This will filter chunks based on token budget and return used chunks
        prompt, used_chunks = self.llm.build_rag_prompt_with_tracking(
            question=question,
            context_chunks=chunks_to_use,
            n_ctx=2048,
            max_tokens=max_tokens,
            buffer_tokens=128,
            doc_names=doc_names
        )

        # 5. Generate answer with streaming
        try:
            answer = self.llm.generate(
                prompt=prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                cancel_event=cancel_event,
                stream_callback=stream_callback
            )

            # Check if cancelled
            cancelled = cancel_event and cancel_event.is_set()

            if cancelled:
                answer = "[Generation cancelled by user]"

        except Exception as e:
            logger.error(f"LLM generation failed: {e}")
            answer = f"Error generating answer: {e}"
            cancelled = False

        # 6. Prepare sources from chunks that were actually used in the prompt
        # This ensures sources align with the LLM's context
        seen = set()
        sources = []
        for chunk, score in used_chunks:
            # Get document info
            doc = self.db.get_document_by_id(chunk.document_id)
            doc_name = doc.filename if doc else "Unknown"

            # Deduplicate by (document_id, page)
            key = (chunk.document_id, chunk.page)
            if key in seen:
                continue
            seen.add(key)

            source = Source(
                document=doc_name,
                page=chunk.page,
                content=chunk.content[:300] + "..." if len(chunk.content) > 300 else chunk.content,
                score=float(score)
            )
            sources.append(source)

        response = RAGResponse(
            question=question,
            answer=answer,
            sources=sources,
            cancelled=cancelled
        )

        # 7. Store in chat history
        if session_id and not cancelled:
            self._store_chat_message(session_id, question, answer, sources)

        logger.info(f"Query completed (sources: {len(sources)})")

        return response

    def _handle_multi_route_query(self, sub_queries: List[Dict[str, Any]],
                                 session_id: Optional[int],
                                 temperature: float,
                                 max_tokens: int,
                                 cancel_event: Optional[threading.Event],
                                 stream_callback: Optional[Callable[[str], None]]) -> RAGResponse:
        """
        Execute multiple sub-queries through appropriate routes (tabular or semantic)
        and combine results with clean section labels
        """
        combined_answer = ""
        all_sources = []
        full_question = " ".join([sq['text'] for sq in sub_queries])

        # Get available spreadsheet schemas
        try:
            docs = self.db.get_all_documents()
            available_schemas = []
            for doc in docs:
                schemas = self.db.get_spreadsheet_schemas(doc.id)
                available_schemas.extend(schemas)
        except Exception:
            available_schemas = []

        for idx, sub_query in enumerate(sub_queries):
            if cancel_event and cancel_event.is_set():
                logger.info("Query cancelled during multi-route execution")
                break

            logger.info(f"Executing sub-query {idx + 1}: {sub_query['text'][:60]}...")

            # Route based on type
            if sub_query['type'] == 'tabular_exact' and available_schemas:
                # Route to tabular engine - search across all sheets
                try:
                    all_results = []

                    # Group schemas by document
                    docs_to_check = {}
                    for schema in available_schemas:
                        doc_id = schema['document_id']
                        if doc_id not in docs_to_check:
                            docs_to_check[doc_id] = []
                        docs_to_check[doc_id].append(schema)

                    # Execute query on all documents
                    for doc_id, schemas in docs_to_check.items():
                        doc = self.db.get_document_by_id(doc_id)
                        doc_name = doc.filename if doc else "Unknown"

                        # Get results from all sheets in this document
                        doc_results = self.tabular_engine.execute_tabular_query_multi_sheet(
                            sub_query['text'],
                            doc_id
                        )
                        if doc_results:
                            # Tag each result with document name
                            for result in doc_results:
                                result['document_name'] = doc_name
                            all_results.extend(doc_results)

                    # Format and add to combined answer if we have results
                    if all_results:
                        formatted = self.tabular_engine.format_results_as_text(
                            all_results,
                            all_results[0]['document_name']
                        )
                        combined_answer += f"### Part {idx + 1}: {sub_query['text']}\n\n{formatted}\n"

                except Exception as e:
                    logger.warning(f"Tabular query failed: {e}, falling back to RAG")
                    # Fall through to RAG

            if not any(f"### Part {idx + 1}" in combined_answer for _ in [1]):
                # Fall back to semantic/RAG route
                try:
                    rag_response = self.query(
                        sub_query['text'],
                        session_id=None,  # Don't store intermediate queries
                        top_k=self.top_k,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        cancel_event=cancel_event,
                        stream_callback=stream_callback
                    )

                    if rag_response.cancelled:
                        return RAGResponse(
                            question=full_question,
                            answer="[Generation cancelled by user]",
                            sources=all_sources,
                            cancelled=True
                        )

                    combined_answer += f"### Part {idx + 1}: {sub_query['text']}\n\n{rag_response.answer}\n"
                    all_sources.extend(rag_response.sources)

                except Exception as e:
                    logger.error(f"Sub-query failed: {e}")
                    combined_answer += f"### Part {idx + 1}: Error\n\nCould not process this question.\n"

        # Store combined response
        response = RAGResponse(
            question=full_question,
            answer=combined_answer,
            sources=all_sources,
            cancelled=False
        )

        if session_id:
            self._store_chat_message(session_id, full_question, combined_answer, all_sources)

        return response

    def _store_chat_message(self, session_id: int, question: str,
                           answer: str, sources: List[Source]):
        """Store question and answer in chat history"""
        import json

        # Store user message
        user_msg = ChatMessage(
            id=None,
            session_id=session_id,
            role='user',
            content=question,
            sources_json=None,
            created_at=None
        )
        self.db.add_chat_message(user_msg)

        # Store assistant message with sources
        sources_json = json.dumps([
            {
                'document': s.document,
                'page': s.page,
                'score': s.score
            }
            for s in sources
        ])

        assistant_msg = ChatMessage(
            id=None,
            session_id=session_id,
            role='assistant',
            content=answer,
            sources_json=sources_json,
            created_at=None
        )
        self.db.add_chat_message(assistant_msg)

    # === Configuration ===

    def update_config(self, **kwargs):
        """Update RAG configuration"""
        if 'chunk_size' in kwargs:
            self.chunk_size = kwargs['chunk_size']
        if 'chunk_overlap' in kwargs:
            self.chunk_overlap = kwargs['chunk_overlap']
        if 'top_k' in kwargs:
            self.top_k = kwargs['top_k']
        if 'similarity_threshold' in kwargs:
            self.similarity_threshold = kwargs['similarity_threshold']
        if 'temperature' in kwargs:
            self.temperature = kwargs['temperature']
        if 'max_tokens' in kwargs:
            self.max_tokens = kwargs['max_tokens']

        logger.info(f"Configuration updated: {kwargs}")

    def get_config(self) -> Dict[str, Any]:
        """Get current configuration"""
        return {
            'chunk_size': self.chunk_size,
            'chunk_overlap': self.chunk_overlap,
            'top_k': self.top_k,
            'similarity_threshold': self.similarity_threshold,
            'temperature': self.temperature,
            'max_tokens': self.max_tokens,
            'embedding_dim': self.embeddings.get_embedding_dimension() if self.embeddings.is_initialized() else None,
        }

    # === Stats ===

    def get_stats(self) -> Dict[str, Any]:
        """Get database statistics"""
        return self.db.get_stats()

    # === Spreadsheet Ingestion ===

    def _ingest_spreadsheet(self, file_path: str,
                           progress_callback: Optional[Callable[[str, float], None]] = None) -> Tuple[int, int]:
        """
        Ingest Excel/CSV spreadsheet with dual-path storage:
        1. Store schemas and row data in tabular tables (SQLite for deterministic querying)
        2. Store serialized chunks with embeddings (for semantic search)

        Returns:
            (document_id, chunks_count)
        """
        filename = Path(file_path).name
        file_type = Path(file_path).suffix.lower().lstrip('.')
        file_size = os.path.getsize(file_path)
        doc_hash = self._compute_hash(file_path)

        logger.info(f"Ingesting spreadsheet: {filename}")

        # Progress: 0% - Loading
        if progress_callback:
            progress_callback(f"Loading {filename}...", 0.0)

        # 1. Parse spreadsheet
        try:
            from src.ingestion.spreadsheet_parser import SpreadsheetParser
            parser = SpreadsheetParser()
            parsed_sheets = parser.parse_file(file_path)['sheets']

            if not parsed_sheets:
                raise ValueError(f"Spreadsheet {filename} has no data")

        except Exception as e:
            logger.error(f"Failed to parse spreadsheet: {e}")
            doc = Document(
                id=None,
                filename=filename,
                file_path=file_path,
                file_type=file_type,
                file_size=file_size,
                doc_hash=doc_hash,
                page_count=None,
                status='error',
                error_message=str(e),
                created_at=None,
                indexed_at=None
            )
            doc_id = self.db.add_document(doc)
            raise

        # Progress: 20% - Parsed
        if progress_callback:
            progress_callback(f"Storing {filename}...", 0.2)

        # 2. Create document record
        doc = Document(
            id=None,
            filename=filename,
            file_path=file_path,
            file_type=file_type,
            file_size=file_size,
            doc_hash=doc_hash,
            page_count=len(parsed_sheets),
            status='processing',
            error_message=None,
            created_at=None,
            indexed_at=None
        )
        doc_id = self.db.add_document(doc)
        logger.info(f"Created document record: ID={doc_id}")

        # 3. Save schemas and row data to tabular tables
        try:
            for sheet_info in parsed_sheets:
                sheet_name = sheet_info['name']
                columns = sheet_info['columns']
                rows = sheet_info['rows']

                # Save schema
                self.db.save_spreadsheet_schema(doc_id, sheet_name, columns, len(rows))
                logger.info(f"Saved schema for sheet '{sheet_name}': {len(columns)} columns, {len(rows)} rows")

                # Save rows
                self.db.save_spreadsheet_rows(doc_id, sheet_name, rows)
                logger.info(f"Saved {len(rows)} rows for sheet '{sheet_name}'")

        except Exception as e:
            logger.error(f"Failed to save spreadsheet schemas/rows: {e}")
            self.db.update_document_status(doc_id, 'error', str(e))
            # Clean up: delete document if mid-ingestion failure
            try:
                self.db.delete_document(doc_id)
                logger.info(f"Cleaned up failed document record: ID={doc_id}")
            except Exception as cleanup_err:
                logger.warning(f"Failed to cleanup document record: {cleanup_err}")
            raise

        # Progress: 40% - Embedding
        if progress_callback:
            progress_callback(f"Embedding {filename}...", 0.4)

        # 4. Serialize sheets into chunks and generate embeddings
        try:
            chunks_to_store = parser.serialize_rows_as_chunks(parsed_sheets, filename)
            logger.info(f"Created {len(chunks_to_store)} chunks from {len(parsed_sheets)} sheets")

            # Extract texts and generate embeddings
            chunk_texts = [chunk_text for chunk_text, _ in chunks_to_store]
            embeddings = self.embeddings.embed_documents(chunk_texts, batch_size=32)
            logger.info(f"Generated embeddings for {len(chunk_texts)} chunks")

        except Exception as e:
            logger.error(f"Failed to embed chunks: {e}")
            self.db.update_document_status(doc_id, 'error', str(e))
            # Clean up: delete document if mid-ingestion failure
            try:
                self.db.delete_document(doc_id)
                logger.info(f"Cleaned up failed document record: ID={doc_id}")
            except Exception as cleanup_err:
                logger.warning(f"Failed to cleanup document record: {cleanup_err}")
            raise

        # Progress: 70% - Storing chunks
        if progress_callback:
            progress_callback(f"Indexing {filename}...", 0.7)

        # 5. Store chunks in SQLite with metadata
        try:
            db_chunks = []
            for (chunk_text, chunk_metadata), embedding in zip(chunks_to_store, embeddings):
                chunk = Chunk(
                    id=None,
                    document_id=doc_id,
                    page=chunk_metadata.get('row_number'),  # Use row number as "page"
                    chunk_index=len(db_chunks),
                    content=chunk_text,
                    token_count=len(chunk_text) // 4,  # Rough estimate
                    embedding=embedding,
                    chunk_type=chunk_metadata.get('chunk_type', 'table_row'),
                    metadata=chunk_metadata
                )
                db_chunks.append(chunk)

            self.db.add_chunks(db_chunks)
            logger.info(f"Stored {len(db_chunks)} chunks in database")

        except Exception as e:
            logger.error(f"Failed to store chunks: {e}")
            self.db.update_document_status(doc_id, 'error', str(e))
            raise

        # Progress: 100% - Complete
        if progress_callback:
            progress_callback(f"Indexed {filename}", 1.0)

        # Update document status
        self.db.update_document_status(doc_id, 'indexed')

        logger.info(f"Spreadsheet ingested successfully: {filename} ({len(db_chunks)} chunks)")

        return doc_id, len(db_chunks)
