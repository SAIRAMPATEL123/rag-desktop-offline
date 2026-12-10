"""
Chat Widget - WhatsApp/Slack-style chat interface
Token-by-token streaming with cancel support and source citations
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTextEdit, QTextBrowser,
    QPushButton, QScrollArea, QLabel, QFrame, QFileDialog, QMessageBox, QSizePolicy, QApplication,
    QMenu
)
from PyQt6.QtCore import Qt, QThreadPool, pyqtSlot, pyqtSignal, QSize, QTimer
from PyQt6.QtGui import QTextCursor, QFont, QTextOption, QTextDocument, QAction
import threading
from pathlib import Path
from loguru import logger
import json
from datetime import datetime

from desktop_app.workers.chat_worker import ChatWorker


def measure_text_dimensions(text: str, font: QFont, max_width: int) -> tuple:
    """Measure exact wrapped text dimensions using QTextDocument.

    Returns: (ideal_width, wrapped_height)
    """
    doc = QTextDocument()
    doc.setDefaultFont(font)
    doc.setPlainText(text)

    # Try single line first
    doc.setTextWidth(-1)
    single_width = int(doc.size().width())
    single_height = int(doc.size().height())

    # If fits in max_width, use single line; otherwise wrap
    if single_width <= max_width:
        return single_width, single_height

    # Wrap at max_width
    doc.setTextWidth(max_width)
    wrapped_height = int(doc.size().height())
    return max_width, wrapped_height


class NoScrollTextBrowser(QTextBrowser):
    """Assistant message browser that doesn't scroll internally, delegates to outer scroll area.

    Optimized to avoid paint thrashing during scroll and streaming.
    """

    def __init__(self):
        super().__init__()
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)  # Optimize background painting
        self._is_streaming = False  # Track if actively receiving tokens
        self._is_scrolling_parent = False  # Track if outer scroll area is scrolling
        # Only connect size changed when NOT streaming (avoid thrashing during token insertion)
        if not self._is_streaming:
            self.document().documentLayout().documentSizeChanged.connect(self._adjust_height)

    def wheelEvent(self, event):
        """Ignore wheel events so outer QScrollArea handles them."""
        event.ignore()

    def resizeEvent(self, event):
        """Adjust height when widget is resized."""
        super().resizeEvent(event)
        QTimer.singleShot(0, self._adjust_height)

    def _adjust_height(self):
        """Adjust height to fit document content without internal scrolling.

        Only updates height if it differs from current by > 2px to avoid redundant repaints.
        Skips updates while parent scroll area is actively scrolling to prevent blur.
        """
        # Skip height updates during active scrolling to prevent paint thrashing
        if self._is_scrolling_parent:
            return

        viewport_width = self.viewport().width() if self.viewport().width() > 0 else self.width()
        if viewport_width <= 0:
            viewport_width = 400  # Fallback for initial layout

        self.document().setTextWidth(viewport_width)
        h = int(self.document().size().height()) + int(self.frameWidth() * 2) + 12

        # Only update if height changed significantly (> 2px tolerance)
        current_min = self.minimumHeight()
        if abs(h - current_min) > 2:
            self.setMinimumHeight(h)
            self.setMaximumHeight(h)
            # Batch geometry update with scroll state to avoid thrashing
            self.updateGeometry()

    def pause_height_tracking(self):
        """Pause height adjustments during token streaming to avoid layout thrashing."""
        self._is_streaming = True
        try:
            self.document().documentLayout().documentSizeChanged.disconnect(self._adjust_height)
        except (RuntimeError, TypeError):
            pass  # Signal already disconnected

    def resume_height_tracking(self):
        """Resume height adjustments after streaming completes."""
        self._is_streaming = False
        try:
            self.document().documentLayout().documentSizeChanged.connect(self._adjust_height)
        except (RuntimeError, TypeError):
            pass  # Signal already connected

    def sizeHint(self):
        """Return natural document size."""
        return QSize(int(self.document().size().width()), int(self.document().size().height()))


class ChatInputEdit(QTextEdit):
    """Custom QTextEdit with Enter-to-send and Shift+Enter for newline"""
    send_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setMaximumHeight(120)
        self.document().contentsChanged.connect(self._adjust_height)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Return or event.key() == Qt.Key.Key_Enter:
            if event.modifiers() == Qt.KeyboardModifier.ShiftModifier:
                # Shift+Enter: insert newline
                super().keyPressEvent(event)
            else:
                # Enter without shift: send message
                self.send_requested.emit()
        else:
            super().keyPressEvent(event)

    def _adjust_height(self):
        """Auto-resize height based on content (1-5 lines)"""
        doc_height = self.document().size().height()
        margin = self.contentsMargins().top() + self.contentsMargins().bottom()
        new_height = int(doc_height) + margin + 4

        min_height = 35  # ~1 line
        max_height = 120  # ~5 lines
        new_height = max(min_height, min(max_height, new_height))

        self.setMaximumHeight(new_height)


class MessageBubble(QFrame):
    """Single message bubble (user or assistant)"""

    def __init__(self, role: str, content: str, sources: list = None, max_width: int = None):
        super().__init__()
        self.role = role
        self.content = content
        self.sources = sources or []
        self.copy_btn = None
        self.max_width = max_width or 700  # Default fallback
        self.content_label = None
        self._setup_ui()

    def _setup_ui(self):
        """Setup bubble UI"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)  # Tight spacing between question and reply

        if self.role == 'user':
            # User message: right-aligned pill with proper text measurement
            msg_layout = QHBoxLayout()
            msg_layout.setContentsMargins(0, 0, 0, 0)
            msg_layout.setSpacing(0)
            msg_layout.addStretch()

            self.content_label = QLabel(self.content)
            self.content_label.setWordWrap(True)
            self.content_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.content_label.setStyleSheet("""
                QLabel {
                    background-color: #EEF2FF;
                    color: #1E293B;
                    border-radius: 18px;
                    padding: 10px 16px;
                    font-size: 13px;
                }
            """)

            # Measure exact dimensions for wrapped text
            font = self.content_label.font()
            ideal_w, wrapped_h = measure_text_dimensions(self.content, font, self.max_width)
            # Set fixed dimensions to prevent clipping
            actual_width = int(min(ideal_w + 32, self.max_width))  # +32 for padding
            self.content_label.setFixedWidth(actual_width)
            self.content_label.setMinimumHeight(int(wrapped_h) + 6)

            msg_layout.addWidget(self.content_label, 0, Qt.AlignmentFlag.AlignRight)
            layout.addLayout(msg_layout)
        else:
            # Assistant message: use NoScrollTextBrowser for smooth streaming
            self.content_label = NoScrollTextBrowser()
            self.content_label.setMarkdown(self.content)
            # Adjust height immediately after setting Markdown
            QTimer.singleShot(0, self.content_label._adjust_height)
            self.content_label.setStyleSheet("""
                QTextBrowser {
                    background-color: transparent;
                    color: #111827;
                    font-size: 14px;
                    font-family: "Segoe UI", Inter, -apple-system, sans-serif;
                    border: none;
                }
            """)

            layout.addWidget(self.content_label)

            # Action row: Copy button + Sources (compact, muted)
            if self.sources or True:  # Always show action row for assistant
                action_layout = QHBoxLayout()
                action_layout.setContentsMargins(0, 4, 0, 0)
                action_layout.setSpacing(8)

                # Copy button
                self.copy_btn = QPushButton("📋 Copy")
                self.copy_btn.setFixedHeight(28)
                self.copy_btn.setStyleSheet("""
                    QPushButton {
                        background-color: transparent;
                        color: #6B7280;
                        font-size: 12px;
                        font-weight: 500;
                        border: 1px solid #E5E7EB;
                        border-radius: 4px;
                        padding: 4px 8px;
                    }
                    QPushButton:hover {
                        background-color: #F9FAFB;
                        border: 1px solid #D1D5DB;
                        color: #111827;
                    }
                """)
                self.copy_btn.clicked.connect(self._on_copy)
                action_layout.addWidget(self.copy_btn)

                # Separator
                sep = QLabel("·")
                sep.setStyleSheet("color: #D1D5DB; font-size: 12px;")
                action_layout.addWidget(sep)

                action_layout.addStretch()
                layout.addLayout(action_layout)

            # Sources as clean pills (grouped by document)
            if self.sources:
                # Group sources by document to avoid repetition
                docs_map = {}
                for source in self.sources:
                    doc_name = source.document
                    page = source.page if source.page else "?"
                    if doc_name not in docs_map:
                        docs_map[doc_name] = {
                            'pages': [],
                            'full_name': doc_name,
                            'short_name': Path(doc_name).name
                        }
                    if page not in docs_map[doc_name]['pages']:
                        docs_map[doc_name]['pages'].append(page)

                sources_layout = QHBoxLayout()
                sources_layout.setSpacing(8)
                sources_layout.addSpacing(10)

                # Show first 3 unique documents
                for idx, (doc_name, doc_info) in enumerate(list(docs_map.items())[:3]):
                    # Truncate filename to ~26 chars but keep extension
                    short = doc_info['short_name']
                    if len(short) > 26:
                        name_part = short[:23] + "..."
                    else:
                        name_part = short

                    # Format page numbers as "p. 1, 3"
                    pages_sorted = sorted([int(p) if isinstance(p, int) or p.isdigit() else 0 for p in doc_info['pages']])
                    pages_str = ", ".join(str(p) for p in pages_sorted if p)
                    if pages_str:
                        pill_text = f"📄 {name_part} (p. {pages_str})"
                    else:
                        pill_text = f"📄 {name_part}"

                    pill = QLabel(pill_text)
                    pill.setToolTip(doc_info['full_name'])  # Full name on hover
                    pill.setStyleSheet("""
                        QLabel {
                            background-color: #F3F4F6;
                            color: #6B7280;
                            border-radius: 12px;
                            padding: 6px 12px;
                            font-size: 11px;
                            font-weight: 500;
                        }
                    """)
                    sources_layout.addWidget(pill)

                if len(docs_map) > 3:
                    more = QLabel(f"+{len(docs_map) - 3} more")
                    more.setStyleSheet("""
                        QLabel {
                            background-color: #F3F4F6;
                            color: #6B7280;
                            border-radius: 12px;
                            padding: 6px 12px;
                            font-size: 11px;
                            font-weight: 500;
                        }
                    """)
                    sources_layout.addWidget(more)

                sources_layout.addStretch()
                layout.addLayout(sources_layout)

        self.setStyleSheet("""
            QFrame {
                background-color: transparent;
                border: none;
            }
        """)

    def append_text(self, text: str):
        """Append text to message (for streaming)"""
        self.content += text
        if self.role == 'user':
            self.content_label.setText(self.content)
        else:
            # For assistant: use insertPlainText for smooth streaming
            # (setMarkdown every token causes flickering)
            if isinstance(self.content_label, NoScrollTextBrowser):
                self.content_label.insertPlainText(text)
                # Update size hint based on new content height
                self.content_label.setMinimumHeight(int(self.content_label.document().size().height()) + 4)

    def _on_copy(self):
        """Copy message to clipboard and show brief feedback"""
        clipboard = QApplication.clipboard()
        clipboard.setText(self.content)

        # Briefly show "✓ Copied" then revert
        if self.copy_btn:
            original_text = self.copy_btn.text()
            self.copy_btn.setText("✓ Copied")
            self.copy_btn.setEnabled(False)

            # Revert after 1.5 seconds
            from PyQt6.QtCore import QTimer
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: (
                self.copy_btn.setText(original_text),
                self.copy_btn.setEnabled(True)
            ))
            timer.start(1500)


