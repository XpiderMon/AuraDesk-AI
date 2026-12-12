@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ============================================================
echo   Custom AI Desktop Companion - Update & Verify
echo ============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] .venv not found. Run setup.bat first.
    pause
    exit /b 1
)

echo [1/3] Updating pip and project dependencies (user config, memory DB, and characters are preserved)...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install --upgrade -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Package update failed.
    pause
    exit /b 1
)

echo [2/3] Running automated test verification...
".venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 (
    echo [WARNING] Some tests reported issues. Check output above.
    pause
    exit /b 1
)

echo [3/3] Running diagnostics...
".venv\Scripts\python.exe" -m backend.diagnostics
echo.
echo Update complete!
pause
exit /b 0
