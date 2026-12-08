"""
Documents Manager Widget - Simplified document upload and management
Drag-and-drop with live progress and concurrent ingestion
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView,
    QFileDialog, QMessageBox, QLabel, QProgressBar
)
from PyQt6.QtCore import Qt, QThreadPool, pyqtSlot
from pathlib import Path
from loguru import logger

from desktop_app.workers.ingestion_worker import IngestionWorker


class DocumentsManager(QWidget):
    """
    Document management interface with drag-and-drop

    Features:
    - Drag-and-drop file upload
    - Multi-file upload with progress
    - Document list with delete
    - Concurrent background ingestion
    """

    def __init__(self, rag_engine):
        super().__init__()
        self.rag_engine = rag_engine
        self.active_workers = {}  # file_path -> worker

        # Enable drag-and-drop
        self.setAcceptDrops(True)

        self._setup_ui()
        self.refresh()

    def _setup_ui(self):
        """Setup UI components"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        # === Title and Buttons ===
        header_layout = QHBoxLayout()

        title = QLabel("<h1>Documents</h1>")
        title.setStyleSheet("color: #1F2937;")
        header_layout.addWidget(title)

        header_layout.addStretch()

        self.upload_btn = QPushButton("📁 Upload Documents")
        self.upload_btn.setMinimumHeight(35)
        self.upload_btn.setStyleSheet("""
            QPushButton {
                background-color: #4F46E5;
                color: white;
                font-weight: bold;
                border: none;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #4338CA;
            }
        """)
        self.upload_btn.clicked.connect(self._on_upload)
        header_layout.addWidget(self.upload_btn)

        self.refresh_btn = QPushButton("🔄 Refresh")
        self.refresh_btn.setMinimumHeight(35)
        self.refresh_btn.setStyleSheet("""
            QPushButton {
                background-color: #E5E7EB;
                color: #1F2937;
                border: none;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #D1D5DB;
            }
        """)
        self.refresh_btn.clicked.connect(self.refresh)
        header_layout.addWidget(self.refresh_btn)

        self.delete_btn = QPushButton("🗑️ Delete Selected")
        self.delete_btn.setMinimumHeight(35)
        self.delete_btn.setStyleSheet("""
            QPushButton {
                background-color: #EF4444;
                color: white;
                border: none;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #DC2626;
            }
            QPushButton:disabled {
                background-color: #D1D5DB;
                color: #9CA3AF;
            }
        """)
        self.delete_btn.clicked.connect(self._on_delete_selected)
        self.delete_btn.setEnabled(False)
        header_layout.addWidget(self.delete_btn)

        layout.addLayout(header_layout)

        # === Progress Bar (for uploads) ===
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(True)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        # === Status Label ===
        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet("color: #666; font-size: 12px;")
        layout.addWidget(self.status_label)

        # === Documents Table ===
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Name", "Type", "Size", "Status", "ID"])

        # Configure table
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        # Hide ID column
        self.table.setColumnHidden(4, True)

        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)

        layout.addWidget(self.table)

        # === Drag-and-Drop Hint ===
        hint_label = QLabel("💡 Tip: Drag and drop files here to upload")
        hint_label.setStyleSheet("color: #999; font-size: 11px; padding: 5px;")
        hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint_label)

    def refresh(self):
        """Refresh document list"""
        try:
            documents = self.rag_engine.db.get_all_documents()

            self.table.setRowCount(len(documents))

            for i, doc in enumerate(documents):
                # Name
                name_item = QTableWidgetItem(doc.filename)
                self.table.setItem(i, 0, name_item)

                # Type
                type_item = QTableWidgetItem(doc.file_type.upper())
                self.table.setItem(i, 1, type_item)

                # Size
                size_str = self._format_size(doc.file_size)
                size_item = QTableWidgetItem(size_str)
                self.table.setItem(i, 2, size_item)

                # Status
                status_icon = "✓" if doc.status == "indexed" else "⚠️"
                status_text = f"{status_icon} {doc.status.capitalize()}"
                status_item = QTableWidgetItem(status_text)
                self.table.setItem(i, 3, status_item)

                # Store document ID in hidden column
                id_item = QTableWidgetItem(str(doc.id))
                self.table.setItem(i, 4, id_item)

            self.status_label.setText(f"Total documents: {len(documents)}")
            logger.info(f"Loaded {len(documents)} documents")

        except Exception as e:
            logger.error(f"Error loading documents: {e}")
            QMessageBox.critical(self, "Error", f"Failed to load documents:\n{e}")

    def _format_size(self, size_bytes: int) -> str:
        """Format file size"""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.1f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.1f} TB"

    def _on_upload(self):
        """Handle upload button click"""
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Documents",
            "",
            "Documents (*.pdf *.docx *.txt *.md *.json *.html *.xlsx *.csv);;All Files (*.*)"
        )

        if file_paths:
            self._upload_files(file_paths)

    def _upload_files(self, file_paths: list):
        """Upload multiple files"""
        logger.info(f"Uploading {len(file_paths)} files")

        self.upload_btn.setEnabled(False)
        self.progress_bar.show()
        self.progress_bar.setMaximum(len(file_paths))
        self.progress_bar.setValue(0)

        for idx, file_path in enumerate(file_paths, 1):
            self._ingest_file(file_path, idx, len(file_paths))

    def _ingest_file(self, file_path: str, current: int, total: int):
        """Ingest a single file in background"""
        filename = Path(file_path).name
        self.status_label.setText(f"Ingesting {current}/{total}: {filename}")

        # Create worker
        worker = IngestionWorker(self.rag_engine, file_path)

        # Store worker
        self.active_workers[file_path] = worker

        # Connect signals
        worker.signals.progress.connect(lambda msg, prog: self._on_ingestion_progress(file_path, msg, prog))
        worker.signals.finished.connect(lambda doc_id, chunks: self._on_ingestion_finished(file_path, doc_id, chunks, current, total))
        worker.signals.error.connect(lambda err: self._on_ingestion_error(file_path, err, current, total))

        # Start worker
        QThreadPool.globalInstance().start(worker)

        logger.info(f"Ingestion worker started: {filename}")

    @pyqtSlot(str, str, float)
    def _on_ingestion_progress(self, file_path: str, message: str, progress: float):
        """Handle ingestion progress"""
        filename = Path(file_path).name
        self.status_label.setText(f"{message} ({int(progress * 100)}%)")

    @pyqtSlot(str, int, int, int, int)
    def _on_ingestion_finished(self, file_path: str, doc_id: int, chunks_count: int, current: int, total: int):
        """Handle ingestion completion"""
        filename = Path(file_path).name

        # Remove worker
        self.active_workers.pop(file_path, None)

        # Update progress bar
        self.progress_bar.setValue(current)

        logger.info(f"Ingestion completed: {filename} (doc_id={doc_id}, chunks={chunks_count})")

        # Check if all done
        if current >= total:
            self._all_ingestions_complete(total)

    @pyqtSlot(str, str, int, int)
    def _on_ingestion_error(self, file_path: str, error_message: str, current: int, total: int):
        """Handle ingestion error"""
        filename = Path(file_path).name

        # Remove worker
        self.active_workers.pop(file_path, None)

        # Update progress bar
        self.progress_bar.setValue(current)

        logger.error(f"Ingestion failed: {filename} - {error_message}")

        QMessageBox.warning(
            self,
            "Ingestion Error",
            f"Failed to ingest {filename}:\n{error_message}"
        )

        # Check if all done
        if current >= total:
            self._all_ingestions_complete(total)

    def _all_ingestions_complete(self, total: int):
        """All ingestions complete"""
        self.upload_btn.setEnabled(True)
        self.progress_bar.hide()
        self.status_label.setText(f"Ingested {total} documents successfully")

        # Refresh document list
        self.refresh()

        QMessageBox.information(
            self,
            "Upload Complete",
            f"Successfully ingested {total} documents!"
        )

    def _on_selection_changed(self):
        """Handle table selection change"""
        has_selection = len(self.table.selectedItems()) > 0
        self.delete_btn.setEnabled(has_selection)

    def _on_delete_selected(self):
        """Delete selected document"""
        selected_rows = self.table.selectedIndexes()
        if not selected_rows:
            return

        row = selected_rows[0].row()
        doc_name = self.table.item(row, 0).text()
        doc_id = int(self.table.item(row, 4).text())

        reply = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Are you sure you want to delete '{doc_name}'?\n\n"
            "This will remove the document and all its chunks from the database.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            try:
                # Delete document
                chunks_deleted = self.rag_engine.db.delete_document(doc_id)

                # Refresh list
                self.refresh()

                QMessageBox.information(
                    self,
                    "Deleted",
                    f"Document '{doc_name}' deleted successfully!\n"
                    f"Removed {chunks_deleted} chunks from database."
                )
                logger.info(f"Deleted document: {doc_name} ({chunks_deleted} chunks)")

            except Exception as e:
                logger.error(f"Failed to delete document: {e}")
                QMessageBox.critical(self, "Delete Error", f"Failed to delete document:\n{e}")

    # === Drag-and-Drop Support ===

    def dragEnterEvent(self, event):
        """Handle drag enter event"""
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        """Handle drag move event"""
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        """Handle drop event - upload dropped files"""
        if event.mimeData().hasUrls():
            files = [url.toLocalFile() for url in event.mimeData().urls()]

            # Filter for supported files
            supported_exts = ['.pdf', '.docx', '.txt', '.md', '.json', '.html', '.xlsx', '.csv']
            valid_files = []
            unsupported_files = []

            for f in files:
                ext = Path(f).suffix.lower()
                if ext in supported_exts:
                    valid_files.append(f)
                else:
                    unsupported_files.append(Path(f).name)

            # Show warning if there are unsupported files
            if unsupported_files and not valid_files:
                QMessageBox.warning(
                    self,
                    "Unsupported Files",
                    f"No supported files found.\n\n"
                    f"Unsupported: {', '.join(unsupported_files)}\n\n"
                    f"Supported formats: PDF, DOCX, TXT, MD, JSON, HTML"
                )
                event.accept()
                return

            if unsupported_files and valid_files:
                QMessageBox.information(
                    self,
                    "Partial Upload",
                    f"Uploading {len(valid_files)} supported file(s).\n\n"
                    f"Skipped {len(unsupported_files)} unsupported file(s): {', '.join(unsupported_files)}"
                )

            logger.info(f"Drag-drop upload: {len(valid_files)} files")
            self._upload_files(valid_files)

            event.accept()
