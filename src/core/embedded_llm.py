"""
Embedded LLM - llama-cpp-python wrapper with streaming and cancel support
Conservative defaults for 8GB RAM laptops
"""
import os
import sys
import threading
from pathlib import Path
from typing import Generator, Optional, Callable
from loguru import logger


class EmbeddedLLM:
    """
    Wrapper for llama-cpp-python with:
    - Local model loading from models/ directory
    - Token streaming with cancel support
    - Thread-safe inference lock
    - Conservative memory defaults
    """

    _instance = None
    _lock = threading.Lock()
    _inference_lock = threading.Lock()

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
        self.llm = None
        self.model_path = None

    def initialize(self, model_name: str = "Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
                   n_ctx: int = 2048,
                   n_threads: Optional[int] = None,
                   n_batch: int = 256,
                   verbose: bool = False):
        """
        Initialize LLM model

        Args:
            model_name: GGUF model filename
            n_ctx: Context window size (default 2048 for 8GB RAM)
            n_threads: CPU threads (default: cpu_count // 2)
            n_batch: Batch size (default 256)
            verbose: Enable llama.cpp verbose logging
        """
        if self.llm is not None:
            logger.warning("LLM already initialized")
            return

        # Resolve model path (bundled or development)
        self.model_path = self._get_model_path(model_name)

        if not os.path.exists(self.model_path):
            raise FileNotFoundError(
                f"Model not found: {self.model_path}\n"
                f"Please place the GGUF model in the models/ directory.\n"
                f"Expected: {model_name}"
            )

        # Conservative defaults for 8GB RAM
        if n_threads is None:
            n_threads = max(1, os.cpu_count() // 2) if os.cpu_count() else 2

        logger.info(f"Loading LLM model: {self.model_path}")
        logger.info(f"Config: n_ctx={n_ctx}, n_threads={n_threads}, n_batch={n_batch}")

        try:
            from llama_cpp import Llama

            self.llm = Llama(
                model_path=self.model_path,
                n_ctx=n_ctx,
                n_threads=n_threads,
                n_batch=n_batch,
                n_gpu_layers=0,  # CPU-only
                verbose=verbose,
                use_mlock=False,  # Avoid memory locking issues
                use_mmap=True,    # Memory-mapped file for efficiency
            )

            logger.info("LLM model loaded successfully")

        except ImportError:
            raise ImportError(
                "llama-cpp-python not installed. Install with:\n"
                "pip install llama-cpp-python --extra-index-url "
                "https://abetlen.github.io/llama-cpp-python/whl/cpu"
            )
        except Exception as e:
            logger.error(f"Failed to load LLM model: {e}")
            raise

    def _get_model_path(self, model_name: str) -> str:
        """
        Resolve model path (bundled with PyInstaller or development mode)

        When packaged with PyInstaller:
            - Models are in sys._MEIPASS/models/
        Development mode:
            - Models are in project_root/models/
        """
        if getattr(sys, 'frozen', False):
            # Running as PyInstaller bundle
            base_path = Path(sys._MEIPASS)
        else:
            # Running as script (development)
            # Navigate from src/core/ to project root
            base_path = Path(__file__).parent.parent.parent

        model_path = base_path / "models" / model_name
        return str(model_path)

    def generate(self, prompt: str,
                max_tokens: int = 512,
                temperature: float = 0.3,
                top_p: float = 0.9,
                stop: Optional[list] = None,
                cancel_event: Optional[threading.Event] = None,
                stream_callback: Optional[Callable[[str], None]] = None) -> str:
        """
        Generate text with streaming and cancel support

        Args:
            prompt: Input prompt (will be converted to chat format)
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature (0.0-2.0)
            top_p: Nucleus sampling
            stop: Stop sequences
            cancel_event: Threading event to signal cancellation
            stream_callback: Callback function for each token (for UI updates)

        Returns:
            Generated text (empty string if cancelled)
        """
        if self.llm is None:
            raise RuntimeError("LLM not initialized. Call initialize() first.")

        with self._inference_lock:
            try:
                generated_text = ""

                # Use chat completion for proper chat template and stop tokens
                messages = [
                    {"role": "system", "content": "You are a helpful AI assistant."},
                    {"role": "user", "content": prompt}
                ]

                # Stream tokens with repeat penalty to prevent loops
                for output in self.llm.create_chat_completion(
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    stop=stop,
                    stream=True,
                    repeat_penalty=1.15  # Prevent repetition loops
                ):
                    # Check cancel flag
                    if cancel_event and cancel_event.is_set():
                        logger.info("Generation cancelled by user")
                        return ""

                    # Extract token from chat completion
                    delta = output.get('choices', [{}])[0].get('delta', {})
                    token = delta.get('content', '')

                    if token:
                        generated_text += token

                        # Call stream callback for UI updates
                        if stream_callback:
                            stream_callback(token)

                return generated_text

            except Exception as e:
                logger.error(f"LLM generation error: {e}")
                raise

    def generate_stream(self, prompt: str,
                       max_tokens: int = 512,
                       temperature: float = 0.3,
                       top_p: float = 0.9,
                       stop: Optional[list] = None,
                       cancel_event: Optional[threading.Event] = None) -> Generator[str, None, None]:
        """
        Generate text as a generator (yields tokens)

        Args:
            prompt: Input prompt (will be converted to chat format)
            max_tokens: Maximum tokens to generate
            temperature: Sampling temperature
            top_p: Nucleus sampling
            stop: Stop sequences
            cancel_event: Threading event to signal cancellation

        Yields:
            Individual tokens
        """
        if self.llm is None:
            raise RuntimeError("LLM not initialized. Call initialize() first.")

        with self._inference_lock:
            try:
                # Use chat completion for proper chat template
                messages = [
                    {"role": "system", "content": "You are a helpful AI assistant."},
                    {"role": "user", "content": prompt}
                ]

                for output in self.llm.create_chat_completion(
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    top_p=top_p,
                    stop=stop,
                    stream=True,
                    repeat_penalty=1.15
                ):
                    # Check cancel flag
                    if cancel_event and cancel_event.is_set():
                        logger.info("Generation cancelled by user")
                        break

                    # Extract token from chat completion
                    delta = output.get('choices', [{}])[0].get('delta', {})
                    token = delta.get('content', '')

                    if token:
                        yield token

            except Exception as e:
                logger.error(f"LLM generation error: {e}")
                raise

    def build_rag_prompt(self, question: str, context_chunks: list,
                        max_context_tokens: int = 1500) -> str:
        """
        Build RAG prompt with context from retrieved chunks

        Args:
            question: User question
            context_chunks: List of (chunk, score) tuples
            max_context_tokens: Maximum tokens for context (reserve space for question/answer)

        Returns:
            Formatted prompt
        """
        # Build context from chunks
        context_parts = []
        token_count = 0

        for chunk, score in context_chunks:
            # Approximate token count (1 token ≈ 4 chars)
            chunk_tokens = len(chunk.content) // 4

            if token_count + chunk_tokens > max_context_tokens:
                break

            # Format: [Document: filename, Page: N] Content
            source_info = f"[Document: {Path(chunk.content).name}"
            if chunk.page:
                source_info += f", Page: {chunk.page}"
            source_info += "]"

            context_parts.append(f"{source_info}\n{chunk.content}\n")
            token_count += chunk_tokens

        context = "\n".join(context_parts)

        # Build prompt
        prompt = f"""You are a helpful AI assistant. Answer the question based strictly on the provided context. If the context doesn't contain enough information, say "I don't have enough information to answer this question."

CONTEXT:
{context}

QUESTION: {question}

ANSWER:"""

        return prompt

    def is_initialized(self) -> bool:
        """Check if LLM is loaded"""
        return self.llm is not None

    def unload(self):
        """Unload model from memory (for resource cleanup)"""
        if self.llm is not None:
            logger.info("Unloading LLM model")
            del self.llm
            self.llm = None
