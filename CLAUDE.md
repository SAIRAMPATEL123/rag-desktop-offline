# CLAUDE.md - Project Rules and Conventions

## 1. Always Use Virtual Environment (`venv`)

**Rule:** Never use system `python` or `pip`.

- All Python commands, tests, and scripts must be executed using the project's virtual environment.
- **Always use:** `.\venv\Scripts\python.exe` (or `.\venv\Scripts\pip.exe` for package installation)
- **Never use:** `python`, `python3`, or system-level Python

**Examples:**
```bash
# Correct
.\venv\Scripts\python.exe desktop_app/main.py
.\venv\Scripts\python.exe -m py_compile src/core/rag_engine.py
.\venv\Scripts\pip.exe install package-name

# Incorrect - DO NOT DO THIS
python desktop_app/main.py
pip install package-name
```

## 2. Launching the Desktop App

**Rule:** When the user asks to "start the application", "launch the app", or "run the app", launch it in a non-blocking background process so the terminal stays free.

**Command:**
```powershell
powershell -Command "Start-Process -FilePath '.\venv\Scripts\python.exe' -ArgumentList 'desktop_app/main.py'"
```

This launches the PyQt6 GUI window without blocking the terminal.

## 3. Git Safety

**Rule:** Never run `git commit` or `git push` unless explicitly requested by the user.

- Changes are staged manually by the user.
- Code modifications are only made when the user explicitly requests them.
- The user will manually manage all git operations.
