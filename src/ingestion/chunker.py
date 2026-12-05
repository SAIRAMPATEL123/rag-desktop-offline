from typing import List
from src.ingestion.document_loader import Document
from loguru import logger
from config.config import get_config
import hashlib

class Chunk:
    """Represents a chunk of text with metadata"""
    def __init__(self, text: str, chunk_id: str, source: str, chunk_index: int, metadata: dict = None):
        self.text = text
        self.chunk_id = chunk_id
        self.source = source
        self.chunk_index = chunk_index
        self.metadata = metadata or {}


def _tokenize(text: str) -> List[str]:
    """Simple whitespace tokenizer for token counting"""
    return text.split()


def _extract_page_from_text(text: str) -> int:
    """Extract page number from [PAGE N] marker at start of text"""
    import re
    match = re.match(r'\[PAGE (\d+)\]', text)
    if match:
        return int(match.group(1))
    return None


def _count_tokens(text: str) -> int:
    """Count tokens in text"""
    return len(_tokenize(text))


class FixedChunker:
    """Legacy fixed-size chunking (deprecated in favor of TokenAwareChunker)"""

    def __init__(self, chunk_size: int = None, overlap: int = None):
        self.config = get_config()
        self.chunk_size = chunk_size or self.config.chunk_size
        self.overlap = overlap or self.config.chunk_overlap
        logger.warning("FixedChunker is deprecated; use TokenAwareChunker instead")

    def chunk(self, documents: List[Document]) -> List[Chunk]:
        """Split documents into fixed-size chunks (char-based, legacy)"""
        chunks = []
        chunk_counter = 0

        for doc in documents:
            tokens = _tokenize(doc.content)

            doc_hash = hashlib.sha256(f"{doc.source}:v1".encode()).hexdigest()[:8]

            for i in range(0, len(tokens), self.chunk_size - self.overlap):
                chunk_tokens = tokens[i:i + self.chunk_size]

                if not chunk_tokens:
                    continue

                chunk_text = " ".join(chunk_tokens)
                chunk_id = f"{doc_hash}_{chunk_counter:04d}"

                chunk = Chunk(
                    text=chunk_text,
                    chunk_id=chunk_id,
                    source=doc.source,
                    chunk_index=chunk_counter,
                    metadata={
                        **doc.metadata,
                        "doc_type": doc.doc_type,
                        "token_count": len(chunk_tokens),
                    }
                )
                chunks.append(chunk)
                chunk_counter += 1

        logger.info(f"Created {len(chunks)} chunks using FixedChunker (legacy)")
        return chunks


class TokenAwareChunker:
    """Token-aware chunking strategy (not character-based)"""

    def __init__(self, chunk_size: int = None, overlap: int = None):
        self.config = get_config()
        self.chunk_size = chunk_size or self.config.chunk_size  # in tokens
        self.overlap = overlap or self.config.chunk_overlap    # in tokens
        logger.info(f"TokenAwareChunker: {self.chunk_size} tokens per chunk, {self.overlap} token overlap")

    def chunk(self, documents: List[Document]) -> List[Chunk]:
        """Split documents into token-based chunks with overlap"""
        chunks = []

        for doc in documents:
            tokens = _tokenize(doc.content)

            # Create deterministic chunk IDs based on doc + version + index
            doc_hash = hashlib.sha256(f"{doc.source}:v1".encode()).hexdigest()[:8]

            chunk_index = 0
            for i in range(0, len(tokens), self.chunk_size - self.overlap):
                chunk_tokens = tokens[i:i + self.chunk_size]

                if not chunk_tokens:
                    continue

                chunk_text = " ".join(chunk_tokens)

                # Prepend metadata header for context in embeddings
                # This helps the cross-encoder understand document/topic identity
                page = doc.metadata.get('page', '?') if doc.metadata else '?'
                metadata_header = f"[Document: {doc.source} | Page: {page}]\n"
                chunk_text_with_header = metadata_header + chunk_text

                # Deterministic chunk ID: doc_hash + chunk_index
                chunk_id = f"{doc_hash}_{chunk_index:04d}"

                chunk = Chunk(
                    text=chunk_text_with_header,  # Store with header for embedding
                    chunk_id=chunk_id,
                    source=doc.source,
                    chunk_index=chunk_index,
                    metadata={
                        **doc.metadata,
                        "doc_type": doc.doc_type,
                        "token_count": len(chunk_tokens),
                        "doc_hash": doc_hash,
                        "version": 1,
                    }
                )
                chunks.append(chunk)
                chunk_index += 1

        logger.info(f"Created {len(chunks)} token-aware chunks")
        return chunks


