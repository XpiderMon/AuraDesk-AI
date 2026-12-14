"""WebSocket endpoint for real-time communication with Wallpaper Engine and Desktop UI."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.ai.emotion import VALID_EMOTIONS
from backend.api.deps import get_ws_container
from backend.state import CompanionState

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])


@router.websocket("/ws")
async def companion_websocket(websocket: WebSocket) -> None:
    container = get_ws_container(websocket)
    ws_manager = container.runtime_state.ws_manager
    await ws_manager.connect(websocket)

    try:
        settings = container.settings_manager.get()
        identity = container.identity_manager.get()
        await websocket.send_json(
            {
                "type": "state_sync",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "data": {
                    **container.runtime_state.snapshot(),
                    "character_name": identity.character_name,
                    "active_character_id": settings.character.active_character_id,
                    "wallpaper": settings.wallpaper.model_dump(),
                },
            }
        )

        while True:
            payload = await websocket.receive_json()
            if not isinstance(payload, dict):
                await websocket.send_json({"type": "error", "data": {"message": "Invalid message format"}})
                continue

            msg_type = str(payload.get("type", "")).strip().lower()
            if msg_type == "ping":
                await websocket.send_json(
                    {
                        "type": "pong",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "data": {"companion_state": container.runtime_state.companion_state.value},
                    }
                )
            elif msg_type == "get_state":
                await websocket.send_json(
                    {
                        "type": "state_sync",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "data": container.runtime_state.snapshot(),
                    }
                )
            elif msg_type == "set_state":
                raw_state = str(payload.get("state", "")).strip().lower()
                try:
                    target = CompanionState(raw_state)
                except ValueError:
                    await websocket.send_json(
                        {"type": "error", "data": {"message": f"Unknown state: {raw_state}"}}
                    )
                    continue
                await container.runtime_state.set_companion_state(
                    target, message=str(payload.get("message", ""))
                )
            elif msg_type == "set_emotion":
                raw_emo = str(payload.get("emotion", "neutral")).strip().lower()
                if raw_emo not in VALID_EMOTIONS:
                    await websocket.send_json(
                        {"type": "error", "data": {"message": f"Unknown emotion: {raw_emo}"}}
                    )
                    continue
                await container.runtime_state.set_emotion(raw_emo)
            else:
                await websocket.send_json(
                    {"type": "error", "data": {"message": f"Unsupported message type: {msg_type}"}}
                )

    except WebSocketDisconnect:
        await ws_manager.disconnect(websocket)
    except Exception as exc:
        logger.warning("WebSocket error: %s", exc)
        await ws_manager.disconnect(websocket)
