"""Logging setup with rotating file output and an in-memory ring buffer for diagnostics."""

from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock
from typing import Any


class RingBufferHandler(logging.Handler):
    """Stores recent log entries in memory for quick diagnostics queries."""

    def __init__(self, capacity: int = 400) -> None:
        super().__init__()
        self._entries: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._lock = Lock()

    def emit(self, record: logging.LogRecord) -> None:
        entry = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": self.format(record),
        }
        with self._lock:
            self._entries.append(entry)

    def get_entries(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._entries)
        return items[-max(1, min(limit, len(items) or 1)) :] if items else []


_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"


def configure_logging(logs_dir: Path, level: str = "INFO") -> RingBufferHandler:
    """Configure root logging for console, file, and diagnostic ring buffer."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_level = getattr(logging, level.upper(), logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Clear existing handlers on re-initialization (e.g., tests)
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(_LOG_FORMAT)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        logs_dir / "companion.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)

    ring_handler = RingBufferHandler(capacity=400)
    ring_handler.setLevel(log_level)
    ring_handler.setFormatter(logging.Formatter("%(message)s"))

    root_logger.addHandler(console_handler)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(ring_handler)

    return ring_handler
