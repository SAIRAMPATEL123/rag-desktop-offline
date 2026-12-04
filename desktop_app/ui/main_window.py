"""
Main Window - 3-panel layout (Sidebar | Chat | Secondary Views)
"""
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QHBoxLayout, QStackedWidget,
    QMessageBox, QApplication
)
from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtGui import QAction
from loguru import logger

from desktop_app.ui.sidebar_widget import SidebarWidget
from desktop_app.ui.chat_widget import ChatWidget
from desktop_app.ui.documents_manager import DocumentsManager
from desktop_app.ui.settings_widget import SettingsWidget


class MainWindow(QMainWindow):
    """
    Main application window with 3-panel layout

    Layout:
    ┌────────────┬──────────────────────────┐
    │  Sidebar   │  Main Content (Stacked)  │
    │            │                          │
    │  - Chats   │  - Chat Widget           │
    │  - Docs    │  - Documents Manager     │
    │  - Settings│  - Settings Widget       │
    └────────────┴──────────────────────────┘
    """

    def __init__(self, rag_engine):
        super().__init__()
        self.rag_engine = rag_engine
        self.current_session_id = None

        self.setWindowTitle("RAG Desktop - Offline AI Assistant")
        self.setGeometry(100, 100, 1400, 900)

        self._setup_ui()
        self._setup_menu()

        # Start with a new chat
        self._create_new_chat()

        logger.info("Main window initialized")

    def _setup_ui(self):
        """Setup main UI layout with collapsible sidebar"""
        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # === Left Sidebar (Collapsible) ===
        self.sidebar = SidebarWidget(self.rag_engine)
        self.sidebar.setFixedWidth(280)
        self.sidebar.setStyleSheet("""
            QWidget {
                background-color: #F9FAFB;
                border-right: 1px solid #E5E7EB;
            }
        """)

        # Connect sidebar signals
        self.sidebar.new_chat_requested.connect(self._create_new_chat)
        self.sidebar.session_selected.connect(self._load_chat_session)
        self.sidebar.session_deleted.connect(self._on_session_deleted)
        self.sidebar.view_changed.connect(self._on_view_changed)

        main_layout.addWidget(self.sidebar)

        # === Main Content (Stacked with centered layout) ===
        self.content_stack = QStackedWidget()
        self.content_stack.setStyleSheet("QStackedWidget { background-color: #FFFFFF; }")

        # Create widgets
        self.chat_widget = ChatWidget(self.rag_engine)
        self.docs_widget = DocumentsManager(self.rag_engine)
        self.settings_widget = SettingsWidget(self.rag_engine)

        # Connect chat widget signals
        self.chat_widget.session_title_updated.connect(self._on_session_title_updated)
        self.chat_widget.sidebar_toggle_requested.connect(self._toggle_sidebar)

        # Add to stack
        self.content_stack.addWidget(self.chat_widget)  # Index 0
        self.content_stack.addWidget(self.docs_widget)  # Index 1
        self.content_stack.addWidget(self.settings_widget)  # Index 2

        main_layout.addWidget(self.content_stack)

    def _setup_menu(self):
        """Setup menu bar"""
        menu_bar = self.menuBar()

        # === File Menu ===
        file_menu = menu_bar.addMenu("&File")

        new_chat_action = QAction("&New Chat", self)
        new_chat_action.setShortcut("Ctrl+N")
        new_chat_action.triggered.connect(self._create_new_chat)
        file_menu.addAction(new_chat_action)

        file_menu.addSeparator()

        exit_action = QAction("E&xit", self)
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        # === View Menu ===
        view_menu = menu_bar.addMenu("&View")

        chats_action = QAction("💬 &Chats", self)
        chats_action.triggered.connect(lambda: self.sidebar._on_view_change("chats"))
        view_menu.addAction(chats_action)

        docs_action = QAction("📂 &Documents", self)
        docs_action.triggered.connect(lambda: self.sidebar._on_view_change("documents"))
        view_menu.addAction(docs_action)

        settings_action = QAction("⚙️ &Settings", self)
        settings_action.triggered.connect(lambda: self.sidebar._on_view_change("settings"))
        view_menu.addAction(settings_action)

        # === Help Menu ===
        help_menu = menu_bar.addMenu("&Help")

        about_action = QAction("&About", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _create_new_chat(self):
        """Create or reuse an empty chat session"""
        try:
            # Check if there's an empty "New Chat" session to reuse
            sessions = self.rag_engine.db.get_all_chat_sessions()
            empty_session = None

            for session in sessions:
                messages = self.rag_engine.db.get_chat_messages(session.id)
                if not messages and session.title == "New Chat":
                    empty_session = session
                    break

            if empty_session:
                session_id = empty_session.id
                logger.info(f"Reusing empty session {session_id}")
            else:
                # Create new session if no empty one exists
                session_id = self.chat_widget.new_chat()

            if session_id:
                self.current_session_id = session_id
                self.chat_widget.set_session(session_id, "New Chat")
                self.sidebar.refresh_sessions()
                self.sidebar.select_session(session_id)

                # Switch to chat view
                self.content_stack.setCurrentWidget(self.chat_widget)
                self.sidebar._on_view_change("chats")

        except Exception as e:
            logger.error(f"Failed to create/reuse chat: {e}")

    def _load_chat_session(self, session_id: int):
        """Load a chat session"""
        try:
            # Get session details
            sessions = self.rag_engine.db.get_all_chat_sessions()
            session = next((s for s in sessions if s.id == session_id), None)

            if session:
                self.current_session_id = session_id
                self.chat_widget.set_session(session_id, session.title)

                # Switch to chat view
                self.content_stack.setCurrentWidget(self.chat_widget)

                logger.info(f"Loaded chat session: {session_id}")
            else:
                logger.error(f"Session not found: {session_id}")

        except Exception as e:
            logger.error(f"Failed to load chat session: {e}")
            QMessageBox.critical(self, "Error", f"Failed to load chat:\n{e}")

    def _on_session_deleted(self, session_id: int):
        """Handle session deletion"""
        if session_id == self.current_session_id:
            # Current session deleted, create new one
            self._create_new_chat()

    def _on_session_title_updated(self):
        """Handle session title update (refresh sidebar)"""
        self.sidebar.refresh_sessions()
        logger.debug("Sidebar refreshed after title update")

    def _on_view_changed(self, view_name: str):
        """Handle view change"""
        if view_name == "chats":
            self.content_stack.setCurrentWidget(self.chat_widget)
        elif view_name == "documents":
            self.content_stack.setCurrentWidget(self.docs_widget)
            # Refresh documents list
            self.docs_widget.refresh()
        elif view_name == "settings":
            self.content_stack.setCurrentWidget(self.settings_widget)

        logger.info(f"View changed to: {view_name}")

    def _toggle_sidebar(self):
        """Toggle sidebar visibility"""
        self.sidebar.setVisible(not self.sidebar.isVisible())
        logger.info(f"Sidebar toggled: {'visible' if self.sidebar.isVisible() else 'hidden'}")

    def _show_about(self):
        """Show about dialog"""
        QMessageBox.about(
            self,
            "About RAG Desktop",
            "<h2>RAG Desktop</h2>"
            "<p>Offline AI Assistant with Retrieval-Augmented Generation</p>"
            "<p><b>Version:</b> 1.0.0</p>"
            "<p><b>Features:</b></p>"
            "<ul>"
            "<li>100% offline operation</li>"
            "<li>Embedded LLM (llama-cpp-python)</li>"
            "<li>Local embeddings (fastembed)</li>"
            "<li>Hybrid search (BM25 + cosine similarity)</li>"
            "<li>Multi-format documents (PDF, DOCX, TXT, MD, HTML, JSON)</li>"
            "</ul>"
            "<p><b>Built with:</b> PyQt6, SQLite, NumPy</p>"
        )

    def closeEvent(self, event):
        """
        Handle window close event

        Rule #3: Clean cancel, wait for workers, close connections
        """
        logger.info("Application closing...")

        # Cancel any active chat generation
        if hasattr(self.chat_widget, 'cancel_event') and self.chat_widget.cancel_event:
            logger.info("Cancelling active chat generation...")
            self.chat_widget.cancel_event.set()

        # Wait for all workers to finish (max 3 seconds)
        thread_pool = QThreadPool.globalInstance()
        if thread_pool.activeThreadCount() > 0:
            logger.info(f"Waiting for {thread_pool.activeThreadCount()} active workers...")
            thread_pool.waitForDone(3000)  # 3 second timeout

        # Close SQLite connections (thread-local cleanup)
        try:
            if hasattr(self.rag_engine.db, '_local'):
                if hasattr(self.rag_engine.db._local, 'conn'):
                    self.rag_engine.db._local.conn.close()
                    logger.info("SQLite connection closed")
        except Exception as e:
            logger.warning(f"Error closing SQLite connection: {e}")

        logger.info("Application closed cleanly")
        event.accept()
