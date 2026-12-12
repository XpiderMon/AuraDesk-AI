"""Settings, identity hot-reload, and secure backend secret endpoints."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError

from backend.api.deps import AppContainer, get_container

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["configuration"])


class IdentityUpdateRequest(BaseModel):
    raw_text: str = Field(..., min_length=1, max_length=32000)


class OpenRouterSecretRequest(BaseModel):
    api_key: str = Field(..., min_length=8, max_length=512)


@router.get("/settings")
async def get_settings(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings_manager.get()
    return {
        "settings": settings.model_dump(),
        "secrets": container.secrets_manager.get_status(),
    }


@router.put("/settings")
async def update_settings(
    patch: dict[str, Any],
    container: AppContainer = Depends(get_container),
) -> dict:
    if not patch:
        raise HTTPException(status_code=400, detail="Settings patch payload cannot be empty.")
    try:
        updated = container.settings_manager.update(patch)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if not updated.voice.enabled:
        container.voice_service.stt.unload()

    await container.runtime_state.ws_manager.broadcast(
        "settings_updated",
        {
            "wallpaper": updated.wallpaper.model_dump(),
            "character": updated.character.model_dump(),
            "ai_mode": updated.ai.mode,
        },
    )
    logger.info("Application settings updated")
    return {
        "settings": updated.model_dump(),
        "secrets": container.secrets_manager.get_status(),
    }


@router.get("/identity")
async def get_identity(container: AppContainer = Depends(get_container)) -> dict:
    profile = container.identity_manager.get()
    return {
        "profile": profile.model_dump(),
        "system_prompt_preview": profile.to_system_prompt(),
    }


@router.put("/identity")
async def update_identity(
    body: IdentityUpdateRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        profile = container.identity_manager.update_raw(body.raw_text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    await container.runtime_state.ws_manager.broadcast(
        "identity_updated",
        {
            "character_name": profile.character_name,
            "introduction": profile.introduction,
            "loaded_at": profile.loaded_at,
        },
    )
    logger.info("Identity updated and reloaded for '%s'", profile.character_name)
    return {
        "profile": profile.model_dump(),
        "system_prompt_preview": profile.to_system_prompt(),
    }


@router.post("/identity/reload")
async def reload_identity(container: AppContainer = Depends(get_container)) -> dict:
    profile = container.identity_manager.reload()
    await container.runtime_state.ws_manager.broadcast(
        "identity_updated",
        {
            "character_name": profile.character_name,
            "introduction": profile.introduction,
            "loaded_at": profile.loaded_at,
        },
    )
    logger.info("Identity hot-reloaded from disk ('%s')", profile.character_name)
    return {
        "reloaded": True,
        "profile": profile.model_dump(),
        "system_prompt_preview": profile.to_system_prompt(),
    }


@router.post("/secrets/openrouter")
async def set_openrouter_secret(
    body: OpenRouterSecretRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        container.secrets_manager.set_openrouter_api_key(body.api_key)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    logger.info("OpenRouter API key updated in backend secrets storage")
    return {
        "saved": True,
        "secrets": container.secrets_manager.get_status(),
    }


@router.delete("/secrets/openrouter")
async def delete_openrouter_secret(
    container: AppContainer = Depends(get_container),
) -> dict:
    container.secrets_manager.clear_openrouter_api_key()
    logger.info("OpenRouter API key removed from backend secrets storage")
    return {
        "deleted": True,
        "secrets": container.secrets_manager.get_status(),
    }
