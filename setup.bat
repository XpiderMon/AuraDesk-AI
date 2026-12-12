@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ============================================================
echo   Custom AI Desktop Companion - Plug-and-Play Setup
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found in PATH.
    echo Please install Python 3.11 or 3.12 64-bit from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.11 or newer is required.
    python --version
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/6] Creating Python virtual environment (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [1/6] Existing .venv found.
)

echo [2/6] Installing Python dependencies from requirements.txt...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo [ERROR] Failed to upgrade pip.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies. Check your internet connection.
    pause
    exit /b 1
)

echo [3/6] Initializing configuration, SQLite database, and default character...
".venv\Scripts\python.exe" -c "from backend.config import AppPaths, IdentityManager, SettingsManager; from backend.character import CharacterManager; from backend.database import Database; p = AppPaths.from_base(); p.ensure_directories(); s = SettingsManager(p.settings_file).get(); IdentityManager(p.identity_file).get(); CharacterManager(p.characters_dir); db = Database(p.base_dir / s.memory.db_path); db.close(); print('Configuration ready.')"
if errorlevel 1 (
    echo [ERROR] Failed to initialize configuration files.
    pause
    exit /b 1
)

echo [4/6] Checking Local AI (Ollama)...
set "OLLAMA_EXE="
for /f "delims=" %%i in ('where ollama 2^>nul') do if not defined OLLAMA_EXE set "OLLAMA_EXE=%%i"
if not defined OLLAMA_EXE if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"

if not defined OLLAMA_EXE (
    echo Ollama is not installed yet (~2 GB installer + ~1.3 GB llama3.2:1b model).
    choice /c YN /n /m "Install Ollama for offline local AI now? [Y/N] (Choose N if using Cloud OpenRouter): "
    if errorlevel 2 (
        echo Skipping Ollama install. You can configure OpenRouter in the app under 03 AI Provider.
    ) else (
        where winget >nul 2>nul
        if not errorlevel 1 (
            winget install -e --id Ollama.Ollama --accept-source-agreements --accept-package-agreements
            if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
        ) else (
            echo [WARN] winget not found. Download Ollama from https://ollama.com/download/windows
        )
    )
)

if defined OLLAMA_EXE (
    echo Starting Ollama service and ensuring local model llama3.2:1b is downloaded...
    ".venv\Scripts\python.exe" -c "from backend.launcher import ensure_ollama_running; from backend.config import AppPaths, SettingsManager; s = SettingsManager(AppPaths.from_base().settings_file).get(); ok = ensure_ollama_running(s.ai.ollama.base_url, wait_seconds=10.0); print('Ollama running:', ok)"
    "%OLLAMA_EXE%" pull llama3.2:1b
)

echo [5/6] Pre-caching Faster-Whisper CPU voice model (tiny / int8)...
".venv\Scripts\python.exe" -c "from faster_whisper import WhisperModel; WhisperModel('tiny', device='cpu', compute_type='int8', cpu_threads=2); print('Faster-Whisper tiny model ready.')"

echo [6/6] Running diagnostics...
".venv\Scripts\python.exe" -m backend.diagnostics
echo.
echo Setup complete! Double-click "run.bat" to open the app.
pause
exit /b 0
