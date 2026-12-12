"""Desktop app launcher: starts the local backend if needed and opens a standalone app window."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import httpx

from backend.config import AppPaths, SettingsManager

_EDGE_CANDIDATES = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
_CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)


def find_app_browser() -> str | None:
    """Find Edge or Chrome executable for standalone --app desktop window mode."""
    for name in ("msedge", "msedge.exe", "chrome", "chrome.exe"):
        found = shutil.which(name)
        if found:
            return found
    for path in _EDGE_CANDIDATES + _CHROME_CANDIDATES:
        if Path(path).exists():
            return path
    return None


def find_ollama_exe() -> str | None:
    """Locate Ollama executable on PATH or default Windows per-user install location."""
    found = shutil.which("ollama")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidate = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.exists():
            return str(candidate)
    return None


def ensure_ollama_running(ollama_base_url: str, wait_seconds: float = 5.0) -> bool:
    """Start `ollama serve` silently in the background if Ollama is installed and not running."""
    url = ollama_base_url.rstrip("/")
    try:
        if httpx.get(f"{url}/api/tags", timeout=0.8).status_code == 200:
            return True
    except Exception:
        pass

    exe = find_ollama_exe()
    if not exe:
        return False

    creation_flags = 0
    if sys.platform == "win32":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )

    try:
        subprocess.Popen(
            [exe, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation_flags,
        )
    except Exception:
        return False

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{url}/api/tags", timeout=0.8).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def is_backend_healthy(base_url: str, timeout: float = 1.0) -> bool:
    try:
        resp = httpx.get(f"{base_url}/api/health", timeout=timeout)
        return resp.status_code == 200
    except Exception:
        return False


def ensure_backend_running(base_dir: Path, base_url: str, wait_seconds: float = 15.0) -> bool:
    """Start the backend in the background if not already healthy."""
    if is_backend_healthy(base_url):
        return True

    creation_flags = 0
    if sys.platform == "win32":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )

    # Prefer pythonw.exe when available so no console pops up on Windows
    python_exe = Path(sys.executable)
    if sys.platform == "win32" and python_exe.name.lower() == "python.exe":
        pythonw = python_exe.with_name("pythonw.exe")
        if pythonw.exists():
            python_exe = pythonw

    subprocess.Popen(
        [str(python_exe), "-m", "backend.main"],
        cwd=str(base_dir),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creation_flags,
    )

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if is_backend_healthy(base_url):
            return True
        time.sleep(0.35)
    return False


def open_app_window(url: str) -> str:
    """Open the Desktop App UI in a standalone window (Edge/Chrome --app) or browser fallback."""
    browser = find_app_browser()
    if browser:
        subprocess.Popen(
            [
                browser,
                f"--app={url}",
                "--window-size=1240,820",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return f"app_window:{Path(browser).name}"
    webbrowser.open(url)
    return "default_browser"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch Custom AI Desktop Companion")
    parser.add_argument("--no-window", action="store_true", help="Start backend without opening window")
    args = parser.parse_args(argv)

    paths = AppPaths.from_base()
    paths.ensure_directories()
    settings = SettingsManager(paths.settings_file).get()
    base_url = f"http://{settings.server.host}:{settings.server.port}"

    if settings.ai.mode in ("auto", "local"):
        ensure_ollama_running(settings.ai.ollama.base_url)

    if not ensure_backend_running(paths.base_dir, base_url):
        print(f"ERROR: Companion backend failed to start at {base_url}", file=sys.stderr)
        return 1

    if not args.no_window:
        mode = open_app_window(base_url)
        print(f"Companion app opened ({mode}) at {base_url}")
    else:
        print(f"Companion backend running at {base_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
