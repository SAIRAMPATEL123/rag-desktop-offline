"""
Settings Widget - Configuration panel for RAG parameters
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QSlider, QSpinBox, QDoubleSpinBox, QGroupBox,
    QPushButton, QMessageBox
)
from PyQt6.QtCore import Qt
from loguru import logger


class SettingsWidget(QWidget):
    """
    Settings configuration panel

    Features:
    - LLM parameters (temperature, max_tokens)
    - Retrieval parameters (top_k, similarity_threshold)
    - Chunking parameters (chunk_size, chunk_overlap)
    - BM25 weight for hybrid search
    """

    def __init__(self, rag_engine):
        super().__init__()
        self.rag_engine = rag_engine

        self._setup_ui()
        self._load_config()

    def _setup_ui(self):
        """Setup UI components"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(20)

        # Title
        title = QLabel("<h1>Settings</h1>")
        layout.addWidget(title)

        # === LLM Settings ===
        llm_group = QGroupBox("LLM Generation")
        llm_layout = QVBoxLayout()

        # Temperature
        temp_layout = QHBoxLayout()
        temp_layout.addWidget(QLabel("Temperature:"))
        self.temp_spin = QDoubleSpinBox()
        self.temp_spin.setRange(0.0, 2.0)
        self.temp_spin.setSingleStep(0.1)
        self.temp_spin.setDecimals(1)
        temp_layout.addWidget(self.temp_spin)
        temp_layout.addStretch()
        llm_layout.addLayout(temp_layout)

        # Max Tokens
        tokens_layout = QHBoxLayout()
        tokens_layout.addWidget(QLabel("Max Tokens:"))
        self.max_tokens_spin = QSpinBox()
        self.max_tokens_spin.setRange(128, 2048)
        self.max_tokens_spin.setSingleStep(128)
        tokens_layout.addWidget(self.max_tokens_spin)
        tokens_layout.addStretch()
        llm_layout.addLayout(tokens_layout)

        llm_group.setLayout(llm_layout)
        layout.addWidget(llm_group)

        # === Retrieval Settings ===
        retrieval_group = QGroupBox("Retrieval")
        retrieval_layout = QVBoxLayout()

        # Top-K
        topk_layout = QHBoxLayout()
        topk_layout.addWidget(QLabel("Top-K Results:"))
        self.topk_spin = QSpinBox()
        self.topk_spin.setRange(1, 100)
        self.topk_spin.setSingleStep(1)
        topk_layout.addWidget(self.topk_spin)
        topk_layout.addStretch()
        retrieval_layout.addLayout(topk_layout)

        # Similarity Threshold
        threshold_layout = QHBoxLayout()
        threshold_layout.addWidget(QLabel("Similarity Threshold:"))
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(0.0, 1.0)
        self.threshold_spin.setSingleStep(0.05)
        self.threshold_spin.setDecimals(2)
        threshold_layout.addWidget(self.threshold_spin)
        threshold_layout.addStretch()
        retrieval_layout.addLayout(threshold_layout)

        # BM25 Weight (for hybrid search)
        bm25_layout = QHBoxLayout()
        bm25_layout.addWidget(QLabel("BM25 Weight (0=cosine only, 1=BM25 only):"))
        self.bm25_spin = QDoubleSpinBox()
        self.bm25_spin.setRange(0.0, 1.0)
        self.bm25_spin.setSingleStep(0.1)
        self.bm25_spin.setDecimals(1)
        self.bm25_spin.setValue(0.5)  # Default: equal weighting
        bm25_layout.addWidget(self.bm25_spin)
        bm25_layout.addStretch()
        retrieval_layout.addLayout(bm25_layout)

        retrieval_group.setLayout(retrieval_layout)
        layout.addWidget(retrieval_group)

        # === Chunking Settings ===
        chunking_group = QGroupBox("Document Chunking")
        chunking_layout = QVBoxLayout()

        # Chunk Size
        chunk_size_layout = QHBoxLayout()
        chunk_size_layout.addWidget(QLabel("Chunk Size (tokens):"))
        self.chunk_size_spin = QSpinBox()
        self.chunk_size_spin.setRange(100, 2048)
        self.chunk_size_spin.setSingleStep(64)
        chunk_size_layout.addWidget(self.chunk_size_spin)
        chunk_size_layout.addStretch()
        chunking_layout.addLayout(chunk_size_layout)

        # Chunk Overlap
        overlap_layout = QHBoxLayout()
        overlap_layout.addWidget(QLabel("Chunk Overlap (tokens):"))
        self.chunk_overlap_spin = QSpinBox()
        self.chunk_overlap_spin.setRange(0, 512)
        self.chunk_overlap_spin.setSingleStep(10)
        overlap_layout.addWidget(self.chunk_overlap_spin)
        overlap_layout.addStretch()
        chunking_layout.addLayout(overlap_layout)

        chunking_group.setLayout(chunking_layout)
        layout.addWidget(chunking_group)

        # === System Info ===
        info_group = QGroupBox("System Information")
        info_layout = QVBoxLayout()

        self.info_label = QLabel("Loading...")
        self.info_label.setWordWrap(True)
        info_layout.addWidget(self.info_label)

        info_group.setLayout(info_layout)
        layout.addWidget(info_group)

        # === Buttons ===
        buttons_layout = QHBoxLayout()
        buttons_layout.addStretch()

        self.reset_btn = QPushButton("Reset to Defaults")
        self.reset_btn.clicked.connect(self._on_reset)
        buttons_layout.addWidget(self.reset_btn)

        self.save_btn = QPushButton("Save Changes")
        self.save_btn.setStyleSheet("""
            QPushButton {
                background-color: #0084ff;
                color: white;
                font-weight: bold;
                padding: 8px 20px;
                border: none;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #006dd1;
            }
        """)
        self.save_btn.clicked.connect(self._on_save)
        buttons_layout.addWidget(self.save_btn)

        layout.addLayout(buttons_layout)

        layout.addStretch()

        # Update system info
        self._update_system_info()

    def _load_config(self):
        """Load current configuration"""
        config = self.rag_engine.get_config()

        self.temp_spin.setValue(config['temperature'])
        self.max_tokens_spin.setValue(config['max_tokens'])
        self.topk_spin.setValue(config['top_k'])
        self.threshold_spin.setValue(config['similarity_threshold'])
        self.chunk_size_spin.setValue(config['chunk_size'])
        self.chunk_overlap_spin.setValue(config['chunk_overlap'])

        logger.debug("Configuration loaded")

    def _update_system_info(self):
        """Update system information display"""
        try:
            stats = self.rag_engine.get_stats()
            config = self.rag_engine.get_config()

            info_lines = [
                f"<b>Database:</b> {stats.get('db_path', 'N/A')}",
                f"<b>Documents:</b> {stats.get('documents', 0)}",
                f"<b>Chunks:</b> {stats.get('chunks', 0)}",
                f"<b>Chat Sessions:</b> {stats.get('chat_sessions', 0)}",
                f"<b>Embedding Dimension:</b> {config.get('embedding_dim', 'N/A')}",
            ]

            self.info_label.setText("<br>".join(info_lines))

        except Exception as e:
            logger.error(f"Failed to load system info: {e}")
            self.info_label.setText(f"Error loading system info: {e}")

    def _on_save(self):
        """Save configuration"""
        try:
            # Validate chunk overlap < chunk size
            if self.chunk_overlap_spin.value() >= self.chunk_size_spin.value():
                QMessageBox.warning(
                    self,
                    "Invalid Configuration",
                    "Chunk overlap must be less than chunk size."
                )
                return

            # Update RAG engine configuration
            self.rag_engine.update_config(
                temperature=self.temp_spin.value(),
                max_tokens=self.max_tokens_spin.value(),
                top_k=self.topk_spin.value(),
                similarity_threshold=self.threshold_spin.value(),
                chunk_size=self.chunk_size_spin.value(),
                chunk_overlap=self.chunk_overlap_spin.value()
            )

            logger.info("Configuration saved")

            QMessageBox.information(
                self,
                "Settings Saved",
                "Configuration updated successfully!"
            )

            # Refresh system info
            self._update_system_info()

        except Exception as e:
            logger.error(f"Failed to save configuration: {e}")
            QMessageBox.critical(
                self,
                "Save Error",
                f"Failed to save configuration:\n{e}"
            )

    def _on_reset(self):
        """Reset to default values"""
        reply = QMessageBox.question(
            self,
            "Reset Settings",
            "Reset all settings to default values?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            # Default values
            self.temp_spin.setValue(0.3)
            self.max_tokens_spin.setValue(512)
            self.topk_spin.setValue(20)
            self.threshold_spin.setValue(0.3)
            self.chunk_size_spin.setValue(512)
            self.chunk_overlap_spin.setValue(50)
            self.bm25_spin.setValue(0.5)

            logger.info("Settings reset to defaults")
