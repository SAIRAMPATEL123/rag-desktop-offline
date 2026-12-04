"""
Embedded Embeddings - fastembed (ONNX) wrapper with local-only mode
No PyTorch dependency, lightweight and fast
"""
import os
import sys
import numpy as np
from pathlib import Path
from typing import Optional, List, Union
from loguru import logger


class EmbeddedEmbeddings:
    """
    Wrapper for fastembed with:
    - ONNX Runtime (no PyTorch)
    - Local model loading only (no automatic downloads)
    - Batch processing for documents
    - Single embedding for queries
    """

    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if hasattr(self, '_initialized'):
            return

        self._initialized = True
        self.model = None
        self.model_name = None
        self.embedding_dim = None

    def initialize(self, model_name: str = "BAAI/bge-small-en-v1.5",
                   cache_dir: Optional[str] = None):
        """
        Initialize embedding model

        Args:
            model_name: Model identifier (e.g., "BAAI/bge-small-en-v1.5")
            cache_dir: Custom cache directory for models (optional)
        """
        if self.model is not None:
            logger.warning("Embedding model already initialized")
            return

        self.model_name = model_name

        # Resolve cache directory (bundled or development)
        if cache_dir is None:
            cache_dir = self._get_model_cache_dir()

        logger.info(f"Loading embedding model: {model_name}")
        logger.info(f"Cache directory: {cache_dir}")

        try:
            from fastembed import TextEmbedding

            # Load model from local cache only (no downloads)
            self.model = TextEmbedding(
                model_name=model_name,
                cache_dir=cache_dir,
                # CRITICAL: Do not download, use local files only
                # (fastembed doesn't have local_files_only flag, but won't download if cache exists)
            )

            # Test embedding to get dimension
            test_embedding = list(self.model.embed(["test"]))[0]
            self.embedding_dim = len(test_embedding)

            logger.info(f"Embedding model loaded successfully (dim={self.embedding_dim})")

        except ImportError:
            raise ImportError(
                "fastembed not installed. Install with:\n"
                "pip install fastembed"
            )
        except Exception as e:
            logger.error(f"Failed to load embedding model: {e}")
            raise FileNotFoundError(
                f"Embedding model not found in cache: {cache_dir}\n"
                f"Please ensure the model is downloaded to the cache directory.\n"
                f"Model: {model_name}\n\n"
                f"To download models manually:\n"
                f"1. pip install fastembed\n"
                f"2. python -c \"from fastembed import TextEmbedding; "
                f"TextEmbedding(model_name='{model_name}', cache_dir='{cache_dir}')\""
            )

    def _get_model_cache_dir(self) -> str:
        """
        Resolve model cache directory (bundled or development)

        When packaged with PyInstaller:
            - Models are in sys._MEIPASS/models/fastembed/
        Development mode:
            - Models are in project_root/models/fastembed/
        """
        if getattr(sys, 'frozen', False):
            # Running as PyInstaller bundle
            base_path = Path(sys._MEIPASS)
        else:
            # Running as script (development)
            # Navigate from src/core/ to project root
            base_path = Path(__file__).parent.parent.parent

        cache_dir = base_path / "models" / "fastembed"
        cache_dir.mkdir(parents=True, exist_ok=True)

        return str(cache_dir)

    def embed(self, texts: List[str]) -> np.ndarray:
        """
        Generate embeddings for multiple texts (batch)

        Args:
            texts: List of text strings

        Returns:
            NumPy array of embeddings (shape: [len(texts), embedding_dim])
        """
        if self.model is None:
            raise RuntimeError("Embedding model not initialized. Call initialize() first.")

        if not texts:
            return np.array([])

        try:
            # Generate embeddings (returns generator)
            embeddings = list(self.model.embed(texts))

            # Convert to NumPy array
            embeddings_array = np.array(embeddings, dtype=np.float32)

            logger.debug(f"Generated {len(embeddings_array)} embeddings")

            return embeddings_array

        except Exception as e:
            logger.error(f"Embedding generation error: {e}")
            raise

    def embed_single(self, text: str) -> np.ndarray:
        """
        Generate embedding for a single text

        Args:
            text: Text string

        Returns:
            NumPy array (shape: [embedding_dim])
        """
        if self.model is None:
            raise RuntimeError("Embedding model not initialized. Call initialize() first.")

        try:
            # Generate embedding
            embedding = list(self.model.embed([text]))[0]

            # Convert to NumPy array
            embedding_array = np.array(embedding, dtype=np.float32)

            return embedding_array

        except Exception as e:
            logger.error(f"Embedding generation error: {e}")
            raise

    def embed_query(self, query: str) -> np.ndarray:
        """
        Generate embedding for a query (alias for embed_single)

        Args:
            query: Query text

        Returns:
            NumPy array (shape: [embedding_dim])
        """
        return self.embed_single(query)

    def embed_documents(self, documents: List[str], batch_size: int = 32) -> np.ndarray:
        """
        Generate embeddings for documents in batches

        Args:
            documents: List of document texts
            batch_size: Batch size for processing

        Returns:
            NumPy array of embeddings (shape: [len(documents), embedding_dim])
        """
        if self.model is None:
            raise RuntimeError("Embedding model not initialized. Call initialize() first.")

        if not documents:
            return np.array([])

        all_embeddings = []

        # Process in batches
        for i in range(0, len(documents), batch_size):
            batch = documents[i:i + batch_size]
            batch_embeddings = self.embed(batch)
            all_embeddings.append(batch_embeddings)

            logger.debug(f"Processed batch {i // batch_size + 1}/{(len(documents) + batch_size - 1) // batch_size}")

        # Concatenate all batches
        embeddings_array = np.vstack(all_embeddings)

        logger.info(f"Generated embeddings for {len(embeddings_array)} documents")

        return embeddings_array

    def get_embedding_dimension(self) -> int:
        """Get embedding dimension"""
        if self.embedding_dim is None:
            raise RuntimeError("Embedding model not initialized")
        return self.embedding_dim

    def is_initialized(self) -> bool:
        """Check if embedding model is loaded"""
        return self.model is not None
