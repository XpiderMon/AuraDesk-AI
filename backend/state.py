"""Runtime companion state and WebSocket broadcast hub."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class CompanionState(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"
    ERROR = "error"


class ConnectionManager:
    """Manages active WebSocket connections for Wallpaper Engine and Desktop UI clients."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections.add(websocket)
        logger.info("WebSocket client connected (active=%d)", len(self._connections))

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(websocket)
        logger.info("WebSocket client disconnected (active=%d)", len(self._connections))

    @property
    def active_count(self) -> int:
        return len(self._connections)

    async def broadcast(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        """Broadcast an event JSON message to all connected WebSocket clients."""
        message = {
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": payload or {},
        }
        async with self._lock:
            targets = list(self._connections)

        stale: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)

        if stale:
            async with self._lock:
                for ws in stale:
                    self._connections.discard(ws)


class RuntimeState:
    """Holds live runtime state for the companion backend."""

    def __init__(self) -> None:
        self.started_at: datetime = datetime.now(timezone.utc)
        self.companion_state: CompanionState = CompanionState.IDLE
        self.current_emotion: str = "neutral"
        self.status_message: str = "Ready"
        self.active_provider: str | None = None
        self.ws_manager = ConnectionManager()

    def snapshot(self) -> dict[str, Any]:
        uptime = (datetime.now(timezone.utc) - self.started_at).total_seconds()
        return {
            "companion_state": self.companion_state.value,
            "emotion": self.current_emotion,
            "status_message": self.status_message,
            "active_provider": self.active_provider,
            "uptime_seconds": round(uptime, 2),
            "ws_clients": self.ws_manager.active_count,
        }

    async def set_emotion(self, emotion: str) -> None:
        normalized = (emotion or "neutral").strip().lower() or "neutral"
        self.current_emotion = normalized
        await self.ws_manager.broadcast("emotion_changed", {"emotion": normalized})

    async def set_companion_state(
        self,
        state: CompanionState,
        message: str = "",
        provider: str | None = None,
    ) -> dict[str, Any]:
        self.companion_state = state
        self.status_message = message or state.value.capitalize()
        if provider is not None:
            self.active_provider = provider
        snap = self.snapshot()
        await self.ws_manager.broadcast("state_changed", snap)
        return snap
