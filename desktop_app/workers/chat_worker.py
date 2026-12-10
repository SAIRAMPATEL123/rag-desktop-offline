"""
Chat Worker - Background chat generation with token streaming and cancel support
Thread-safe QRunnable with separate signal class
"""
from PyQt6.QtCore import QObject, QRunnable, pyqtSignal, pyqtSlot
import threading
from typing import Optional
from loguru import logger


class ChatSignals(QObject):
    """
    Signals for chat worker (separate QObject for thread safety)
    """
    # Signal: (token) - emitted for each generated token
    token_received = pyqtSignal(str)

    # Signal: (RAGResponse) - emitted when generation completes
    finished = pyqtSignal(object)

    # Signal: (error_message)
    error = pyqtSignal(str)


class ChatWorker(QRunnable):
    """
    Background worker for chat generation with streaming

    Features:
    - Token-by-token streaming
    - Cancel support via threading.Event
    - Thread-safe signal emission

    Usage:
        cancel_event = threading.Event()
        worker = ChatWorker(rag_engine, question, session_id, cancel_event)
        worker.signals.token_received.connect(on_token)
        worker.signals.finished.connect(on_finished)
        worker.signals.error.connect(on_error)
        QThreadPool.globalInstance().start(worker)

        # To cancel:
        cancel_event.set()
    """

    def __init__(self,
                 rag_engine,
                 question: str,
                 session_id: Optional[int] = None,
                 cancel_event: Optional[threading.Event] = None,
                 top_k: Optional[int] = None,
                 temperature: Optional[float] = None,
                 max_tokens: Optional[int] = None,
                 document_ids: Optional[list] = None):
        super().__init__()
        self.rag_engine = rag_engine
        self.question = question
        self.session_id = session_id
        self.cancel_event = cancel_event or threading.Event()
        self.top_k = top_k
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.document_ids = document_ids
        self.signals = ChatSignals()

        # Enable auto-delete after run completes
        self.setAutoDelete(True)

    @pyqtSlot()
    def run(self):
        """
        Execute chat query in background thread
        """
        try:
            logger.info(f"Chat worker started: {self.question[:100]}...")

            # Stream callback (called for each token)
            def stream_callback(token: str):
                # Check cancel flag before emitting
                if not self.cancel_event.is_set():
                    self.signals.token_received.emit(token)

            # Query RAG engine with streaming
            response = self.rag_engine.query(
                question=self.question,
                session_id=self.session_id,
                top_k=self.top_k,
                temperature=self.temperature,
                max_tokens=self.max_tokens,
                cancel_event=self.cancel_event,
                stream_callback=stream_callback,
                document_ids=self.document_ids
            )

            if response.cancelled:
                logger.info("Chat worker cancelled by user")
            else:
                logger.info(f"Chat worker completed: {len(response.sources)} sources")

            # Emit finished signal with response
            self.signals.finished.emit(response)

        except Exception as e:
            logger.error(f"Chat worker failed: {e}")
            self.signals.error.emit(str(e))
