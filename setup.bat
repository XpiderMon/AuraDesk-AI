@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   AuraDesk AI - Custom AI Desktop Companion Setup
echo ============================================================
echo.

REM 1. Locate a real Python 3.11+ interpreter (avoiding WindowsApps Store stub)
set "PY_CMD="
set "PY_ARGS="

for %%V in (-3.12 -3.11 -3) do (
    if not defined PY_CMD (
        py %%V -c "import sys, venv; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
        if not errorlevel 1 (
            set "PY_CMD=py"
            set "PY_ARGS=%%V"
        )
    )
)

if not defined PY_CMD (
    python -c "import sys, venv; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
    if not errorlevel 1 (
        set "PY_CMD=python"
    )
)

if not defined PY_CMD (
    for %%P in (
        "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
        "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
        "C:\Program Files\Python312\python.exe"
        "C:\Program Files\Python311\python.exe"
    ) do (
        if not defined PY_CMD if exist %%P (
            %%P -c "import sys, venv; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
            if not errorlevel 1 set "PY_CMD=%%~P"
        )
    )
)

if not defined PY_CMD (
    echo [WARN] Python 3.11 or 3.12 was not found on this PC ^(or only the Windows Store stub exists^).
    where winget >nul 2>nul
    if not errorlevel 1 (
        choice /c YN /n /m "Install Python 3.12 64-bit automatically via winget now? [Y/N]: "
        if not errorlevel 2 (
            winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
            for %%P in (
                "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
                "C:\Program Files\Python312\python.exe"
            ) do (
                if not defined PY_CMD if exist %%P set "PY_CMD=%%~P"
            )
            if not defined PY_CMD (
                py -3.12 -c "import sys" >nul 2>nul
                if not errorlevel 1 (
                    set "PY_CMD=py"
                    set "PY_ARGS=-3.12"
                )
            )
        )
    )
)

if not defined PY_CMD (
    echo.
    echo [ERROR] Python 3.11+ is required to run AuraDesk AI.
    echo Download Python 3.12 64-bit from: https://www.python.org/downloads/
    echo IMPORTANT: Check "Add python.exe to PATH" during installation, then re-run setup.bat.
    pause
    exit /b 1
)

echo Using Python: %PY_CMD% %PY_ARGS%

if not exist ".venv\Scripts\python.exe" (
    echo [1/6] Creating Python virtual environment ^(.venv^)...
    if /I "%PY_CMD%"=="python" (
        python -m venv .venv
    ) else (
        "%PY_CMD%" %PY_ARGS% -m venv .venv
    )
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        echo Make sure you are not running inside a read-only folder like Program Files.
        pause
        exit /b 1
    )
) else (
    echo [1/6] Existing .venv found.
)

echo [2/6] Installing Python dependencies from requirements.txt...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install dependencies from requirements.txt.
    echo Common fixes:
    echo   1. Check your internet connection.
    echo   2. Prefer Python 3.12 64-bit ^(Python 3.13/3.14 may lack prebuilt wheels^).
    echo   3. If a DLL/C++ build error appeared, install Microsoft VC++ Redistributable:
    echo      https://aka.ms/vs/17/release/vc_redist.x64.exe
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

echo [4/6] Checking Local AI ^(Ollama^)...
set "OLLAMA_EXE="
for /f "delims=" %%i in ('where ollama 2^>nul') do if not defined OLLAMA_EXE set "OLLAMA_EXE=%%i"
if not defined OLLAMA_EXE if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"

if not defined OLLAMA_EXE (
    echo Ollama is not installed yet ^(~2 GB installer + ~1.3 GB llama3.2:1b model^).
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
    if errorlevel 1 echo [WARN] Could not pull llama3.2:1b right now. You can pull it later with: ollama pull llama3.2:1b
)

echo [5/6] Pre-caching Faster-Whisper CPU voice model ^(base / int8^)...
".venv\Scripts\python.exe" -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8', cpu_threads=2); print('Faster-Whisper base model ready.')"
if errorlevel 1 echo [WARN] Could not pre-cache Faster-Whisper model now; it will download automatically on first voice use.

echo [6/6] Running diagnostics...
".venv\Scripts\python.exe" -m backend.diagnostics
echo.
echo Setup complete! Double-click "run.bat" to open the app.
pause
exit /b 0
