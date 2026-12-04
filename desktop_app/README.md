# RAG-Lines Desktop

Native Windows desktop application for offline AI document search.

## Quick Start

### 1. Install Dependencies

```bash
cd desktop_app
pip install -r requirements.txt
```

**Note:** This installs both desktop UI dependencies (PyQt6, etc.) AND all backend dependencies (ChromaDB, sentence-transformers, PyPDF2, etc.) since the desktop app starts the backend as a subprocess.

### 2. Run Application

```bash
python main.py
```

The app will:
- Automatically start the FastAPI backend
- Open the desktop UI
- Be ready to use!

## Features

- 🔍 **Search**: Natural language search across all documents
- 📄 **Documents**: Upload and manage documents (PDF, TXT, MD, etc.)
- 📊 **Statistics**: View system stats and metrics

## Requirements

- Python 3.11+
- FastAPI backend (in `../src/api/`)
- PyQt6
- 8GB RAM recommended

## Architecture

```
Desktop App (PyQt6)
    ↓ HTTP (localhost:8000)
FastAPI Backend (existing)
    ↓
ChromaDB + Ollama (local)
```

## Logs

Application logs are stored in:
- Windows: `C:\Users\<username>\.rag-lines\logs\desktop_app.log`

## Troubleshooting

**Backend won't start:**
- Check if port 8000 is already in use
- Verify Python backend is accessible at `../src/api/`
- Check logs for details

**Upload fails:**
- Ensure Ollama is running
- Check document format is supported
- Verify backend is healthy (status bar)

**Search returns no results:**
- Upload documents first
- Wait for documents to be processed
- Check backend logs

## Development

Project structure:
```
desktop_app/
├── main.py              # Entry point
├── core/                # Backend manager, API client
├── ui/                  # PyQt widgets
├── requirements.txt     # Dependencies
└── README.md           # This file
```

## License

Same as main RAG-Lines project.
