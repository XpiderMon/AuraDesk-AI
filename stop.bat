@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import httpx; from backend.config import AppPaths, SettingsManager; s = SettingsManager(AppPaths.from_base().settings_file).get(); r = httpx.post(f'http://{s.server.host}:{s.server.port}/api/system/shutdown', timeout=3); print('Companion stopped:', r.json())" 2>nul
    if errorlevel 1 (
        echo Companion backend is not currently running.
    )
) else (
    powershell -NoProfile -Command "try { Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/system/shutdown | Out-Null; Write-Host 'Companion stopped.' } catch { Write-Host 'Companion is not running.' }"
)
endlocal
