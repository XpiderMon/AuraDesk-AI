@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

set "SILENT=0"
set "DATA_MODE="

:parse_args
if "%~1"=="" goto args_done
if /I "%~1"=="--silent" set "SILENT=1"
if /I "%~1"=="--remove-data" set "DATA_MODE=remove"
if /I "%~1"=="--keep-data" set "DATA_MODE=keep"
shift
goto parse_args
:args_done

echo ============================================================
echo   AuraDesk AI - Uninstaller
echo ============================================================
echo.
echo This will:
echo   - Stop the AuraDesk AI backend if running
echo   - Remove the Windows Startup launcher ^(if enabled^)
echo   - Remove the local Python environment ^(.venv^), logs, and caches
echo.

if "%SILENT%"=="0" (
    choice /c YN /n /m "Proceed with uninstall? [Y/N]: "
    if errorlevel 2 (
        echo Uninstall cancelled.
        pause
        exit /b 0
    )
)

if not defined DATA_MODE (
    if "%SILENT%"=="1" (
        set "DATA_MODE=keep"
    ) else (
        echo.
        choice /c YN /n /m "Also delete saved memories ^(data/^), settings, and API keys ^(config/.secrets.json^)? [Y/N]: "
        if errorlevel 2 (
            set "DATA_MODE=keep"
        ) else (
            set "DATA_MODE=remove"
        )
    )
)

echo.
echo [1/5] Stopping any running AuraDesk AI backend...
if exist "stop.bat" call "stop.bat" >nul 2>nul
timeout /t 2 /nobreak >nul

set "VENV_DIR=%~dp0.venv"
powershell -NoProfile -Command "$v = [System.IO.Path]::GetFullPath('%VENV_DIR%'); Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($v, [System.StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>nul
timeout /t 1 /nobreak >nul

echo [2/5] Removing Windows Startup shortcut...
set "STARTUP_SCRIPT=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\CustomAICompanion.bat"
if exist "%STARTUP_SCRIPT%" (
    del /f /q "%STARTUP_SCRIPT%" >nul 2>nul
    echo       Removed %STARTUP_SCRIPT%
) else (
    echo       No Windows Startup entry found.
)

set "DESKTOP_DIR=%USERPROFILE%\Desktop"
for %%L in ("AuraDesk AI.lnk" "Launch Companion.lnk" "run.bat - Shortcut.lnk") do (
    if exist "%DESKTOP_DIR%\%%~L" del /f /q "%DESKTOP_DIR%\%%~L" >nul 2>nul
)

echo [3/5] Removing virtual environment ^(.venv^), logs, and caches...
if exist ".venv" rmdir /s /q ".venv"
if exist "logs" rmdir /s /q "logs"
if exist ".pytest_cache" rmdir /s /q ".pytest_cache"
for /d /r %%D in (__pycache__) do (
    if exist "%%~D" rmdir /s /q "%%~D"
)

echo [4/5] Checking user data and secrets...
if /I "%DATA_MODE%"=="remove" (
    if exist "data" rmdir /s /q "data"
    if exist "config\.secrets.json" del /f /q "config\.secrets.json"
    if exist "config\secrets.json" del /f /q "config\secrets.json"
    if exist "config\settings.json" del /f /q "config\settings.json"
    echo       Deleted memories, local models, settings, and API keys.
) else (
    echo       Kept user data ^(data/^) and configuration ^(config/^).
)

echo [5/5] Uninstall complete!
echo.
echo AuraDesk AI runtime files have been removed cleanly.
echo Note: Ollama ^(if installed separately^) and Wallpaper Engine are untouched.
echo You can now delete this project folder if you no longer need the source files.
echo.
if "%SILENT%"=="0" pause
exit /b 0
