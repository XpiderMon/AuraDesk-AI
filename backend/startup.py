"""Manages optional Windows login auto-start via the user's Startup folder."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def get_windows_startup_dir() -> Path:
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


class StartupManager:
    """Creates or removes a clean Startup launcher script without touching the Windows Registry."""

    SCRIPT_NAME = "CustomAICompanion.bat"

    def __init__(self, base_dir: Path, startup_dir: Path | None = None) -> None:
        self._base_dir = base_dir
        self._startup_dir = startup_dir or get_windows_startup_dir()

    @property
    def target_file(self) -> Path:
        return self._startup_dir / self.SCRIPT_NAME

    def is_enabled(self) -> bool:
        return self.target_file.exists()

    def set_enabled(self, enabled: bool) -> bool:
        if enabled:
            self._startup_dir.mkdir(parents=True, exist_ok=True)
            pythonw = self._base_dir / ".venv" / "Scripts" / "pythonw.exe"
            python_exe = pythonw if pythonw.exists() else Path(sys.executable)
            content = (
                "@echo off\n"
                f'cd /d "{self._base_dir}"\n'
                f'start "" "{python_exe}" -m backend.launcher --no-window\n'
            )
            self.target_file.write_text(content, encoding="utf-8")
            return True

        if self.target_file.exists():
            self.target_file.unlink()
        return False

    def status(self) -> dict:
        return {
            "enabled": self.is_enabled(),
            "startup_script": str(self.target_file),
        }


def launch_uninstaller(base_dir: Path, remove_user_data: bool = False) -> bool:
    """Spawn uninstall.bat detached so Windows can unlock and remove .venv safely."""
    script = base_dir / "uninstall.bat"
    if not script.is_file() or os.name != "nt":
        return False

    data_flag = "--remove-data" if remove_user_data else "--keep-data"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        ["cmd.exe", "/c", str(script), "--silent", data_flag],
        cwd=str(base_dir),
        creationflags=creationflags,
        close_fds=True,
    )
    return True
