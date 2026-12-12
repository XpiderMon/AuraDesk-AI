"""REST API routes for persistent conversation history."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.api.deps import AppContainer, get_container

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="New Conversation", max_length=200)
    character_id: str | None = None


class ConversationRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class MessageCreateRequest(BaseModel):
    role: str = Field(default="user")
    content: str = Field(..., min_length=1, max_length=16000)
    provider: str | None = None
    model: str | None = None
    extract_memory: bool = True


class ClearConfirmRequest(BaseModel):
    confirm: bool = False


@router.get("")
async def list_conversations(
    q: str = Query(default="", max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    container: AppContainer = Depends(get_container),
) -> dict:
    items = container.conversation_service.list_conversations(query=q, limit=limit, offset=offset)
    return {"count": len(items), "conversations": items}


@router.post("")
async def create_conversation(
    body: ConversationCreateRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    settings = container.settings_manager.get()
    conv = container.conversation_service.create_conversation(
        title=body.title,
        character_id=body.character_id or settings.character.active_character_id,
    )
    return {"conversation": conv}


@router.post("/clear")
async def clear_conversations(
    body: ClearConfirmRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    if not body.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirmation required (confirm=true) to clear all conversations.",
        )
    deleted = container.conversation_service.clear_all(confirm=True)
    return {"cleared": True, "deleted_count": deleted}


@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: int,
    container: AppContainer = Depends(get_container),
) -> dict:
    conv = container.conversation_service.get_conversation(conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"Conversation #{conversation_id} not found.")
    return {"conversation": conv}


@router.put("/{conversation_id}")
async def rename_conversation(
    conversation_id: int,
    body: ConversationRenameRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        updated = container.conversation_service.rename_conversation(conversation_id, body.title)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Conversation #{conversation_id} not found.")
    return {"conversation": updated}


@router.post("/{conversation_id}/messages")
async def add_conversation_message(
    conversation_id: int,
    body: MessageCreateRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        msg = container.conversation_service.add_message(
            conversation_id=conversation_id,
            role=body.role,
            content=body.content,
            provider=body.provider,
            model=body.model,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    auto_memories = []
    if body.role.strip().lower() == "user" and body.extract_memory:
        settings = container.settings_manager.get()
        if settings.memory.auto_memory_enabled:
            auto_memories = container.memory_service.auto_extract_and_save(body.content)

    return {"message": msg, "auto_saved_memories": auto_memories}


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: int,
    container: AppContainer = Depends(get_container),
) -> dict:
    deleted = container.conversation_service.delete_conversation(conversation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Conversation #{conversation_id} not found.")
    return {"deleted": True, "id": conversation_id}
