"""Shared application dependency container for FastAPI routes."""

from __future__ import annotations

from dataclasses import dataclass
from fastapi import Request, WebSocket

from backend.ai import ChatService, HybridAIRouter
from backend.character import CharacterManager
from backend.config import (
    AppPaths,
    IdentityManager,
    RingBufferHandler,
    SecretsManager,
    SettingsManager,
)
from backend.database import Database
from backend.memory import ConversationService, MemoryService
from backend.state import RuntimeState
from backend.voice import VoiceService


@dataclass
class AppContainer:
    paths: AppPaths
    settings_manager: SettingsManager
    identity_manager: IdentityManager
    secrets_manager: SecretsManager
    runtime_state: RuntimeState
    log_buffer: RingBufferHandler
    database: Database
    memory_service: MemoryService
    conversation_service: ConversationService
    ai_router: HybridAIRouter
    chat_service: ChatService
    voice_service: VoiceService
    character_manager: CharacterManager


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


def get_ws_container(websocket: WebSocket) -> AppContainer:
    return websocket.app.state.container
