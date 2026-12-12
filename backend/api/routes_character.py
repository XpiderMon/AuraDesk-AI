"""REST API routes for character discovery, import, customization, activation, and deletion."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, ValidationError

from backend.api.deps import AppContainer, get_container
from backend.character.models import ALL_ALLOWED_EXTS

router = APIRouter(prefix="/api/characters", tags=["character"])


class ActivateCharacterRequest(BaseModel):
    sync_identity: bool = False


def _sync_identity_name_and_personality(raw_text: str, name: str, personality: str) -> str:
    """Update [Character Name] and [Personality] sections in identity.txt cleanly."""
    def _replace_section(doc: str, section: str, value: str) -> str:
        pattern = re.compile(
            rf"(^\[{re.escape(section)}\]\s*\r?\n)(.*?)(?=^\[[^\[\]\r\n]+\]\s*$|\Z)",
            re.IGNORECASE | re.MULTILINE | re.DOTALL,
        )
        if pattern.search(doc):
            return pattern.sub(rf"\1{value.strip()}\n\n", doc, count=1)
        return doc.rstrip() + f"\n\n[{section}]\n{value.strip()}\n"

    updated = _replace_section(raw_text, "Character Name", name)
    if personality.strip():
        updated = _replace_section(updated, "Personality", personality)
    return updated


@router.get("")
async def list_characters(container: AppContainer = Depends(get_container)) -> dict:
    active_id = container.settings_manager.get().character.active_character_id
    items = container.character_manager.list_characters()
    return {
        "active_character_id": active_id,
        "count": len(items),
        "characters": items,
    }


@router.get("/active")
async def get_active_character(container: AppContainer = Depends(get_container)) -> dict:
    active_id = container.settings_manager.get().character.active_character_id
    manifest = container.character_manager.get_character(active_id)
    if manifest is None:
        manifest = container.character_manager.get_character("default")
    return {"active_character_id": manifest["id"], "character": manifest}


@router.post("/import")
async def import_character(
    name: str = Form(..., min_length=1, max_length=80),
    personality: str = Form(default="Helpful, calm, and attentive."),
    format_hint: str = Form(default="auto"),
    scale: float = Form(default=1.0),
    position_x: float = Form(default=82.0),
    position_y: float = Form(default=78.0),
    background_transparent: bool = Form(default=True),
    background_opacity: float = Form(default=0.0),
    sprite_cols: int = Form(default=4),
    sprite_rows: int = Form(default=1),
    sprite_fps: int = Form(default=8),
    idle_file: UploadFile = File(...),
    listening_file: UploadFile | None = File(default=None),
    thinking_file: UploadFile | None = File(default=None),
    speaking_file: UploadFile | None = File(default=None),
    container: AppContainer = Depends(get_container),
) -> dict:
    files: dict[str, tuple[str, bytes]] = {}
    for key, upload in (
        ("idle", idle_file),
        ("listening", listening_file),
        ("thinking", thinking_file),
        ("speaking", speaking_file),
    ):
        if upload is not None and upload.filename:
            data = await upload.read()
            if data:
                files[key] = (upload.filename, data)

    try:
        manifest = container.character_manager.import_character(
            name=name,
            personality=personality,
            format_hint=format_hint,
            scale=scale,
            position_x=position_x,
            position_y=position_y,
            background_transparent=background_transparent,
            background_opacity=background_opacity,
            sprite_cols=sprite_cols,
            sprite_rows=sprite_rows,
            sprite_fps=sprite_fps,
            files=files,
        )
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {"imported": True, "character": manifest}


@router.get("/{char_id}")
async def get_character(
    char_id: str,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        manifest = container.character_manager.get_character(char_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if manifest is None:
        raise HTTPException(status_code=404, detail=f"Character '{char_id}' not found.")
    return {"character": manifest}


@router.put("/{char_id}")
async def update_character(
    char_id: str,
    patch: dict[str, Any],
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        manifest = container.character_manager.update_character(char_id, patch)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    active_id = container.settings_manager.get().character.active_character_id
    if active_id == char_id:
        await container.runtime_state.ws_manager.broadcast(
            "character_changed",
            {"active_character_id": char_id, "character": manifest},
        )
    return {"character": manifest}


@router.post("/{char_id}/upload/{state_name}")
async def upload_character_state_asset(
    char_id: str,
    state_name: str,
    file: UploadFile = File(...),
    container: AppContainer = Depends(get_container),
) -> dict:
    clean_state = state_name.strip().lower()
    if clean_state not in {"idle", "listening", "thinking", "speaking"}:
        raise HTTPException(status_code=422, detail="State must be idle, listening, thinking, or speaking.")
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")
    ext = Path(file.filename).suffix.lower()
    if ext not in ALL_ALLOWED_EXTS:
        raise HTTPException(status_code=422, detail=f"Unsupported extension '{ext}'.")

    existing = container.character_manager.get_character(char_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Character '{char_id}' not found.")

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    target_name = f"{clean_state}{ext}"
    (container.character_manager.characters_dir / char_id / target_name).write_bytes(raw)
    manifest = container.character_manager.update_character(
        char_id, {"animations": {clean_state: target_name}}
    )
    active_id = container.settings_manager.get().character.active_character_id
    if active_id == char_id:
        await container.runtime_state.ws_manager.broadcast(
            "character_changed",
            {"active_character_id": char_id, "character": manifest},
        )
    return {"character": manifest}


@router.post("/{char_id}/activate")
async def activate_character(
    char_id: str,
    body: ActivateCharacterRequest | None = None,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        manifest = container.character_manager.get_character(char_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if manifest is None:
        raise HTTPException(status_code=404, detail=f"Character '{char_id}' not found.")

    container.settings_manager.update({"character": {"active_character_id": char_id}})

    req = body or ActivateCharacterRequest()
    if req.sync_identity:
        current_id = container.identity_manager.get()
        updated_txt = _sync_identity_name_and_personality(
            current_id.raw_text, manifest["name"], manifest.get("personality", "")
        )
        profile = container.identity_manager.update_raw(updated_txt)
        await container.runtime_state.ws_manager.broadcast(
            "identity_updated",
            {
                "character_name": profile.character_name,
                "introduction": profile.introduction,
                "loaded_at": profile.loaded_at,
            },
        )

    await container.runtime_state.ws_manager.broadcast(
        "character_changed",
        {"active_character_id": char_id, "character": manifest},
    )
    return {"activated": True, "active_character_id": char_id, "character": manifest}


@router.delete("/{char_id}")
async def delete_character(
    char_id: str,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        deleted = container.character_manager.delete_character(char_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Character '{char_id}' not found.")

    active_id = container.settings_manager.get().character.active_character_id
    if active_id == char_id:
        container.settings_manager.update({"character": {"active_character_id": "default"}})
        fallback = container.character_manager.get_character("default")
        await container.runtime_state.ws_manager.broadcast(
            "character_changed",
            {"active_character_id": "default", "character": fallback},
        )
    return {"deleted": True, "id": char_id}