class ChatWidget(QWidget):
    """
    Main chat interface with streaming and cancel support
    """

    # Signal emitted when session title is updated
    session_title_updated = pyqtSignal()
    # Signal emitted when sidebar toggle is requested
    sidebar_toggle_requested = pyqtSignal()

    def __init__(self, rag_engine):
        super().__init__()
        self.rag_engine = rag_engine
        self.current_session_id = None
        self.current_session_title = None
        self.cancel_event = None
        self.current_worker = None
        self.current_bubble = None  # For streaming
        self.welcome_frame = None  # Track welcome screen
        self.auto_scroll_enabled = True  # Smart scroll: disabled when user scrolls up
        self.last_user_scroll_time = 0  # Timestamp to prevent scroll fighting (milliseconds)
        self.token_buffer = ""  # Buffer tokens for 120ms flush
        self.token_buffer_timer = None  # Timer for flushing buffer
        self._scroll_end_timer = None  # Timer for scroll inactivity detection
        self.scoped_document_ids = None  # Document scope for queries (None = all documents)

        self._setup_ui()

    def _setup_ui(self):
        """Setup UI components"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # === Chat Title Bar (Clean, 52px) ===
        title_bar = QFrame()
        title_bar.setFixedHeight(52)
        title_bar.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border-bottom: 1px solid #F3F4F6;
            }
        """)
        title_layout = QHBoxLayout(title_bar)
        title_layout.setContentsMargins(16, 0, 16, 0)
        title_layout.setSpacing(12)

        # Sidebar toggle button
        self.sidebar_toggle_btn = QPushButton("☰")
        self.sidebar_toggle_btn.setFixedSize(32, 32)
        self.sidebar_toggle_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #111827;
                font-weight: bold;
                font-size: 16px;
                border: none;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #F3F4F6;
            }
        """)
        self.sidebar_toggle_btn.clicked.connect(self.sidebar_toggle_requested.emit)
        title_layout.addWidget(self.sidebar_toggle_btn)

        self.title_label = QLabel("New Chat")
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600; color: #111827;")
        title_layout.addWidget(self.title_label)

        title_layout.addStretch()

        self.export_btn = QPushButton("Export")
        self.export_btn.setFixedHeight(32)
        self.export_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                color: #111827;
                font-weight: 500;
                border: 1px solid #E5E7EB;
                border-radius: 6px;
                padding: 0px 12px;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #F9FAFB;
            }
            QPushButton:pressed {
                background-color: #F3F4F6;
            }
        """)
        self.export_btn.clicked.connect(self._on_export)
        title_layout.addWidget(self.export_btn)

        layout.addWidget(title_bar)

        # === Messages Area (Full Responsive Width) ===
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setStyleSheet("""
            QScrollArea {
                border: none;
                background-color: #FFFFFF;
            }
            QScrollBar:vertical {
                width: 6px;
                background: transparent;
            }
            QScrollBar::handle:vertical {
                background: #D1D5DB;
                border-radius: 3px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #9CA3AF;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                border: none;
                background: none;
            }
        """)

        # Messages widget with responsive padding (32px left/right, max 1040px on ultra-wide)
        self.messages_widget = QWidget()
        self.messages_layout = QVBoxLayout(self.messages_widget)
        self.messages_layout.setSpacing(12)
        self.messages_layout.setContentsMargins(32, 20, 32, 20)
        self.messages_layout.addStretch()

        scroll_area.setWidget(self.messages_widget)
        layout.addWidget(scroll_area, 1)  # Stretch factor 1: take all available space

        # Store scroll area for auto-scroll
        self.scroll_area = scroll_area
        self._setup_scroll_detection()

        # === Input Area (Docked Composer, 22px rounded) ===
        input_frame = QFrame()
        input_frame.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border-top: 1px solid #F3F4F6;
            }
        """)
        input_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(32, 10, 32, 10)
        input_layout.setSpacing(6)

        # === Document Scope Selector ===
        self.scope_frame = QFrame()
        self.scope_frame.setStyleSheet("""
            QFrame {
                background-color: #F9FAFB;
                border: 1px solid #E5E7EB;
                border-radius: 8px;
            }
        """)
        self.scope_frame.setMaximumHeight(32)
        scope_layout = QHBoxLayout(self.scope_frame)
        scope_layout.setContentsMargins(8, 3, 8, 3)
        scope_layout.setSpacing(6)

        # Scope button (clickable pill on left side)
        self.scope_toggle_btn = QPushButton("Scope: All Documents ▾")
        self.scope_toggle_btn.setFixedHeight(26)
        self.scope_toggle_btn.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #6B7280;
                font-weight: 500;
                border: 1px solid #E5E7EB;
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #F3F4F6;
                color: #374151;
            }
        """)
        self.scope_toggle_btn.clicked.connect(self._on_scope_menu)
        scope_layout.addWidget(self.scope_toggle_btn)

        # Container for selected document pills
        self.scope_pills_layout = QHBoxLayout()
        self.scope_pills_layout.setContentsMargins(0, 0, 0, 0)
        self.scope_pills_layout.setSpacing(6)
        scope_layout.addLayout(self.scope_pills_layout)

        scope_layout.addStretch()

        # Always visible (scope selector is always shown)
        input_layout.addWidget(self.scope_frame)

        # Track document ID to name mapping
        self.document_id_to_name = {}

        # Input + Send button row
        input_row = QHBoxLayout()
        input_row.setSpacing(8)
        input_row.setContentsMargins(0, 0, 0, 0)

        # Input text box (custom ChatInputEdit with Enter-to-send)
        self.input_box = ChatInputEdit()
        self.input_box.setPlaceholderText("Ask anything about your documents...")
        self.input_box.setStyleSheet("""
            ChatInputEdit {
                border: 1px solid #E5E7EB;
                border-radius: 22px;
                padding: 10px 16px;
                font-size: 14px;
                background-color: #F9FAFB;
                color: #111827;
                font-family: "Segoe UI", Inter, -apple-system, sans-serif;
                line-height: 1.5;
            }
            ChatInputEdit:focus {
                border: 1px solid #4F46E5;
                background-color: #FFFFFF;
            }
        """)
        self.input_box.send_requested.connect(self._on_send)
        input_row.addWidget(self.input_box)

        # Send/Stop button
        self.send_btn = QPushButton("↑")
        self.send_btn.setFixedSize(32, 32)
        self.send_btn.setStyleSheet("""
            QPushButton {
                background-color: #111827;
                color: white;
                font-weight: bold;
                font-size: 16px;
                border: none;
                border-radius: 16px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #1F2937;
            }
            QPushButton:pressed {
                background-color: #374151;
            }
            QPushButton:disabled {
                background-color: #D1D5DB;
            }
        """)
        self.send_btn.clicked.connect(self._on_send)
        input_row.addWidget(self.send_btn)

        self.stop_btn = QPushButton("■")
        self.stop_btn.setFixedSize(32, 32)
        self.stop_btn.setStyleSheet("""
            QPushButton {
                background-color: #EF4444;
                color: white;
                font-weight: bold;
                font-size: 14px;
                border: none;
                border-radius: 16px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #DC2626;
            }
            QPushButton:pressed {
                background-color: #B91C1C;
            }
        """)
        self.stop_btn.clicked.connect(self._on_stop)
        self.stop_btn.hide()
        input_row.addWidget(self.stop_btn)

        input_layout.addLayout(input_row)

        # Hint text (tiny, muted)
        hint_layout = QHBoxLayout()
        hint_layout.setContentsMargins(16, 6, 0, 0)
        hint_label = QLabel("Enter to send · Shift+Enter for new line")
        hint_label.setStyleSheet("""
            QLabel {
                color: #9CA3AF;
                font-size: 11px;
            }
        """)
        hint_layout.addWidget(hint_label)
        hint_layout.addStretch()
        input_layout.addLayout(hint_layout)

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

            if not messages:
                # Show welcome screen for empty chat
                self._show_welcome_screen()
                return

            # Hide welcome screen if loading messages
            self._hide_welcome_screen()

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

    def _show_welcome_screen(self):
        """Show welcome screen for empty chat"""
        # Remove existing widgets
        self._clear_messages()
        self.welcome_frame = None

        # Welcome frame
        self.welcome_frame = QFrame()
        self.welcome_frame.setStyleSheet("""
            QFrame {
                background-color: transparent;
                border: none;
            }
        """)
        welcome_layout = QVBoxLayout(self.welcome_frame)
        welcome_layout.setContentsMargins(0, 40, 0, 40)
        welcome_layout.setSpacing(20)
        welcome_layout.addStretch()

        # Title
        title = QLabel("Welcome to RAG Desktop")
        title.setStyleSheet("""
            QLabel {
                font-size: 24px;
                font-weight: bold;
                color: #1F2937;
                text-align: center;
            }
        """)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome_layout.addWidget(title)

        # Subtitle
        subtitle = QLabel("Ask questions about your uploaded documents")
        subtitle.setStyleSheet("""
            QLabel {
                font-size: 14px;
                color: #6B7280;
                text-align: center;
            }
        """)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome_layout.addWidget(subtitle)

        # Hint
        hint = QLabel("💡 Tip: Upload PDF, DOCX, TXT, MD, HTML, or JSON files in the Documents section")
        hint.setStyleSheet("""
            QLabel {
                font-size: 12px;
                color: #9CA3AF;
                text-align: center;
                font-style: italic;
            }
        """)
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome_layout.addWidget(hint)

        welcome_layout.addStretch()

        # Insert into messages layout
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, self.welcome_frame)

    def _hide_welcome_screen(self):
        """Hide welcome screen if visible"""
        if self.welcome_frame is not None:
            self.welcome_frame.deleteLater()
            self.welcome_frame = None

    def _add_message_bubble(self, role: str, content: str, sources: list = None):
        """Add a message bubble to the chat"""
        # Hide welcome screen on first message
        self._hide_welcome_screen()

        # Calculate max width for bubbles
        scroll_width = self.scroll_area.viewport().width()
        available_width = scroll_width - 64 if scroll_width > 100 else 700
        max_width = int(available_width * (0.70 if role == 'user' else 0.75))

        bubble = MessageBubble(role, content, sources, max_width=max_width)

        # Insert before the stretch
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, bubble)

        # Smart auto-scroll: scroll to bottom cleanly once when new message arrives
        QTimer.singleShot(20, self._scroll_to_bottom)
        self.auto_scroll_enabled = True  # Re-enable auto-scroll on new message

        return bubble

    def _scroll_to_bottom(self):
        """Scroll to bottom of chat (called with delay to allow layout updates)"""
        if self.auto_scroll_enabled:
            sb = self.scroll_area.verticalScrollBar()
            sb.setValue(sb.maximum())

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

        # Pause height adjustments during streaming to avoid layout thrashing
        if self.current_bubble and hasattr(self.current_bubble.content_label, 'pause_height_tracking'):
            self.current_bubble.content_label.pause_height_tracking()

        # Create cancel event
        self.cancel_event = threading.Event()

        # Create worker
        self.current_worker = ChatWorker(
            self.rag_engine,
            question,
            self.current_session_id,
            self.cancel_event,
            document_ids=self.scoped_document_ids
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
        """Buffer tokens and flush every 60ms to prevent flicker."""
        self.token_buffer += token

        # Start timer if not running (flush buffered tokens every 120ms to avoid layout thrashing)
        if self.token_buffer_timer is None:
            self.token_buffer_timer = QTimer()
            self.token_buffer_timer.setSingleShot(True)
            self.token_buffer_timer.timeout.connect(self._flush_token_buffer)
            self.token_buffer_timer.start(120)

    def _flush_token_buffer(self):
        """Flush buffered tokens to UI and smart-scroll if near bottom (without fighting user scroll)."""
        if self.current_bubble and self.token_buffer:
            self.current_bubble.append_text(self.token_buffer)
            self.token_buffer = ""

            # Smart auto-scroll: only scroll if enabled AND not recently scrolled by user (< 250ms ago)
            if self.auto_scroll_enabled:
                now_ms = int(datetime.now().timestamp() * 1000)
                time_since_scroll = now_ms - self.last_user_scroll_time
                # Skip scrolling if user scrolled within last 250ms (avoid fighting touchpad scroll)
                if time_since_scroll > 250:
                    sb = self.scroll_area.verticalScrollBar()
                    is_near_bottom = sb.value() >= sb.maximum() - 24
                    if is_near_bottom:
                        sb.setValue(sb.maximum())

        self.token_buffer_timer = None

    def _setup_scroll_detection(self):
        """Detect manual scroll and disable/enable auto-scroll accordingly."""
        sb = self.scroll_area.verticalScrollBar()
        # Detect scroll wheel or manual drag
        sb.actionTriggered.connect(self._on_scroll_action)
        # Track active scrolling to prevent paint thrashing
        sb.valueChanged.connect(self._on_scroll_value_changed)
        # Create timer for scroll inactivity detection (timeout = scroll ended)
        self._scroll_end_timer = None

    def _on_scroll_value_changed(self):
        """Called when scrollbar value changes (during active scroll)."""
        # Set active scroll flag on current bubble
        if self.current_bubble and hasattr(self.current_bubble.content_label, '_is_scrolling_parent'):
            self.current_bubble.content_label._is_scrolling_parent = True

        # Reset inactivity timer
        if self._scroll_end_timer is not None:
            self._scroll_end_timer.stop()
        else:
            self._scroll_end_timer = QTimer()
            self._scroll_end_timer.setSingleShot(True)
            self._scroll_end_timer.timeout.connect(self._on_scroll_ended)

        # Clear scroll active flag after 150ms of inactivity
        self._scroll_end_timer.start(150)

    def _on_scroll_ended(self):
        """Mark scroll as inactive and resume height adjustments."""
        if self.current_bubble and hasattr(self.current_bubble.content_label, '_is_scrolling_parent'):
            self.current_bubble.content_label._is_scrolling_parent = False
        if self._scroll_end_timer:
            self._scroll_end_timer.stop()

    @pyqtSlot(object)
    def _on_chat_finished(self, response):
        """Handle chat completion"""
        # Re-enable input
        self.input_box.setEnabled(True)
        self.send_btn.show()
        self.stop_btn.hide()

        # Flush any remaining buffered tokens
        if self.token_buffer and self.current_bubble:
            self.current_bubble.append_text(self.token_buffer)
            self.token_buffer = ""
        if self.token_buffer_timer:
            self.token_buffer_timer.stop()
            self.token_buffer_timer = None

        # Apply full Markdown after streaming completes (not cancelled)
        if not response.cancelled and self.current_bubble and isinstance(self.current_bubble.content_label, NoScrollTextBrowser):
            # Resume height tracking and adjust to full content
            self.current_bubble.content_label.resume_height_tracking()
            self.current_bubble.content_label.setMarkdown(response.answer)
            # Adjust height once after Markdown is applied
            QTimer.singleShot(0, self.current_bubble.content_label._adjust_height)

        # Update bubble with sources (if not cancelled)
        if not response.cancelled and self.current_bubble:
            # Re-add with sources (this will create new bubble with proper formatting)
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

    def _on_scroll_action(self, action):
        """Detect manual scroll and manage auto-scroll state.

        Immediately disables auto-scroll on user scroll, re-enables only when
        scrolled back to bottom. Records timestamp to prevent scroll fighting.
        """
        # Record scroll time to prevent fighting with programmatic scroll
        self.last_user_scroll_time = int(datetime.now().timestamp() * 1000)

        sb = self.scroll_area.verticalScrollBar()
        # Check if user scrolled away from bottom
        is_at_bottom = sb.value() >= sb.maximum() - 24
        # Disable auto-scroll if user scrolls up, re-enable only if they scroll back to bottom
        self.auto_scroll_enabled = is_at_bottom

    def _on_stop(self):
        """Handle stop button click"""
        if self.cancel_event:
            logger.info("Cancelling chat generation")
            self.cancel_event.set()

    def _on_export(self):
        """Export current chat to markdown/text file"""
        if not self.current_session_id:
            QMessageBox.warning(self, "Export Error", "No active chat to export")
            return

        try:
            # Get chat title for suggested filename
            title = self.current_session_title or "chat"
            # Sanitize title for filename
            safe_title = "".join(c if c.isalnum() or c in (' ', '-') else '_' for c in title)
            safe_title = safe_title[:50]  # Limit length

            # Show file save dialog
            default_name = f"{safe_title}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
            file_path, file_filter = QFileDialog.getSaveFileName(
                self,
                "Export Chat",
                default_name,
                "Markdown Files (*.md);;Text Files (*.txt);;All Files (*.*)"
            )

            if not file_path:
                return  # User cancelled

            # Load messages from database
            messages = self.rag_engine.db.get_chat_messages(self.current_session_id)

            if not messages:
                QMessageBox.information(self, "Export", "No messages to export")
                return

            # Build export content
            is_markdown = file_path.endswith('.md')
            content = self._format_export_content(messages, is_markdown)

            # Write to file
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(content)

            logger.info(f"Chat exported to: {file_path}")
            QMessageBox.information(self, "Export Complete", f"Chat exported successfully to:\n{file_path}")

        except Exception as e:
            logger.error(f"Failed to export chat: {e}")
            QMessageBox.critical(self, "Export Error", f"Failed to export chat:\n{e}")

    def _format_export_content(self, messages, is_markdown: bool) -> str:
        """Format chat messages for export"""
        lines = []

        if is_markdown:
            lines.append(f"# Chat: {self.current_session_title}\n")
            lines.append(f"**Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            lines.append("---\n")
        else:
            lines.append(f"Chat: {self.current_session_title}\n")
            lines.append(f"Exported: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            lines.append("-" * 60 + "\n")

        for msg in messages:
            if is_markdown:
                role_header = "**You:**" if msg.role == 'user' else "**Assistant:**"
                lines.append(f"\n{role_header}\n")
                lines.append(f"{msg.content}\n")

                # Add sources if present
                if msg.sources_json:
                    try:
                        sources_data = json.loads(msg.sources_json)
                        if sources_data:
                            lines.append("\n*Sources:*\n")
                            for idx, source in enumerate(sources_data, 1):
                                doc_name = source.get('document', 'Unknown')
                                page = source.get('page')
                                score = source.get('score', 0.0)
                                # Format: filename only if page is None, else filename (page)
                                if page is None or page == '?':
                                    lines.append(f"- {doc_name} (Score: {score:.2f})\n")
                                else:
                                    lines.append(f"- {doc_name} (Page {page}, Score: {score:.2f})\n")
                    except (json.JSONDecodeError, KeyError):
                        pass
            else:
                role_text = "YOU:" if msg.role == 'user' else "ASSISTANT:"
                lines.append(f"\n{role_text}\n")
                lines.append(f"{msg.content}\n")

                # Add sources if present
                if msg.sources_json:
                    try:
                        sources_data = json.loads(msg.sources_json)
                        if sources_data:
                            lines.append("\nSources:\n")
                            for idx, source in enumerate(sources_data, 1):
                                doc_name = source.get('document', 'Unknown')
                                page = source.get('page')
                                score = source.get('score', 0.0)
                                # Format: filename only if page is None, else filename (page)
                                if page is None or page == '?':
                                    lines.append(f"- {doc_name} (Score: {score:.2f})\n")
                                else:
                                    lines.append(f"- {doc_name} (Page {page}, Score: {score:.2f})\n")
                    except (json.JSONDecodeError, KeyError):
                        pass

        if is_markdown:
            lines.append("\n---\n")
            lines.append("*Exported from RAG Desktop*\n")
        else:
            lines.append("\n" + "-" * 60 + "\n")
            lines.append("Exported from RAG Desktop\n")

        return "".join(lines)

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

    def _on_scope_menu(self):
        """Show document selection menu"""
        from PyQt6.QtCore import QPoint

        menu = QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #FFFFFF;
                color: #1E293B;
                border: 1px solid #E2E8F0;
                border-radius: 8px;
                padding: 4px;
            }
            QMenu::item {
                color: #1E293B;
                padding: 6px 14px 6px 26px;
                border-radius: 4px;
                background-color: transparent;
            }
            QMenu::item:selected {
                background-color: #EEF2FF;
                color: #0F172A;
            }
            QMenu::indicator {
                width: 14px;
                height: 14px;
                left: 6px;
            }
        """)

        # Get all indexed documents
        try:
            documents = self.rag_engine.db.get_all_documents()
            self.document_id_to_name = {doc.id: doc.filename for doc in documents}

            # "All Documents (Clear Scope)" at top
            clear_action = menu.addAction("All Documents (Clear Scope)")
            clear_action.triggered.connect(lambda: self._set_scope(None))
            menu.addSeparator()

            # Checkable document items
            for doc in documents:
                action = menu.addAction(Path(doc.filename).name)
                action.setCheckable(True)
                # Mark as checked if currently selected
                if self.scoped_document_ids and doc.id in self.scoped_document_ids:
                    action.setChecked(True)
                action.triggered.connect(lambda checked, doc_id=doc.id: self._toggle_document_scope(doc_id))

            # Show menu upward above the button
            button_global_pos = self.scope_toggle_btn.mapToGlobal(QPoint(0, 0))
            menu_height = menu.sizeHint().height()
            menu_pos = QPoint(button_global_pos.x(), button_global_pos.y() - menu_height)
            menu.exec(menu_pos)

        except Exception as e:
            logger.error(f"Failed to load documents: {e}")
            menu.addAction(f"Error loading documents: {e}")

    def _toggle_document_scope(self, doc_id: int):
        """Toggle document in scope"""
        if self.scoped_document_ids is None:
            # Start new scope with this doc
            self._set_scope([doc_id])
        elif doc_id in self.scoped_document_ids:
            # Remove doc from scope
            new_ids = [d for d in self.scoped_document_ids if d != doc_id]
            self._set_scope(new_ids if new_ids else None)
        else:
            # Add doc to scope
            self._set_scope(self.scoped_document_ids + [doc_id])

    def _set_scope(self, document_ids):
        """Set document scope and update UI"""
        self.scoped_document_ids = document_ids

        # Clean up pills
        while self.scope_pills_layout.count() > 0:
            item = self.scope_pills_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if document_ids is None or len(document_ids) == 0:
            # All documents or no selection
            self.scope_toggle_btn.setText("Scope: All Documents ▾")
        else:
            # Prune stale IDs (documents that were deleted)
            current_doc_ids = {doc.id for doc in self.rag_engine.db.get_all_documents()}
            self.scoped_document_ids = [d for d in document_ids if d in current_doc_ids]

            if not self.scoped_document_ids:
                self.scope_toggle_btn.setText("Scope: All Documents ▾")
            else:
                self.scope_toggle_btn.setText("Scope: ")

                # Add pill badges for selected documents
                for doc_id in self.scoped_document_ids:
                    doc_name = self.document_id_to_name.get(doc_id, f"Doc {doc_id}")
                    short_name = Path(doc_name).name
                    if len(short_name) > 20:
                        short_name = short_name[:17] + "..."

                    # Create removable pill
                    pill_frame = QFrame()
                    pill_frame.setStyleSheet("""
                        QFrame {
                            background-color: #DBEAFE;
                            border: 1px solid #93C5FD;
                            border-radius: 4px;
                            padding: 2px 6px;
                        }
                    """)
                    pill_layout = QHBoxLayout(pill_frame)
                    pill_layout.setContentsMargins(4, 2, 2, 2)
                    pill_layout.setSpacing(4)

                    # Pill text
                    pill_text = QLabel(f"📄 {short_name}")
                    pill_text.setStyleSheet("""
                        QLabel {
                            color: #0369A1;
                            font-size: 11px;
                            font-weight: 500;
                            background: transparent;
                        }
                    """)
                    pill_layout.addWidget(pill_text)

                    # Remove button
                    remove_btn = QPushButton("×")
                    remove_btn.setFixedSize(14, 14)
                    remove_btn.setStyleSheet("""
                        QPushButton {
                            background: transparent;
                            color: #0369A1;
                            border: none;
                            font-weight: bold;
                            font-size: 10px;
                            padding: 0px;
                        }
                        QPushButton:hover {
                            color: #0C4A6E;
                        }
                    """)
                    remove_btn.clicked.connect(lambda _, did=doc_id: self._toggle_document_scope(did))
                    pill_layout.addWidget(remove_btn)

                    self.scope_pills_layout.addWidget(pill_frame)

        logger.debug(f"Scope updated: {self.scoped_document_ids}")
