"""REST API routes for long-term memory CRUD, retrieval, commands, and export."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.api.deps import AppContainer, get_container
from backend.memory import SensitiveContentError

router = APIRouter(prefix="/api/memories", tags=["memory"])


class MemoryCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=2000)
    category: str = Field(default="manual")
    importance: int = Field(default=3, ge=1, le=5)


class MemoryUpdateRequest(BaseModel):
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    category: str | None = None
    importance: int | None = Field(default=None, ge=1, le=5)


class ClearConfirmRequest(BaseModel):
    confirm: bool = False


class RetrieveRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    limit: int | None = Field(default=None, ge=1, le=25)


class MemoryCommandRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


@router.get("")
async def list_memories(
    q: str = Query(default="", max_length=200),
    category: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    container: AppContainer = Depends(get_container),
) -> dict:
    items = container.memory_service.list_memories(
        query=q, category=category, limit=limit, offset=offset
    )
    return {"count": len(items), "memories": items}


@router.post("")
async def create_memory(
    body: MemoryCreateRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        item = container.memory_service.add_memory(
            content=body.content,
            category=body.category,
            source="manual",
            importance=body.importance,
        )
    except SensitiveContentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"memory": item}


@router.get("/export")
async def export_memories(container: AppContainer = Depends(get_container)) -> JSONResponse:
    bundle = container.memory_service.export_all()
    return JSONResponse(
        content=bundle,
        headers={"Content-Disposition": 'attachment; filename="companion_memories.json"'},
    )


@router.post("/clear")
async def clear_memories(
    body: ClearConfirmRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    if not body.confirm:
        raise HTTPException(status_code=400, detail="Confirmation required (confirm=true) to clear all memories.")
    deleted = container.memory_service.clear_all(confirm=True)
    return {"cleared": True, "deleted_count": deleted}


@router.post("/retrieve")
async def retrieve_memories(
    body: RetrieveRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    settings = container.settings_manager.get()
    cap = body.limit or settings.memory.max_retrieved_memories
    items = container.memory_service.retrieve_relevant(body.query, limit=cap)
    return {
        "count": len(items),
        "memories": items,
        "formatted": container.memory_service.format_for_prompt(items),
    }


@router.post("/command")
async def run_memory_command(
    body: MemoryCommandRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        result = container.memory_service.handle_command(body.text)
    except SensitiveContentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result


@router.put("/{memory_id}")
async def update_memory(
    memory_id: int,
    body: MemoryUpdateRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        updated = container.memory_service.update_memory(
            memory_id=memory_id,
            content=body.content,
            category=body.category,
            importance=body.importance,
        )
    except SensitiveContentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if updated is None:
        raise HTTPException(status_code=404, detail=f"Memory #{memory_id} not found.")
    return {"memory": updated}


@router.delete("/{memory_id}")
async def delete_memory(
    memory_id: int,
    container: AppContainer = Depends(get_container),
) -> dict:
    deleted = container.memory_service.delete_memory(memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Memory #{memory_id} not found.")
    return {"deleted": True, "id": memory_id}
