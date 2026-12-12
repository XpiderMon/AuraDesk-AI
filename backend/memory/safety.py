"""Sensitive data guard to prevent storing secrets, passwords, or API keys in memory."""

from __future__ import annotations

import re

_SENSITIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("api_key_token", re.compile(r"\b(sk-[a-zA-Z0-9_-]{12,}|sk-or-v1-[a-zA-Z0-9_-]{12,}|ghp_[a-zA-Z0-9]{20,}|AIza[a-zA-Z0-9_-]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[a-zA-Z0-9-]{10,})\b")),
    ("credential_phrase", re.compile(r"\b(my\s+password\s+is|password\s*[:=]|passcode\s*[:=]|pin\s+is\s+\d{3,}|secret\s+key\s*[:=]|api\s*key\s*[:=]|access\s*token\s*[:=]|private\s*key|bearer\s+[a-zA-Z0-9._-]{12,})\b", re.IGNORECASE)),
    ("ssn_pattern", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("card_number", re.compile(r"\b(?:\d[ -]*?){13,19}\b")),
]


def contains_sensitive_info(text: str) -> tuple[bool, str | None]:
    """Return (True, reason) if text appears to contain secrets or sensitive credentials."""
    if not text:
        return False, None
    for reason, pattern in _SENSITIVE_PATTERNS:
        if pattern.search(text):
            return True, reason
    return False, None
