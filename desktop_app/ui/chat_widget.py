"""
Chat Widget - WhatsApp/Slack-style chat interface
Token-by-token streaming with cancel support and source citations
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTextEdit,
    QPushButton, QScrollArea, QLabel, QFrame, QTextBrowser
)
from PyQt6.QtCore import Qt, QThreadPool, pyqtSlot, pyqtSignal
from PyQt6.QtGui import QTextCursor
import threading
from pathlib import Path
from loguru import logger

from desktop_app.workers.chat_worker import ChatWorker


class MessageBubble(QFrame):
    """
    Single message bubble (user or assistant)
    """

    def __init__(self, role: str, content: str, sources: list = None):
        super().__init__()
        self.role = role  # 'user' or 'assistant'
        self.content = content
        self.sources = sources or []

        self._setup_ui()

    def _setup_ui(self):
        """Setup bubble UI"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)

        # Message content
        self.content_label = QTextBrowser()
        self.content_label.setPlainText(self.content)
        self.content_label.setReadOnly(True)
        self.content_label.setMaximumHeight(300)
        self.content_label.setOpenExternalLinks(False)
        self.content_label.setStyleSheet("""
            QTextBrowser {
                border: none;
                background-color: transparent;
                font-size: 13px;
            }
        """)

        layout.addWidget(self.content_label)

        # Sources (collapsible)
        if self.sources:
            self.sources_btn = QPushButton(f"▼ Show {len(self.sources)} sources")
            self.sources_btn.setFlat(True)
            self.sources_btn.setStyleSheet("""
                QPushButton {
                    text-align: left;
                    font-size: 11px;
                    color: #0084ff;
                    padding: 5px;
                }
                QPushButton:hover {
                    text-decoration: underline;
                }
            """)
            self.sources_btn.clicked.connect(self._toggle_sources)
            layout.addWidget(self.sources_btn)

            # Sources container (initially hidden)
            self.sources_widget = QTextBrowser()
            self.sources_widget.setReadOnly(True)
            self.sources_widget.setMaximumHeight(150)
            self.sources_widget.setStyleSheet("""
                QTextBrowser {
                    background-color: #f8f8f8;
                    border: 1px solid #e0e0e0;
                    border-radius: 3px;
                    padding: 5px;
                    font-size: 11px;
                }
            """)

            sources_html = "<b>Sources:</b><br>"
            for idx, source in enumerate(self.sources, 1):
                doc_name = source.document
                page = source.page if source.page else "?"
                score = source.score
                sources_html += f"{idx}. <b>{doc_name}</b> (Page {page}, Score: {score:.2f})<br>"

            self.sources_widget.setHtml(sources_html)
            self.sources_widget.hide()
            layout.addWidget(self.sources_widget)

        # Style bubble based on role
        if self.role == 'user':
            self.setStyleSheet("""
                QFrame {
                    background-color: #0084ff;
                    color: white;
                    border-radius: 10px;
                    margin-left: 100px;
                }
            """)
            self.content_label.setStyleSheet("""
                QTextBrowser {
                    border: none;
                    background-color: transparent;
                    color: white;
                    font-size: 13px;
                }
            """)
        else:  # assistant
            self.setStyleSheet("""
                QFrame {
                    background-color: #f0f0f0;
                    color: black;
                    border-radius: 10px;
                    margin-right: 100px;
                }
            """)

    def _toggle_sources(self):
        """Toggle sources visibility"""
        if self.sources_widget.isVisible():
            self.sources_widget.hide()
            self.sources_btn.setText(f"▼ Show {len(self.sources)} sources")
        else:
            self.sources_widget.show()
            self.sources_btn.setText(f"▲ Hide {len(self.sources)} sources")

    def append_text(self, text: str):
        """Append text to message (for streaming)"""
        self.content += text
        self.content_label.setPlainText(self.content)


