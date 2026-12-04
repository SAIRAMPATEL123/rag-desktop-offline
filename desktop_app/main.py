"""
RAG Desktop - Main Entry Point
Offline standalone AI assistant with embedded models
"""
import sys
import os
from pathlib import Path
from PyQt6.QtWidgets import QApplication, QMessageBox, QDialog, QVBoxLayout, QLabel, QPushButton
from PyQt6.QtCore import Qt, QStandardPaths
from loguru import logger

# Add src to Python path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.core.rag_engine import RAGEngine
from desktop_app.ui.main_window import MainWindow


def setup_logging():
    """Configure logging using QStandardPaths"""
    # Use QStandardPaths for log directory (after QApplication exists)
    app_data_dir = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation
    )

    log_dir = Path(app_data_dir) / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / "desktop_app.log"

    # Configure loguru
    logger.remove()  # Remove default handler
    logger.add(
        log_file,
        rotation="10 MB",
        retention="7 days",
        level="INFO",
        format="{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{line} - {message}"
    )
    logger.add(
        sys.stderr,
        level="INFO",
        format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>"
    )

    logger.info("=" * 60)
    logger.info("RAG Desktop - Offline AI Assistant")
    logger.info("=" * 60)
    logger.info(f"Log file: {log_file}")


class SetupDialog(QDialog):
    """
    Setup dialog shown when models are missing
    """

    def __init__(self, error_message: str):
        super().__init__()
        self.setWindowTitle("Setup Required")
        self.setMinimumWidth(500)

        layout = QVBoxLayout(self)

        # Title
        title = QLabel("<h2>⚠️ Models Not Found</h2>")
        layout.addWidget(title)

        # Error message
        error_label = QLabel(error_message)
        error_label.setWordWrap(True)
        layout.addWidget(error_label)

        # Instructions
        instructions = QLabel(
            "<h3>Setup Instructions:</h3>"
            "<p><b>1. LLM Model (GGUF):</b></p>"
            "<ul>"
            "<li>Download a GGUF model file (e.g., Qwen2.5-0.5B-Instruct-Q4_K_M.gguf)</li>"
            "<li>Place it in: <code>models/</code> directory</li>"
            "<li>Recommended: Qwen2.5-0.5B-Instruct-Q4_K_M.gguf (~380 MB)</li>"
            "</ul>"
            "<p><b>2. Embedding Model:</b></p>"
            "<ul>"
            "<li>Will be downloaded automatically on first run</li>"
            "<li>Stored in: <code>models/fastembed/</code></li>"
            "</ul>"
            "<p><b>3. Restart the application</b></p>"
        )
        instructions.setWordWrap(True)
        instructions.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(instructions)

        # Models directory path
        models_dir = Path(__file__).parent.parent / "models"
        models_dir.mkdir(parents=True, exist_ok=True)

        path_label = QLabel(f"<b>Models directory:</b><br>{models_dir}")
        path_label.setWordWrap(True)
        path_label.setStyleSheet("background-color: #f0f0f0; padding: 10px; border: 1px solid #ccc;")
        layout.addWidget(path_label)

        # Open folder button
        open_btn = QPushButton("📂 Open Models Folder")
        open_btn.clicked.connect(lambda: os.startfile(str(models_dir)))
        layout.addWidget(open_btn)

        # Close button
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)


def main():
    """Main application entry point"""

    # === RULE #1: Proper Initialization Order ===

    # Step 1: Create QApplication FIRST
    app = QApplication(sys.argv)

    # Step 2: Set organization and application names
    # (CRITICAL: Must be done before QStandardPaths is used anywhere)
    app.setOrganizationName("RAGDesktop")
    app.setApplicationName("RAGDesktop")

    # Step 3: Setup logging (now that QApplication exists)
    setup_logging()

    try:
        # Step 4: Initialize RAG Engine (uses QStandardPaths internally)
        logger.info("Initializing RAG Engine...")
        rag_engine = RAGEngine()

        # Step 5: Initialize models (with error handling)
        logger.info("Loading models...")
        try:
            rag_engine.initialize_models(
                llm_model="Qwen2.5-0.5B-Instruct-Q4_K_M.gguf",
                embedding_model="BAAI/bge-small-en-v1.5",
                n_ctx=2048,
                verbose=False
            )
            logger.info("Models loaded successfully")

        except FileNotFoundError as e:
            # === Show Setup Dialog if models missing ===
            logger.error(f"Models not found: {e}")

            dialog = SetupDialog(str(e))
            dialog.exec()

            # Exit gracefully
            logger.info("User closed setup dialog - exiting")
            return 0

        except Exception as e:
            logger.exception("Failed to initialize models")
            QMessageBox.critical(
                None,
                "Initialization Error",
                f"Failed to initialize models:\n\n{e}\n\n"
                "Please check the logs for details."
            )
            return 1

        # Step 6: Create and show main window
        logger.info("Creating main window...")
        window = MainWindow(rag_engine)
        window.show()

        logger.info("Application ready")

        # Step 7: Run application event loop
        exit_code = app.exec()

        logger.info(f"Application exiting with code {exit_code}")
        return exit_code

    except Exception as e:
        logger.exception("Fatal error during startup")
        QMessageBox.critical(
            None,
            "Fatal Error",
            f"An unexpected error occurred:\n\n{e}\n\n"
            "Please check the logs for details."
        )
        return 1
    finally:
        logger.info("Shutdown complete")


if __name__ == "__main__":
    sys.exit(main())
