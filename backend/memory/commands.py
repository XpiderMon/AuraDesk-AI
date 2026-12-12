"""Manual memory command parser ('Remember this', 'Forget this', 'What do you remember')."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class MemoryCommand:
    action: Literal["remember", "forget", "recall"]
    target: str


_REMEMBER_RE = re.compile(
    r"^(?:please\s+)?remember(?:\s+this|\s+that)?\s*[:,-]?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_FORGET_RE = re.compile(
    r"^(?:please\s+)?forget(?:\s+this|\s+that|\s+about)?\s*[:,-]?\s*(.+)$",
    re.IGNORECASE | re.DOTALL,
)
_RECALL_RE = re.compile(
    r"^(?:what\s+do\s+you\s+(?:remember|know)\s+about\s+me|show\s+(?:my\s+)?memories|list\s+(?:my\s+)?memories)\s*\??$",
    re.IGNORECASE,
)


def parse_memory_command(text: str) -> MemoryCommand | None:
    """Detect manual user memory directives."""
    stripped = text.strip()
    if not stripped:
        return None

    if _RECALL_RE.match(stripped):
        return MemoryCommand(action="recall", target="")

    rem = _REMEMBER_RE.match(stripped)
    if rem and rem.group(1).strip():
        return MemoryCommand(action="remember", target=rem.group(1).strip())

    fgt = _FORGET_RE.match(stripped)
    if fgt and fgt.group(1).strip():
        return MemoryCommand(action="forget", target=fgt.group(1).strip())

    return None
