"""System diagnostics check for Python, SQLite, Ollama, audio devices, characters, and health."""

from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

import httpx

from backend.ai.ollama_client import OllamaClient
from backend.character import CharacterManager
from backend.config import AppPaths, IdentityManager, SecretsManager, SettingsManager
from backend.database import Database
from backend.voice import list_audio_devices


async def run_diagnostics_report(base_dir: Path | None = None) -> dict[str, Any]:
    """Run non-destructive health and readiness checks across all companion subsystems."""
    paths = AppPaths.from_base(base_dir)
    paths.ensure_directories()
    settings = SettingsManager(paths.settings_file).get()
    identity = IdentityManager(paths.identity_file).get()
    secrets = SecretsManager(paths.secrets_file).get_status()

    # 1. SQLite check
    db_cfg_path = Path(settings.memory.db_path)
    db_path = db_cfg_path if db_cfg_path.is_absolute() else (paths.base_dir / db_cfg_path)
    sqlite_ok = False
    sqlite_detail = ""
    try:
        db = Database(db_path)
        row = db.query_one("PRAGMA quick_check;")
        sqlite_ok = bool(row and row[0] == "ok")
        sqlite_detail = f"OK ({db_path.name})" if sqlite_ok else f"Unexpected result: {row}"
        db.close()
    except Exception as exc:
        sqlite_detail = str(exc)

    # 2. Ollama check
    ollama_cli = shutil.which("ollama")
    if not ollama_cli:
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            cand = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
            if cand.exists():
                ollama_cli = str(cand)
    ollama_status = await OllamaClient().check_status(
        base_url=settings.ai.ollama.base_url,
        selected_model=settings.ai.ollama.model,
        timeout_seconds=2.5,
    )

    # 3. Audio devices check
    audio = list_audio_devices()

    # 4. Character & Wallpaper check
    char_mgr = CharacterManager(paths.characters_dir)
    active_char = char_mgr.get_character(settings.character.active_character_id)
    wallpaper_ready = (paths.wallpaper_dir / "index.html").exists() and (
        paths.wallpaper_dir / "project.json"
    ).exists()

    # 5. Live backend probe
    backend_url = f"http://{settings.server.host}:{settings.server.port}"
    backend_running = False
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            resp = await client.get(f"{backend_url}/api/health")
            backend_running = resp.status_code == 200
    except Exception:
        backend_running = False

    checks = {
        "python": {
            "ok": sys.version_info >= (3, 11),
            "version": sys.version.split()[0],
            "platform": platform.platform(),
            "in_venv": sys.prefix != sys.base_prefix,
        },
        "config": {
            "ok": paths.settings_file.exists() and paths.identity_file.exists(),
            "character_name": identity.character_name,
            "ai_mode": settings.ai.mode,
        },
        "sqlite": {
            "ok": sqlite_ok,
            "path": str(db_path),
            "detail": sqlite_detail,
        },
        "ollama": {
            "cli_found": bool(ollama_cli),
            "running": ollama_status.running,
            "selected_model": settings.ai.ollama.model,
            "selected_model_available": ollama_status.selected_model_available,
            "models": ollama_status.models,
            "error": ollama_status.error,
        },
        "openrouter": {
            "configured": secrets["openrouter_configured"],
            "masked": secrets["openrouter_masked"],
            "selected_model": settings.ai.openrouter.model,
        },
        "audio": {
            "ok": len(audio["inputs"]) > 0 and len(audio["outputs"]) > 0,
            "microphones_count": len(audio["inputs"]),
            "speakers_count": len(audio["outputs"]),
            "microphones": [d["name"] for d in audio["inputs"]],
            "speakers": [d["name"] for d in audio["outputs"]],
        },
        "character": {
            "ok": active_char is not None,
            "active_character_id": settings.character.active_character_id,
            "resolved_format": active_char.get("resolved_format") if active_char else None,
        },
        "wallpaper": {
            "ok": wallpaper_ready,
            "project_json": str(paths.wallpaper_dir / "project.json"),
        },
        "backend_server": {
            "url": backend_url,
            "running": backend_running,
        },
    }

    ready_core = checks["python"]["ok"] and checks["config"]["ok"] and checks["sqlite"]["ok"]
    return {
        "overall_ok": ready_core,
        "checks": checks,
    }


def _print_cli_report(report: dict[str, Any]) -> int:
    c = report["checks"]
    print("=== Custom AI Desktop Companion — Diagnostics ===")
    print(f"[{'OK' if c['python']['ok'] else 'FAIL'}] Python {c['python']['version']} (venv={c['python']['in_venv']})")
    print(f"[{'OK' if c['config']['ok'] else 'FAIL'}] Config & Identity (name='{c['config']['character_name']}', ai_mode={c['config']['ai_mode']})")
    print(f"[{'OK' if c['sqlite']['ok'] else 'FAIL'}] SQLite Memory DB: {c['sqlite']['detail']}")

    ol = c["ollama"]
    ol_tag = "OK" if ol["running"] and ol["selected_model_available"] else "WARN"
    print(f"[{ol_tag}] Ollama: running={ol['running']}, models={ol['models']} ({ol['error'] or 'ready'})")

    or_info = c["openrouter"]
    print(f"[{'OK' if or_info['configured'] else 'INFO'}] OpenRouter Cloud: configured={or_info['configured']} ({or_info['selected_model']})")

    aud = c["audio"]
    print(f"[{'OK' if aud['ok'] else 'WARN'}] Audio Devices: {aud['microphones_count']} mic(s), {aud['speakers_count']} speaker(s)")
    if aud["microphones"]:
        print(f"       Microphones: {', '.join(aud['microphones'][:4])}")

    print(f"[{'OK' if c['character']['ok'] else 'FAIL'}] Active Character: {c['character']['active_character_id']} ({c['character']['resolved_format']})")
    print(f"[{'OK' if c['wallpaper']['ok'] else 'FAIL'}] Wallpaper Frontend: {c['wallpaper']['project_json']}")
    print(f"[{'OK' if c['backend_server']['running'] else 'INFO'}] Live Backend Server ({c['backend_server']['url']}): running={c['backend_server']['running']}")
    print(f"Overall Core Readiness: {'PASS' if report['overall_ok'] else 'FAIL'}")
    return 0 if report["overall_ok"] else 1


def main() -> int:
    report = asyncio.run(run_diagnostics_report())
    if "--json" in sys.argv:
        print(json.dumps(report, indent=2))
        return 0 if report["overall_ok"] else 1
    return _print_cli_report(report)


if __name__ == "__main__":
    raise SystemExit(main())
