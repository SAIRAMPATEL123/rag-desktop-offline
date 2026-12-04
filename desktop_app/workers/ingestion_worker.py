"""
Ingestion Worker - Background document ingestion with progress updates
Thread-safe QRunnable with separate signal class
"""
from PyQt6.QtCore import QObject, QRunnable, pyqtSignal, pyqtSlot
from typing import Optional
from loguru import logger


class IngestionSignals(QObject):
    """
    Signals for ingestion worker (separate QObject for thread safety)
    """
    # Signal: (message, progress_0_to_1)
    progress = pyqtSignal(str, float)

    # Signal: (document_id, chunks_count)
    finished = pyqtSignal(int, int)

    # Signal: (error_message)
    error = pyqtSignal(str)


class IngestionWorker(QRunnable):
    """
    Background worker for document ingestion

    Usage:
        worker = IngestionWorker(rag_engine, file_path)
        worker.signals.progress.connect(on_progress)
        worker.signals.finished.connect(on_finished)
        worker.signals.error.connect(on_error)
        QThreadPool.globalInstance().start(worker)
    """

    def __init__(self, rag_engine, file_path: str):
        super().__init__()
        self.rag_engine = rag_engine
        self.file_path = file_path
        self.signals = IngestionSignals()

        # Enable auto-delete after run completes
        self.setAutoDelete(True)

    @pyqtSlot()
    def run(self):
        """
        Execute document ingestion in background thread
        """
        try:
            logger.info(f"Ingestion worker started: {self.file_path}")

            # Progress callback (called from RAG engine)
            def progress_callback(message: str, progress: float):
                self.signals.progress.emit(message, progress)

            # Ingest document
            doc_id, chunks_count = self.rag_engine.ingest_document(
                self.file_path,
                progress_callback=progress_callback
            )

            logger.info(f"Ingestion worker completed: {self.file_path} (doc_id={doc_id}, chunks={chunks_count})")

            # Emit success signal
            self.signals.finished.emit(doc_id, chunks_count)

        except Exception as e:
            logger.error(f"Ingestion worker failed: {self.file_path} - {e}")
            self.signals.error.emit(str(e))
