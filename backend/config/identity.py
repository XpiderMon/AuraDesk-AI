"""Parser, manager, and hot-reloader for config/identity.txt."""

from __future__ import annotations

import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from pydantic import BaseModel

DEFAULT_IDENTITY_TEXT = """# Companion Identity Configuration
# Edit this file at any time and reload from the settings UI or API without restarting.
# Do not store passwords, API keys, or sensitive personal data here.

[Character Name]
Companion

[Personality]
Helpful, calm, attentive, and curious.

[Speaking Style]
Clear, natural, and concise.

[Behavior]
- Answer accurately and honestly.
- Respect user privacy.

[Introduction]
Hello! I am your desktop AI companion.

[Favorite Topics]
Technology, creativity, and everyday problem solving.

[User Relationship]
A personal desktop assistant.

[Custom Instructions]
Keep responses clear and concise.
"""

_SECTION_MAP = {
    "character name": "character_name",
    "personality": "personality",
    "speaking style": "speaking_style",
    "behavior": "behavior",
    "introduction": "introduction",
    "favorite topics": "favorite_topics",
    "user relationship": "user_relationship",
    "custom instructions": "custom_instructions",
}

_SECTION_HEADER_RE = re.compile(r"^\[([^\[\]\r\n]+)\]\s*$")


class IdentityProfile(BaseModel):
    character_name: str = "Companion"
    personality: str = ""
    speaking_style: str = ""
    behavior: str = ""
    introduction: str = ""
    favorite_topics: str = ""
    user_relationship: str = ""
    custom_instructions: str = ""
    raw_text: str = ""
    loaded_at: str = ""

    def to_system_prompt(self) -> str:
        """Render the identity profile into a structured AI system prompt."""
        parts = [f"Your name is {self.character_name}."]
        sections = [
            ("Personality", self.personality),
            ("Speaking Style", self.speaking_style),
            ("Behavior", self.behavior),
            ("Favorite Topics", self.favorite_topics),
            ("Relationship with User", self.user_relationship),
            ("Custom Instructions", self.custom_instructions),
        ]
        for label, value in sections:
            if value.strip():
                parts.append(f"{label}:\n{value.strip()}")
        return "\n\n".join(parts)


def parse_identity_text(raw_text: str) -> IdentityProfile:
    """Parse section-formatted identity.txt into an IdentityProfile."""
    buckets: dict[str, list[str]] = {field: [] for field in _SECTION_MAP.values()}
    current_field: str | None = None

    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") and current_field is None:
            continue
        match = _SECTION_HEADER_RE.match(stripped)
        if match:
            header_key = match.group(1).strip().lower()
            current_field = _SECTION_MAP.get(header_key)
            continue
        if current_field is not None:
            buckets[current_field].append(line.rstrip())

    cleaned = {k: "\n".join(v).strip() for k, v in buckets.items()}
    if not cleaned["character_name"]:
        cleaned["character_name"] = "Companion"

    return IdentityProfile(
        **cleaned,
        raw_text=raw_text,
        loaded_at=datetime.now(timezone.utc).isoformat(),
    )


class IdentityManager:
    """Thread-safe manager with automatic mtime change detection and hot reload."""

    def __init__(self, identity_file: Path) -> None:
        self._file = identity_file
        self._lock = RLock()
        self._mtime: float | None = None
        self._profile = self._load_or_create()

    @property
    def file_path(self) -> Path:
        return self._file

    def get(self, auto_reload: bool = True) -> IdentityProfile:
        """Return the current identity profile, reloading if the file changed on disk."""
        with self._lock:
            if auto_reload and self._has_file_changed():
                self._profile = self._load_or_create()
            return self._profile.model_copy(deep=True)

    def reload(self) -> IdentityProfile:
        """Force reload identity.txt from disk."""
        with self._lock:
            self._profile = self._load_or_create()
            return self._profile.model_copy(deep=True)

    def update_raw(self, raw_text: str) -> IdentityProfile:
        """Validate, atomically write, and reload identity.txt."""
        if not raw_text.strip():
            raise ValueError("Identity configuration cannot be empty.")
        parsed = parse_identity_text(raw_text)
        with self._lock:
            self._write_atomic(raw_text.rstrip() + "\n")
            self._profile = self._load_or_create()
            return self._profile.model_copy(deep=True)

    def _has_file_changed(self) -> bool:
        if not self._file.exists():
            return False
        current_mtime = self._file.stat().st_mtime
        return self._mtime is None or current_mtime != self._mtime

    def _load_or_create(self) -> IdentityProfile:
        if not self._file.exists():
            self._write_atomic(DEFAULT_IDENTITY_TEXT)
        raw_text = self._file.read_text(encoding="utf-8")
        self._mtime = self._file.stat().st_mtime
        return parse_identity_text(raw_text)

    def _write_atomic(self, content: str) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self._file.parent), prefix=".identity_", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.replace(tmp_path, self._file)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
