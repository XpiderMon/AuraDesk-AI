"""Async OpenRouter cloud AI client."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.ai.types import AIProviderError

logger = logging.getLogger(__name__)


class OpenRouterClient:
    """Communicates with OpenRouter's OpenAI-compatible chat completions API."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def verify_key(
        self,
        base_url: str,
        api_key: str | None,
        timeout_seconds: float = 8.0,
    ) -> dict[str, object]:
        if not api_key or not api_key.strip():
            return {"valid": False, "message": "No OpenRouter API key is configured."}
        url = f"{base_url.rstrip('/')}/auth/key"
        try:
            async with httpx.AsyncClient(
                timeout=timeout_seconds, transport=self._transport
            ) as client:
                resp = await client.get(
                    url, headers={"Authorization": f"Bearer {api_key.strip()}"}
                )
        except Exception as exc:
            return {"valid": False, "message": f"Network error testing key: {exc}"}

        if resp.status_code == 200:
            return {"valid": True, "message": "OpenRouter API key is valid and ready."}
        if resp.status_code in (401, 403):
            return {
                "valid": False,
                "message": "OpenRouter rejected this API key (401/403). Paste a valid key to override it.",
            }
        return {"valid": False, "message": f"OpenRouter returned HTTP {resp.status_code}."}

    async def chat(
        self,
        base_url: str,
        api_key: str | None,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 512,
        timeout_seconds: int = 60,
    ) -> str:
        if not api_key or not api_key.strip():
            raise AIProviderError(
                "openrouter",
                "OpenRouter API key is not configured.",
            )

        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://127.0.0.1",
            "X-Title": "Custom AI Desktop Companion",
        }
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

        try:
            async with httpx.AsyncClient(
                timeout=float(timeout_seconds), transport=self._transport
            ) as client:
                resp = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "openrouter",
                f"OpenRouter timed out after {timeout_seconds}s.",
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise AIProviderError(
                "openrouter",
                f"OpenRouter network error (check internet connection): {exc}",
                retryable=True,
            ) from exc

        if resp.status_code in (401, 403):
            raise AIProviderError(
                "openrouter",
                "OpenRouter authentication failed. Check your API key.",
                status_code=resp.status_code,
            )
        if resp.status_code == 429:
            raise AIProviderError(
                "openrouter",
                "OpenRouter rate limit exceeded (HTTP 429). Wait briefly or use local AI.",
                status_code=429,
                retryable=True,
            )
        if resp.status_code >= 400:
            detail = _extract_openrouter_error(resp)
            raise AIProviderError(
                "openrouter",
                f"OpenRouter error ({resp.status_code}): {detail}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise AIProviderError("openrouter", "OpenRouter returned no completion choices.")
        text = str(choices[0].get("message", {}).get("content", "")).strip()
        if not text:
            raise AIProviderError("openrouter", "OpenRouter returned an empty reply.")
        return text


def _extract_openrouter_error(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if err:
            return str(err)
    except Exception:
        pass
    return resp.text[:300] or f"HTTP {resp.status_code}"
