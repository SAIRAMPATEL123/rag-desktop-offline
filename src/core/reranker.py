"""
Cross-Encoder Reranker - 80MB offline model for semantic relevance ranking
Uses Xenova/ms-marco-MiniLM-L-6-v2 cached locally in models/fastembed
"""
from typing import List, Tuple
from loguru import logger


class CrossEncoderReranker:
    """Rerank chunks using cross-encoder model for semantic relevance."""

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self.model = None

    def initialize(self):
        """Lazy load cross-encoder model on first use."""
        if self.model is not None:
            return

        try:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            logger.info("Loading cross-encoder model: Xenova/ms-marco-MiniLM-L-6-v2")
            self.model = TextCrossEncoder(
                model_name="Xenova/ms-marco-MiniLM-L-6-v2",
                cache_dir="models/fastembed",
            )
            logger.info("Cross-encoder model loaded successfully")
        except ImportError:
            logger.error("fastembed not installed; reranking disabled")
            self.model = None
        except Exception as e:
            logger.error(f"Failed to load cross-encoder model: {e}")
            self.model = None

    def rerank(self, query: str, documents: List[str]) -> List[Tuple[int, float]]:
        """
        Rerank documents by relevance to query.

        Args:
            query: Question/query string
            documents: List of chunk texts to rerank

        Returns:
            List of (index, score) tuples sorted by score (highest first)
        """
        if not documents:
            return []

        if self.model is None:
            self.initialize()

        if self.model is None:
            # Fallback: return original order if model unavailable
            logger.warning("Cross-encoder unavailable; skipping reranking")
            return [(i, 0.5) for i in range(len(documents))]

        try:
            # TextCrossEncoder.rerank() returns scores in document order (Iterable[float])
            # Pair each score with its document index
            scores = list(self.model.rerank(query, documents))

            # Create (index, score) tuples and sort by score descending
            results = [(i, score) for i, score in enumerate(scores)]
            results.sort(key=lambda x: x[1], reverse=True)  # Sort by score, highest first

            return results
        except Exception as e:
            logger.error(f"Reranking failed: {e}")
            return [(i, 0.5) for i in range(len(documents))]

    def is_available(self) -> bool:
        """Check if cross-encoder is available."""
        if self.model is None:
            self.initialize()
        return self.model is not None