class ChatWidget(QWidget):
    """
    Main chat interface with streaming and cancel support
    """

    # Signal emitted when session title is updated
    session_title_updated = pyqtSignal()

    def __init__(self, rag_engine):
        super().__init__()
        self.rag_engine = rag_engine
        self.current_session_id = None
        self.current_session_title = None
        self.cancel_event = None
        self.current_worker = None
        self.current_bubble = None  # For streaming

        self._setup_ui()

    def _setup_ui(self):
        """Setup UI components"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # === Chat Title Bar ===
        title_bar = QFrame()
        title_bar.setStyleSheet("""
            QFrame {
                background-color: #f8f8f8;
                border-bottom: 1px solid #d0d0d0;
            }
        """)
        title_layout = QHBoxLayout(title_bar)
        self.title_label = QLabel("New Chat")
        self.title_label.setStyleSheet("font-size: 16px; font-weight: bold; padding: 10px;")
        title_layout.addWidget(self.title_label)
        layout.addWidget(title_bar)

        # === Messages Area (Scrollable) ===
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setStyleSheet("QScrollArea { border: none; }")

        self.messages_widget = QWidget()
        self.messages_layout = QVBoxLayout(self.messages_widget)
        self.messages_layout.setSpacing(10)
        self.messages_layout.setContentsMargins(10, 10, 10, 10)
        self.messages_layout.addStretch()

        scroll_area.setWidget(self.messages_widget)
        layout.addWidget(scroll_area)

        # Store scroll area for auto-scroll
        self.scroll_area = scroll_area

        # === Input Area ===
        input_frame = QFrame()
        input_frame.setStyleSheet("""
            QFrame {
                background-color: #ffffff;
                border-top: 1px solid #d0d0d0;
            }
        """)
        input_layout = QHBoxLayout(input_frame)
        input_layout.setContentsMargins(10, 10, 10, 10)

        # Input text box
        self.input_box = QTextEdit()
        self.input_box.setPlaceholderText("Type your question...")
        self.input_box.setMaximumHeight(80)
        self.input_box.setStyleSheet("""
            QTextEdit {
                border: 1px solid #d0d0d0;
                border-radius: 5px;
                padding: 8px;
                font-size: 13px;
            }
        """)
        input_layout.addWidget(self.input_box)

        # Buttons
        buttons_layout = QVBoxLayout()

        self.send_btn = QPushButton("Send")
        self.send_btn.setMinimumHeight(35)
        self.send_btn.setStyleSheet("""
            QPushButton {
                background-color: #0084ff;
                color: white;
                font-weight: bold;
                border: none;
                border-radius: 5px;
                padding: 5px 15px;
            }
            QPushButton:hover {
                background-color: #006dd1;
            }
            QPushButton:pressed {
                background-color: #0056a3;
            }
            QPushButton:disabled {
                background-color: #cccccc;
            }
        """)
        self.send_btn.clicked.connect(self._on_send)
        buttons_layout.addWidget(self.send_btn)

        self.stop_btn = QPushButton("🛑 Stop")
        self.stop_btn.setMinimumHeight(35)
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #ff4444;
                color: white;
                font-weight: bold;
                border: none;
                border-radius: 5px;
                padding: 5px 15px;
            }
            QPushButton:hover {
                background-color: #cc0000;
            }
            QPushButton:pressed {
                background-color: #990000;
            }
        """)
        self.stop_btn.clicked.connect(self._on_stop)
        self.stop_btn.hide()  # Hidden by default
        buttons_layout.addWidget(self.stop_btn)

        input_layout.addLayout(buttons_layout)

        layout.addWidget(input_frame)

    def set_session(self, session_id: int, title: str):
        """Set current chat session"""
        self.current_session_id = session_id
        self.current_session_title = title
        self.title_label.setText(title)

        # Clear messages
        self._clear_messages()

        # Load messages
        self._load_messages()

        logger.info(f"Chat session set: {session_id} - {title}")

    def _clear_messages(self):
        """Clear all message bubbles"""
        # Remove all widgets except the stretch
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _load_messages(self):
        """Load messages for current session"""
        if not self.current_session_id:
            return

        try:
            messages = self.rag_engine.db.get_chat_messages(self.current_session_id)

            for msg in messages:
                # Parse sources from JSON
                sources = []
                if msg.sources_json:
                    import json
                    sources_data = json.loads(msg.sources_json)
                    # Convert to Source dataclass
                    from src.core.rag_engine import Source
                    sources = [
                        Source(
                            document=s['document'],
                            page=s.get('page'),
                            content="",  # Not stored in DB
                            score=s.get('score', 0.0)
                        )
                        for s in sources_data
                    ]

                self._add_message_bubble(msg.role, msg.content, sources)

            logger.debug(f"Loaded {len(messages)} messages")

        except Exception as e:
            logger.error(f"Failed to load messages: {e}")

    def _add_message_bubble(self, role: str, content: str, sources: list = None):
        """Add a message bubble to the chat"""
        bubble = MessageBubble(role, content, sources)

        # Insert before the stretch
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, bubble)

        # Auto-scroll to bottom
        self.scroll_area.verticalScrollBar().setValue(
            self.scroll_area.verticalScrollBar().maximum()
        )

        return bubble

    def _on_send(self):
        """Handle send button click"""
        question = self.input_box.toPlainText().strip()

        if not question:
            return

        if not self.rag_engine.is_ready():
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self,
                "Models Not Ready",
                "LLM or embedding models are not initialized.\n\nPlease check the setup."
            )
            return

        # Auto-title new chats with first message
        if self.current_session_title == "New Chat":
            # Use first ~40 chars of question as title
            new_title = question[:40]
            if len(question) > 40:
                new_title += "..."

            # Update in database
            try:
                self.rag_engine.db.update_chat_session_title(self.current_session_id, new_title)
                self.current_session_title = new_title
                self.title_label.setText(new_title)

                # Emit signal to refresh sidebar
                self.session_title_updated.emit()

                logger.info(f"Auto-titled session {self.current_session_id}: {new_title}")
            except Exception as e:
                logger.error(f"Failed to auto-title session: {e}")

        # Disable input
        self.input_box.setEnabled(False)
        self.send_btn.hide()
        self.stop_btn.show()

        # Clear input
        self.input_box.clear()

        # Add user message bubble
        self._add_message_bubble('user', question)

        # Create assistant bubble (initially empty, for streaming)
        self.current_bubble = self._add_message_bubble('assistant', "")

        # Create cancel event
        self.cancel_event = threading.Event()

        # Create worker
        self.current_worker = ChatWorker(
            self.rag_engine,
            question,
            self.current_session_id,
            self.cancel_event
        )

        # Connect signals
        self.current_worker.signals.token_received.connect(self._on_token_received)
        self.current_worker.signals.finished.connect(self._on_chat_finished)
        self.current_worker.signals.error.connect(self._on_chat_error)

        # Start worker
        QThreadPool.globalInstance().start(self.current_worker)

        logger.info("Chat worker started")

    @pyqtSlot(str)
    def _on_token_received(self, token: str):
        """Handle token received from worker"""
        if self.current_bubble:
            self.current_bubble.append_text(token)

            # Auto-scroll to bottom
            self.scroll_area.verticalScrollBar().setValue(
                self.scroll_area.verticalScrollBar().maximum()
            )

    @pyqtSlot(object)
    def _on_chat_finished(self, response):
        """Handle chat completion"""
        # Re-enable input
        self.input_box.setEnabled(True)
        self.send_btn.show()
        self.stop_btn.hide()

        # Update bubble with sources (if not cancelled)
        if not response.cancelled and self.current_bubble:
            # Remove current bubble and add new one with sources
            self.current_bubble.deleteLater()
            self._add_message_bubble('assistant', response.answer, response.sources)

        self.current_bubble = None
        self.current_worker = None
        self.cancel_event = None

        logger.info("Chat completed")

    @pyqtSlot(str)
    def _on_chat_error(self, error_message: str):
        """Handle chat error"""
        from PyQt6.QtWidgets import QMessageBox

        # Re-enable input
        self.input_box.setEnabled(True)
        self.send_btn.show()
        self.stop_btn.hide()

        # Show error
        QMessageBox.critical(self, "Chat Error", f"Failed to generate response:\n{error_message}")

        # Remove empty assistant bubble
        if self.current_bubble:
            self.current_bubble.deleteLater()

        self.current_bubble = None
        self.current_worker = None
        self.cancel_event = None

        logger.error(f"Chat error: {error_message}")

    def _on_stop(self):
        """Handle stop button click"""
        if self.cancel_event:
            logger.info("Cancelling chat generation")
            self.cancel_event.set()

    def new_chat(self):
        """Start a new chat"""
        # Create new session
        try:
            session_id = self.rag_engine.db.create_chat_session("New Chat")
            self.current_session_id = session_id
            self.current_session_title = "New Chat"
            self.title_label.setText("New Chat")
            self._clear_messages()
            logger.info(f"New chat created: {session_id}")
            return session_id
        except Exception as e:
            logger.error(f"Failed to create new chat: {e}")
            return None
