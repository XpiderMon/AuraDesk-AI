"""Backend-only secret storage. Secrets are never exposed in plaintext to any frontend."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from threading import RLock
from typing import Any


def mask_secret(secret: str | None) -> str | None:
    """Return a non-reversible masked preview of a secret."""
    if not secret:
        return None
    stripped = secret.strip()
    if len(stripped) <= 8:
        return "*" * len(stripped)
    return f"{stripped[:4]}...{stripped[-4:]}"


class SecretsManager:
    """Stores API keys strictly on the local backend outside settings.json and frontend assets."""

    def __init__(self, secrets_file: Path) -> None:
        self._file = secrets_file
        self._lock = RLock()

    def get_openrouter_api_key(self) -> str | None:
        """Return raw OpenRouter API key for internal backend AI calls only."""
        with self._lock:
            data = self._read_file()
            stored = data.get("openrouter_api_key")
            if isinstance(stored, str) and stored.strip():
                return stored.strip()
        env_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        return env_key or None

    def set_openrouter_api_key(self, api_key: str) -> None:
        cleaned = api_key.strip()
        if len(cleaned) < 8:
            raise ValueError("API key looks too short to be valid.")
        with self._lock:
            data = self._read_file()
            data["openrouter_api_key"] = cleaned
            self._write_atomic(data)

    def clear_openrouter_api_key(self) -> None:
        with self._lock:
            data = self._read_file()
            if "openrouter_api_key" in data:
                del data["openrouter_api_key"]
                self._write_atomic(data)

    def get_status(self) -> dict[str, Any]:
        """Return safe, masked status metadata suitable for API/UI consumption."""
        key = self.get_openrouter_api_key()
        source = None
        with self._lock:
            stored = self._read_file().get("openrouter_api_key")
            if isinstance(stored, str) and stored.strip():
                source = "local_secrets_file"
            elif os.environ.get("OPENROUTER_API_KEY", "").strip():
                source = "environment"
        return {
            "openrouter_configured": bool(key),
            "openrouter_masked": mask_secret(key),
            "openrouter_source": source,
        }

    def _read_file(self) -> dict[str, Any]:
        if not self._file.exists():
            return {}
        try:
            raw = json.loads(self._file.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (json.JSONDecodeError, OSError):
            return {}

    def _write_atomic(self, data: dict[str, Any]) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(data, indent=2) + "\n"
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self._file.parent), prefix=".secrets_", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_path, self._file)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