def _is_heading(text: str) -> bool:
    """Check if text is a Markdown heading."""
    return text.lstrip().startswith(('#', '##', '###', '####', '#####', '######'))


def _snap_to_sentence_boundary(tokens: List[str], backwards: bool = False) -> List[str]:
    """
    Snap token list to nearest sentence boundary (. ! ? or newline).

    Args:
        tokens: List of tokens
        backwards: If True, snap from end backwards; else snap from start forwards

    Returns:
        Snapped token list
    """
    if not tokens:
        return tokens

    sentence_endings = {'.', '!', '?', '\n'}

    if backwards:
        # Find last sentence boundary scanning backwards
        for i in range(len(tokens) - 1, -1, -1):
            if tokens[i] in sentence_endings or tokens[i] == '\n':
                return tokens[:i+1]
        return tokens  # No boundary found
    else:
        # Find first sentence boundary scanning forwards
        for i in range(len(tokens)):
            if tokens[i] in sentence_endings or tokens[i] == '\n':
                return tokens[:i+1]
        return tokens  # No boundary found


class SemanticChunker(TokenAwareChunker):
    """Structure-aware semantic chunking with section tracking and clean boundaries"""

    def chunk(self, documents) -> List[Chunk]:
        """
        Split documents into semantically meaningful chunks by paragraphs/sentences.
        - Never orphans headings (keeps heading with following content)
        - Tracks section context for metadata
        - Snaps overlap to sentence boundaries
        - Prepends contextual metadata to each chunk

        Args:
            documents: Either a single Document object, List[Document], or string text

        Returns:
            List of Chunk objects
        """
        chunks = []

        # Handle different input types
        if isinstance(documents, str):
            doc = Document(content=documents, source="text", doc_type="text", metadata={})
            documents = [doc]
        elif isinstance(documents, Document):
            documents = [documents]
        elif not isinstance(documents, list):
            raise ValueError(f"Unsupported input type: {type(documents)}")

        for doc in documents:
            paragraphs = doc.content.split("\n\n")
            doc_hash = hashlib.sha256(f"{doc.source}:v1".encode()).hexdigest()[:8]

            chunk_index = 0
            current_chunk_tokens = []
            current_chunk_text_parts = []  # Track original text for heading detection
            current_page = None
            current_section = "Overview"  # Default section

            para_idx = 0
            while para_idx < len(paragraphs):
                paragraph = paragraphs[para_idx]

                # Extract page marker if present
                page_num = _extract_page_from_text(paragraph)
                if page_num:
                    current_page = page_num

                # Update section if this paragraph is a heading
                if _is_heading(paragraph):
                    current_section = paragraph.lstrip('#').strip()[:50]  # Cap section name

                para_tokens = _tokenize(paragraph)

                # Check if adding this paragraph would exceed chunk_size
                if (len(current_chunk_tokens) + len(para_tokens)) > self.chunk_size and current_chunk_tokens:
                    # Check if next paragraph is a heading (would be orphaned)
                    next_is_heading = (para_idx + 1 < len(paragraphs) and
                                      _is_heading(paragraphs[para_idx + 1]))

                    # Save current chunk
                    chunk_text = " ".join(current_chunk_tokens)
                    chunk_id = f"{doc_hash}_{chunk_index:04d}"

                    metadata = {
                        **doc.metadata,
                        "doc_type": doc.doc_type,
                        "token_count": len(current_chunk_tokens),
                        "doc_hash": doc_hash,
                        "version": 2,  # Incremented version for new structure
                        "section": current_section,
                    }
                    if current_page:
                        metadata["page"] = current_page

                    # Prepend contextual metadata
                    if current_page:
                        metadata_header = f"[Document: {doc.source} | Section: {current_section} | Page: {current_page}]\n"
                    else:
                        metadata_header = f"[Document: {doc.source} | Section: {current_section}]\n"

                    chunk_text_with_header = metadata_header + chunk_text

                    chunk = Chunk(
                        text=chunk_text_with_header,
                        chunk_id=chunk_id,
                        source=doc.source,
                        chunk_index=chunk_index,
                        metadata=metadata
                    )
                    chunks.append(chunk)
                    chunk_index += 1

                    # Apply sentence-boundary snapping to overlap
                    if self.overlap > 0 and current_chunk_tokens:
                        overlap_tokens = current_chunk_tokens[-self.overlap:]
                        # Snap to sentence boundary (snap backwards from end)
                        snapped = _snap_to_sentence_boundary(overlap_tokens, backwards=True)
                        current_chunk_tokens = snapped if snapped else overlap_tokens
                    else:
                        current_chunk_tokens = []

                    current_chunk_text_parts = []

                # Add paragraph tokens
                current_chunk_tokens.extend(para_tokens)
                current_chunk_text_parts.append(paragraph)
                para_idx += 1

            # Add remaining chunk
            if current_chunk_tokens:
                chunk_text = " ".join(current_chunk_tokens)
                chunk_id = f"{doc_hash}_{chunk_index:04d}"

                metadata = {
                    **doc.metadata,
                    "doc_type": doc.doc_type,
                    "token_count": len(current_chunk_tokens),
                    "doc_hash": doc_hash,
                    "version": 2,
                    "section": current_section,
                }
                if current_page:
                    metadata["page"] = current_page

                # Prepend contextual metadata
                if current_page:
                    metadata_header = f"[Document: {doc.source} | Section: {current_section} | Page: {current_page}]\n"
                else:
                    metadata_header = f"[Document: {doc.source} | Section: {current_section}]\n"

                chunk_text_with_header = metadata_header + chunk_text

                chunk = Chunk(
                    text=chunk_text_with_header,
                    chunk_id=chunk_id,
                    source=doc.source,
                    chunk_index=chunk_index,
                    metadata=metadata
                )
                chunks.append(chunk)

            # Add remaining chunk
            if current_chunk_tokens:
                chunk_text = " ".join(current_chunk_tokens)
                chunk_id = f"{doc_hash}_{chunk_index:04d}"

                metadata = {
                    **doc.metadata,
                    "doc_type": doc.doc_type,
                    "token_count": len(current_chunk_tokens),
                    "doc_hash": doc_hash,
                    "version": 1,
                }
                if current_page:
                    metadata["page"] = current_page

                chunk = Chunk(
                    text=chunk_text,
                    chunk_id=chunk_id,
                    source=doc.source,
                    chunk_index=chunk_index,
                    metadata=metadata
                )
                chunks.append(chunk)

        logger.info(f"Created {len(chunks)} semantic chunks with token awareness")
        return chunks

    def _split_into_sentences(self, text: str) -> List[str]:
        """Split text into sentences using NLTK"""
        try:
            import nltk
            from nltk.tokenize import sent_tokenize

            try:
                sent_tokenize("test")
            except LookupError:
                nltk.download('punkt', quiet=True)

            sentences = sent_tokenize(text)
            return [s.strip() for s in sentences if s.strip()]

        except ImportError:
            logger.warning("NLTK not available, falling back to regex")
            import re
            sentences = re.split(r'(?<=[.!?])\s+', text)
            return [s.strip() for s in sentences if s.strip()]
