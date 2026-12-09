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
                        n_ctx: int = 2048,
                        max_tokens: int = 512,
                        buffer_tokens: int = 128,
                        doc_names: dict = None) -> str:
        """
        Build RAG prompt with strict token budget enforcement

        Args:
            question: User question
            context_chunks: List of (chunk, score) tuples
            n_ctx: Context window size
            max_tokens: Max tokens for generation
            buffer_tokens: Safety buffer for prompt formatting
            doc_names: Optional dict of {document_id: filename} for resolving doc names

        Returns:
            Formatted prompt (guaranteed to fit in context window)
        """
        if self.llm is None:
            raise RuntimeError("LLM not initialized")

        # Handle simple greetings without loading chunks
        simple_greetings = {'hi', 'hello', 'hey', 'good morning', 'good evening', 'thanks', 'thank you', 'bye'}
        normalized = question.lower().strip().rstrip('.,!?;:')
        if normalized in simple_greetings:
            return f"""You are a helpful AI assistant. Keep your response brief and friendly.

QUESTION: {question}

ANSWER:"""

        # Hard budget: prompt_tokens <= (n_ctx - max_tokens - buffer)
        max_prompt_tokens = n_ctx - max_tokens - buffer_tokens  # ~1400 for 2048 ctx

        # Build context from chunks, respecting token budget
        context_parts = []
        used_tokens = 0

        # Count tokens in fixed parts
        preamble = """Answer strictly from the provided context. IMPORTANT: Never answer with just a section title or heading—always include the specific requirements, numbers, and rules from the paragraphs below it. When answering questions about multiple items, limits, or rules: list each item and its exact value separately. Never merge different values or omit stated numbers. Pay close attention to exclusions, 'not eligible' rules, and conditions. If an item is excluded or not eligible, state clearly. When answering about a ticket, record, or item from the context, always include its exact identifier/key (e.g., Issue key, ticket ID like EI-3648, AI-11773) if present in the context. If context doesn't contain the answer, say "I don't have enough information to answer this question."

CONTEXT:
"""
        question_part = f"\n\nQUESTION: {question}\n\nANSWER:"

        fixed_tokens = len(self.llm.tokenize(preamble.encode())) + len(self.llm.tokenize(question_part.encode()))
        budget_for_context = max_prompt_tokens - fixed_tokens - 50  # 50 token safety margin

        if budget_for_context < 100:
            # Not enough budget even with no chunks
            return f"""You are a helpful AI assistant. Answer this question: {question}

ANSWER:"""

        for chunk, score in context_chunks:
            # Safely resolve document name
            if doc_names and chunk.document_id in doc_names:
                doc_name = doc_names[chunk.document_id]
            else:
                doc_name = f"Document #{chunk.document_id}"

            # Use actual tokenizer from llama-cpp-python
            chunk_text = f"[Document: {doc_name}, Page: {chunk.page}]\n{chunk.content}\n\n"
            chunk_tokens = len(self.llm.tokenize(chunk_text.encode()))

            if used_tokens + chunk_tokens > budget_for_context:
                break

            context_parts.append(chunk_text)
            used_tokens += chunk_tokens

        context = "".join(context_parts)

        # Build final prompt with stricter instructions
        prompt = f"""Answer strictly from the provided context. IMPORTANT: Never answer with just a section title or heading—always include the specific requirements, numbers, and rules from the paragraphs below it. When answering questions about multiple items, limits, or rules: list each item and its exact value separately. Never merge different values or omit stated numbers. Pay close attention to exclusions, 'not eligible' rules, and conditions. If an item is excluded or not eligible, state clearly. When answering about a ticket, record, or item from the context, always include its exact identifier/key (e.g., Issue key, ticket ID like EI-3648, AI-11773) if present in the context. If context doesn't contain the answer, say "I don't have enough information to answer this question."

CONTEXT:
{context}

QUESTION: {question}

ANSWER:"""

        return prompt

    def build_rag_prompt_with_tracking(self, question: str, context_chunks: list,
                        n_ctx: int = 2048,
                        max_tokens: int = 512,
                        buffer_tokens: int = 128,
                        doc_names: dict = None):
        """
        Build RAG prompt and track which chunks were actually used

        Args:
            question: User question
            context_chunks: List of (chunk, score) tuples
            n_ctx: Context window size
            max_tokens: Max tokens for generation
            buffer_tokens: Safety buffer for prompt formatting
            doc_names: Optional dict of {document_id: filename} for resolving doc names

        Returns:
            Tuple of (prompt, used_chunks) where used_chunks is list of actually-used (chunk, score) tuples
        """
        if self.llm is None:
            raise RuntimeError("LLM not initialized")

        # Handle simple greetings without loading chunks
        simple_greetings = {'hi', 'hello', 'hey', 'good morning', 'good evening', 'thanks', 'thank you', 'bye'}
        normalized = question.lower().strip().rstrip('.,!?;:')
        if normalized in simple_greetings:
            prompt = f"""You are a helpful AI assistant. Keep your response brief and friendly.

QUESTION: {question}

ANSWER:"""
            return prompt, []

        # Hard budget: prompt_tokens <= (n_ctx - max_tokens - buffer)
        max_prompt_tokens = n_ctx - max_tokens - buffer_tokens  # ~1400 for 2048 ctx

        # Build context from chunks, respecting token budget
        context_parts = []
        used_chunks = []
        used_tokens = 0

        # Count tokens in fixed parts
        preamble = """Answer strictly from the provided context. IMPORTANT: Never answer with just a section title or heading—always include the specific requirements, numbers, and rules from the paragraphs below it. When answering questions about multiple items, limits, or rules: list each item and its exact value separately. Never merge different values or omit stated numbers. Pay close attention to exclusions, 'not eligible' rules, and conditions. If an item is excluded or not eligible, state clearly. If context doesn't contain the answer, say "I don't have enough information to answer this question."

CONTEXT:
"""
        question_part = f"\n\nQUESTION: {question}\n\nANSWER:"

        fixed_tokens = len(self.llm.tokenize(preamble.encode())) + len(self.llm.tokenize(question_part.encode()))
        budget_for_context = max_prompt_tokens - fixed_tokens - 50  # 50 token safety margin

        if budget_for_context < 100:
            # Not enough budget even with no chunks
            prompt = f"""You are a helpful AI assistant. Answer this question: {question}

ANSWER:"""
            return prompt, []

        for chunk, score in context_chunks:
            # Safely resolve document name
            if doc_names and chunk.document_id in doc_names:
                doc_name = doc_names[chunk.document_id]
            else:
                doc_name = f"Document #{chunk.document_id}"

            # Use actual tokenizer from llama-cpp-python
            chunk_text = f"[Document: {doc_name}, Page: {chunk.page}]\n{chunk.content}\n\n"
            chunk_tokens = len(self.llm.tokenize(chunk_text.encode()))

            if used_tokens + chunk_tokens > budget_for_context:
                break

            context_parts.append(chunk_text)
            used_chunks.append((chunk, score))
            used_tokens += chunk_tokens

        context = "".join(context_parts)

        # Build final prompt with stricter instructions
        prompt = f"""Answer strictly from the provided context. IMPORTANT: Never answer with just a section title or heading—always include the specific requirements, numbers, and rules from the paragraphs below it. When answering questions about multiple items, limits, or rules: list each item and its exact value separately. Never merge different values or omit stated numbers. Pay close attention to exclusions, 'not eligible' rules, and conditions. If an item is excluded or not eligible, state clearly. When answering about a ticket, record, or item from the context, always include its exact identifier/key (e.g., Issue key, ticket ID like EI-3648, AI-11773) if present in the context. If context doesn't contain the answer, say "I don't have enough information to answer this question."

CONTEXT:
{context}

QUESTION: {question}

ANSWER:"""

        return prompt, used_chunks

    def is_initialized(self) -> bool:
        """Check if LLM is loaded"""
        return self.llm is not None

    def unload(self):
        """Unload model from memory (for resource cleanup)"""
        if self.llm is not None:
            logger.info("Unloading LLM model")
            del self.llm
            self.llm = None
