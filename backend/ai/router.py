"""Hybrid AI router supporting local-only, cloud-only, and automatic fallback modes."""

from __future__ import annotations

import logging
import time
from typing import Any

from backend.ai.ollama_client import OllamaClient
from backend.ai.openrouter_client import OpenRouterClient
from backend.ai.types import AIProviderError, AIResponse
from backend.config.settings import Settings

logger = logging.getLogger(__name__)


class HybridAIRouter:
    """Routes chat completions between local Ollama and cloud OpenRouter."""

    def __init__(
        self,
        ollama_client: OllamaClient | None = None,
        openrouter_client: OpenRouterClient | None = None,
    ) -> None:
        self.ollama = ollama_client or OllamaClient()
        self.openrouter = openrouter_client or OpenRouterClient()

    async def get_provider_status(
        self,
        settings: Settings,
        openrouter_configured: bool,
    ) -> dict[str, Any]:
        ollama_status = await self.ollama.check_status(
            base_url=settings.ai.ollama.base_url,
            selected_model=settings.ai.ollama.model,
        )
        return {
            "mode": settings.ai.mode,
            "ollama": {
                "running": ollama_status.running,
                "base_url": ollama_status.base_url,
                "selected_model": settings.ai.ollama.model,
                "selected_model_available": ollama_status.selected_model_available,
                "models": ollama_status.models,
                "error": ollama_status.error,
            },
            "openrouter": {
                "configured": openrouter_configured,
                "selected_model": settings.ai.openrouter.model,
                "base_url": settings.ai.openrouter.base_url,
                "error": None if openrouter_configured else "API key not configured.",
            },
        }

    async def generate(
        self,
        messages: list[dict[str, str]],
        settings: Settings,
        openrouter_api_key: str | None,
    ) -> AIResponse:
        mode = settings.ai.mode
        temp = settings.ai.temperature
        max_tokens = settings.ai.max_tokens
        started = time.monotonic()

        if mode == "local":
            text = await self.ollama.chat(
                base_url=settings.ai.ollama.base_url,
                model=settings.ai.ollama.model,
                messages=messages,
                temperature=temp,
                max_tokens=max_tokens,
                timeout_seconds=settings.ai.ollama.timeout_seconds,
                num_ctx=settings.ai.ollama.num_ctx,
                keep_alive=settings.ai.ollama.keep_alive,
            )
            return AIResponse(
                text=text,
                provider="ollama",
                model=settings.ai.ollama.model,
                fallback_used=False,
                latency_ms=int((time.monotonic() - started) * 1000),
            )

        if mode == "cloud":
            text = await self.openrouter.chat(
                base_url=settings.ai.openrouter.base_url,
                api_key=openrouter_api_key,
                model=settings.ai.openrouter.model,
                messages=messages,
                temperature=temp,
                max_tokens=max_tokens,
                timeout_seconds=settings.ai.openrouter.timeout_seconds,
            )
            return AIResponse(
                text=text,
                provider="openrouter",
                model=settings.ai.openrouter.model,
                fallback_used=False,
                latency_ms=int((time.monotonic() - started) * 1000),
            )

        # mode == "auto": Prefer local Ollama, fall back to OpenRouter only if configured.
        try:
            text = await self.ollama.chat(
                base_url=settings.ai.ollama.base_url,
                model=settings.ai.ollama.model,
                messages=messages,
                temperature=temp,
                max_tokens=max_tokens,
                timeout_seconds=settings.ai.ollama.timeout_seconds,
                num_ctx=settings.ai.ollama.num_ctx,
                keep_alive=settings.ai.ollama.keep_alive,
            )
            return AIResponse(
                text=text,
                provider="ollama",
                model=settings.ai.ollama.model,
                fallback_used=False,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
        except AIProviderError as local_err:
            logger.warning("Local Ollama failed in auto mode: %s", local_err)
            if not openrouter_api_key or not openrouter_api_key.strip():
                raise AIProviderError(
                    "hybrid",
                    f"Local AI unavailable ({local_err}) and cloud fallback (OpenRouter) is not configured.",
                    status_code=local_err.status_code,
                ) from local_err

            try:
                text = await self.openrouter.chat(
                    base_url=settings.ai.openrouter.base_url,
                    api_key=openrouter_api_key,
                    model=settings.ai.openrouter.model,
                    messages=messages,
                    temperature=temp,
                    max_tokens=max_tokens,
                    timeout_seconds=settings.ai.openrouter.timeout_seconds,
                )
                return AIResponse(
                    text=text,
                    provider="openrouter",
                    model=settings.ai.openrouter.model,
                    fallback_used=True,
                    fallback_reason=str(local_err),
                    latency_ms=int((time.monotonic() - started) * 1000),
                )
            except AIProviderError as cloud_err:
                raise AIProviderError(
                    "hybrid",
                    f"Local AI failed ({local_err}); Cloud fallback also failed ({cloud_err}).",
                    status_code=cloud_err.status_code,
                    retryable=cloud_err.retryable,
                ) from cloud_err
