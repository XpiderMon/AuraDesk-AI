"""Async Ollama local AI client."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

from backend.ai.types import AIProviderError, OllamaStatus

logger = logging.getLogger(__name__)


def _model_matches(installed_name: str, target: str) -> bool:
    inst = installed_name.strip().lower()
    tgt = target.strip().lower()
    if inst == tgt:
        return True
    if ":" not in tgt and inst == f"{tgt}:latest":
        return True
    return False


class OllamaClient:
    """Communicates with a local Ollama daemon over localhost HTTP."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def check_status(
        self,
        base_url: str,
        selected_model: str,
        timeout_seconds: float = 3.0,
    ) -> OllamaStatus:
        url = base_url.rstrip("/")
        try:
            async with httpx.AsyncClient(
                timeout=timeout_seconds, transport=self._transport
            ) as client:
                resp = await client.get(f"{url}/api/tags")
        except httpx.ConnectError:
            return OllamaStatus(
                running=False,
                base_url=url,
                error=f"Ollama is not running or unreachable at {url}.",
            )
        except httpx.TimeoutException:
            return OllamaStatus(
                running=False,
                base_url=url,
                error=f"Timed out checking Ollama at {url}.",
            )
        except Exception as exc:
            return OllamaStatus(
                running=False,
                base_url=url,
                error=f"Failed to query Ollama: {exc}",
            )

        if resp.status_code != 200:
            return OllamaStatus(
                running=False,
                base_url=url,
                error=f"Ollama returned HTTP {resp.status_code} on /api/tags.",
            )

        try:
            data = resp.json()
            raw_models = data.get("models", [])
            models = [str(m.get("name", "")).strip() for m in raw_models if m.get("name")]
        except Exception as exc:
            return OllamaStatus(
                running=True,
                base_url=url,
                error=f"Invalid response from Ollama /api/tags: {exc}",
            )

        available = any(_model_matches(m, selected_model) for m in models)
        err = None
        if not models:
            err = "Ollama is running, but no local models are installed."
        elif not available:
            err = f"Selected local model '{selected_model}' is not installed in Ollama."

        return OllamaStatus(
            running=True,
            base_url=url,
            models=models,
            selected_model_available=available,
            error=err,
        )

    async def warm_up(
        self,
        base_url: str,
        model: str,
        keep_alive: str = "30m",
        num_ctx: int = 1536,
    ) -> bool:
        """Pre-load the Ollama model into GPU/RAM so the first user message responds quickly."""
        url = f"{base_url.rstrip('/')}/api/chat"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [],
            "stream": False,
            "keep_alive": keep_alive,
            "options": {"num_ctx": num_ctx},
        }
        try:
            async with httpx.AsyncClient(timeout=20.0, transport=self._transport) as client:
                resp = await client.post(url, json=payload)
            if resp.status_code == 200:
                logger.info("Pre-warmed Ollama model '%s' (keep_alive=%s)", model, keep_alive)
                return True
        except Exception as exc:
            logger.debug("Ollama warm-up skipped (%s)", exc)
        return False

    async def chat(
        self,
        base_url: str,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 256,
        timeout_seconds: int = 60,
        num_ctx: int = 1536,
        keep_alive: str = "30m",
    ) -> str:
        url = f"{base_url.rstrip('/')}/api/chat"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": num_ctx,
                "repeat_penalty": 1.2,
            },
        }
        try:
            async with httpx.AsyncClient(
                timeout=float(timeout_seconds), transport=self._transport
            ) as client:
                resp = await client.post(url, json=payload)
        except httpx.ConnectError as exc:
            raise AIProviderError(
                "ollama",
                f"Ollama is not running at {base_url}.",
                retryable=True,
            ) from exc
        except httpx.TimeoutException as exc:
            raise AIProviderError(
                "ollama",
                f"Ollama timed out after {timeout_seconds}s.",
                retryable=True,
            ) from exc
        except Exception as exc:
            raise AIProviderError("ollama", f"Ollama request error: {exc}") from exc

        if resp.status_code == 404:
            raise AIProviderError(
                "ollama",
                f"Ollama model '{model}' was not found. Pull it with: ollama pull {model}",
                status_code=404,
            )
        if resp.status_code >= 400:
            detail = _extract_error_message(resp)
            raise AIProviderError(
                "ollama",
                f"Ollama error ({resp.status_code}): {detail}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        data = resp.json()
        text = _extract_chat_text(data)
        if text:
            return text

        # Thinking models (qwen3 / deepseek-r1) can spend num_predict in `message.thinking`,
        # or tiny models can emit an early stop token. Retry once with think disabled.
        retry_payload: dict[str, Any] = {
            **payload,
            "think": False,
            "options": {
                **payload["options"],
                "num_predict": max(256, int(max_tokens)),
            },
        }
        try:
            async with httpx.AsyncClient(
                timeout=float(timeout_seconds), transport=self._transport
            ) as client:
                retry_resp = await client.post(url, json=retry_payload)
                if retry_resp.status_code == 400:
                    retry_payload.pop("think", None)
                    retry_resp = await client.post(url, json=retry_payload)
        except Exception:
            retry_resp = None

        if retry_resp is not None and retry_resp.status_code < 400:
            retry_text = _extract_chat_text(retry_resp.json())
            if retry_text:
                return retry_text

        raise AIProviderError(
            "ollama",
            f"Ollama model '{model}' returned an empty response (try increasing Max Tokens or switching to a non-thinking model like llama3.2:1b or qwen2.5:3b).",
        )


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def _extract_chat_text(data: dict[str, Any]) -> str:
    msg = data.get("message")
    raw = ""
    if isinstance(msg, dict):
        raw = str(msg.get("content", "") or "")
    if not raw.strip() and data.get("response"):
        raw = str(data.get("response", "") or "")
    cleaned = _THINK_BLOCK_RE.sub("", raw).strip()
    return cleaned


def _extract_error_message(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict) and body.get("error"):
            return str(body["error"])
    except Exception:
        pass
    return resp.text[:300] or f"HTTP {resp.status_code}"
