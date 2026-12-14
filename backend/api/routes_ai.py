"""REST API routes for Hybrid AI status, Ollama model discovery, and live chat."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from backend.ai.types import AIProviderError
from backend.api.deps import AppContainer, get_container

router = APIRouter(prefix="/api", tags=["ai"])


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=16000)
    conversation_id: int | None = None


@router.get("/ai/status")
async def ai_provider_status(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings_manager.get()
    has_key = bool(container.secrets_manager.get_openrouter_api_key())
    return await container.ai_router.get_provider_status(settings, has_key)


@router.get("/ai/openrouter/test")
async def test_openrouter_key(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings_manager.get()
    api_key = container.secrets_manager.get_openrouter_api_key()
    result = await container.ai_router.openrouter.verify_key(
        base_url=settings.ai.openrouter.base_url,
        api_key=api_key,
    )
    return {**result, **container.secrets_manager.get_status()}


@router.get("/ai/ollama/models")
async def list_ollama_models(container: AppContainer = Depends(get_container)) -> dict:
    settings = container.settings_manager.get()
    status = await container.ai_router.ollama.check_status(
        base_url=settings.ai.ollama.base_url,
        selected_model=settings.ai.ollama.model,
    )
    return {
        "running": status.running,
        "base_url": status.base_url,
        "selected_model": settings.ai.ollama.model,
        "selected_model_available": status.selected_model_available,
        "models": status.models,
        "error": status.error,
    }


@router.get("/ai/web-search")
async def search_web_endpoint(
    q: str = Query(..., min_length=2, max_length=300),
    container: AppContainer = Depends(get_container),
) -> dict:
    results = await container.chat_service._web_search.search(q, max_results=4)
    return {
        "query": q,
        "count": len(results),
        "results": [
            {"title": r.title, "snippet": r.snippet, "url": r.url, "source": r.source}
            for r in results
        ],
    }


@router.post("/chat")
async def send_chat(
    body: ChatRequest,
    container: AppContainer = Depends(get_container),
) -> dict:
    try:
        return await container.chat_service.process_user_message(
            message=body.message,
            conversation_id=body.conversation_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AIProviderError as exc:
        status = 429 if exc.status_code == 429 else (502 if exc.status_code in (401, 403) else 503)
        raise HTTPException(status_code=status, detail=str(exc)) from exc
