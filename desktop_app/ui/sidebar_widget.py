"""
Sidebar Widget - Chat session management and navigation
WhatsApp/Slack-style session list
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QPushButton, QListWidget,
    QListWidgetItem, QLabel, QMenu, QInputDialog, QMessageBox
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction
from loguru import logger


class SidebarWidget(QWidget):
    """
    Sidebar for chat session management

    Features:
    - "+ New Chat" button
    - List of chat sessions (sorted by most recent)
    - Delete chat with confirmation
    - Switch between Chats / Documents / Settings views
    """

    # Signals
    new_chat_requested = pyqtSignal()
    session_selected = pyqtSignal(int)  # session_id
    session_deleted = pyqtSignal(int)  # session_id
    view_changed = pyqtSignal(str)  # "chats", "documents", "settings"

    def __init__(self, rag_engine):
        super().__init__()
        self.rag_engine = rag_engine
        self.current_view = "chats"

        self._setup_ui()
        self.refresh_sessions()

    def _setup_ui(self):
        """Setup UI components"""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        # === New Chat Button (Clean, Understated) ===
        self.new_chat_btn = QPushButton("+ New Chat")
        self.new_chat_btn.setMinimumHeight(36)
        self.new_chat_btn.setStyleSheet("""
            QPushButton {
                background-color: #FFFFFF;
                color: #111827;
                font-weight: 500;
                font-size: 13px;
                border: 1px solid #E5E7EB;
                border-radius: 6px;
            }
            QPushButton:hover {
                background-color: #F3F4F6;
            }
            QPushButton:pressed {
                background-color: #E5E7EB;
            }
        """)
        self.new_chat_btn.clicked.connect(self._on_new_chat)
        layout.addWidget(self.new_chat_btn)

        # === View Toggle Buttons ===
        view_layout = QVBoxLayout()
        view_layout.setSpacing(2)

        self.chats_btn = QPushButton("💬 Chats")
        self.chats_btn.setCheckable(True)
        self.chats_btn.setChecked(True)
        self.chats_btn.clicked.connect(lambda: self._on_view_change("chats"))

        self.docs_btn = QPushButton("📂 Documents")
        self.docs_btn.setCheckable(True)
        self.docs_btn.clicked.connect(lambda: self._on_view_change("documents"))

        self.settings_btn = QPushButton("⚙️ Settings")
        self.settings_btn.setCheckable(True)
        self.settings_btn.clicked.connect(lambda: self._on_view_change("settings"))

        # Style for view buttons
        button_style = """
            QPushButton {
                text-align: left;
                padding: 10px;
                border: none;
                background-color: transparent;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #f0f0f0;
            }
            QPushButton:checked {
                background-color: #e0e0e0;
                font-weight: bold;
            }
        """
        self.chats_btn.setStyleSheet(button_style)
        self.docs_btn.setStyleSheet(button_style)
        self.settings_btn.setStyleSheet(button_style)

        view_layout.addWidget(self.chats_btn)
        view_layout.addWidget(self.docs_btn)
        view_layout.addWidget(self.settings_btn)
        layout.addLayout(view_layout)

        # === Separator ===
        separator = QLabel()
        separator.setFixedHeight(1)
        separator.setStyleSheet("background-color: #E5E7EB;")
        layout.addWidget(separator)

        # === Chat Sessions List (Compact, Spacious) ===
        self.sessions_label = QLabel("Recent Chats")
        self.sessions_label.setStyleSheet("font-weight: 500; color: #6B7280; font-size: 12px; padding: 4px 0px;")
        layout.addWidget(self.sessions_label)

        self.sessions_list = QListWidget()
        self.sessions_list.setStyleSheet("""
            QListWidget {
                border: none;
                background-color: transparent;
            }
            QListWidget::item {
                padding: 8px;
                height: 36px;
                border-radius: 8px;
                margin: 2px 0px;
            }
            QListWidget::item:hover {
                background-color: #F3F4F6;
            }
            QListWidget::item:selected {
                background-color: #E5E7EB;
                color: #111827;
                font-weight: 500;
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
        self.sessions_list.itemClicked.connect(self._on_session_clicked)
        self.sessions_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sessions_list.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self.sessions_list)

        layout.addStretch()

    def _on_new_chat(self):
        """Handle new chat button click"""
        logger.info("New chat requested")
        self.new_chat_requested.emit()

    def _on_view_change(self, view_name: str):
        """Handle view toggle"""
        self.current_view = view_name

        # Update button states
        self.chats_btn.setChecked(view_name == "chats")
        self.docs_btn.setChecked(view_name == "documents")
        self.settings_btn.setChecked(view_name == "settings")

        # Update list visibility
        if view_name == "chats":
            self.sessions_label.show()
            self.sessions_list.show()
        else:
            self.sessions_label.hide()
            self.sessions_list.hide()

        logger.info(f"View changed to: {view_name}")
        self.view_changed.emit(view_name)

    def _on_session_clicked(self, item: QListWidgetItem):
        """Handle session selection"""
        session_id = item.data(Qt.ItemDataRole.UserRole)
        logger.info(f"Session selected: {session_id}")
        self.session_selected.emit(session_id)

    def _show_context_menu(self, pos):
        """Show context menu for session item"""
        item = self.sessions_list.itemAt(pos)
        if not item:
            return

        session_id = item.data(Qt.ItemDataRole.UserRole)

        menu = QMenu(self)

        # Rename action
        rename_action = QAction("✏️ Rename Chat", self)
        rename_action.triggered.connect(lambda: self._rename_session(session_id))
        menu.addAction(rename_action)

        menu.addSeparator()

        # Delete action
        delete_action = QAction("🗑️ Delete Chat", self)
        delete_action.triggered.connect(lambda: self._delete_session(session_id))
        menu.addAction(delete_action)

        menu.exec(self.sessions_list.mapToGlobal(pos))

    def _rename_session(self, session_id: int):
        """Rename a chat session"""
        try:
            sessions = self.rag_engine.db.get_all_chat_sessions()
            session = next((s for s in sessions if s.id == session_id), None)

            if not session:
                logger.error(f"Session not found: {session_id}")
                return

            current_title = session.title

            new_title, ok = QInputDialog.getText(
                self,
                "Rename Chat",
                "Enter new chat title:",
                text=current_title
            )

            if ok and new_title and new_title.strip():
                new_title = new_title.strip()
                self.rag_engine.db.update_chat_session_title(session_id, new_title)
                logger.info(f"Renamed session {session_id}: {current_title} → {new_title}")
                self.refresh_sessions()

        except Exception as e:
            logger.error(f"Failed to rename session: {e}")
            QMessageBox.critical(self, "Error", f"Failed to rename chat:\n{e}")

    def _delete_session(self, session_id: int):
        """Delete a chat session"""
        reply = QMessageBox.question(
            self,
            "Delete Chat",
            "Are you sure you want to delete this chat?\n\nThis will permanently delete all messages.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            try:
                self.rag_engine.db.delete_chat_session(session_id)
                logger.info(f"Deleted session: {session_id}")
                self.session_deleted.emit(session_id)
                self.refresh_sessions()
            except Exception as e:
                logger.error(f"Failed to delete session: {e}")
                QMessageBox.critical(self, "Error", f"Failed to delete chat:\n{e}")

    def refresh_sessions(self):
        """Refresh chat sessions list"""
        try:
            sessions = self.rag_engine.db.get_all_chat_sessions()

            self.sessions_list.clear()

            for session in sessions:
                # Truncate long titles
                title = session.title
                if len(title) > 40:
                    title = title[:37] + "..."

                item = QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole, session.id)
                item.setToolTip(session.title)  # Full title on hover
                self.sessions_list.addItem(item)

            logger.debug(f"Refreshed {len(sessions)} chat sessions")

        except Exception as e:
            logger.error(f"Failed to refresh sessions: {e}")

    def select_session(self, session_id: int):
        """Select a session in the list"""
        for i in range(self.sessions_list.count()):
            item = self.sessions_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == session_id:
                self.sessions_list.setCurrentItem(item)
                break
