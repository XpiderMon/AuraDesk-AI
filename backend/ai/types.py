"""Shared data types and exceptions for hybrid AI providers."""

from __future__ import annotations

from dataclasses import dataclass, field


class AIProviderError(RuntimeError):
    """Explicit provider failure; never silently masks an unavailable AI backend."""

    def __init__(
        self,
        provider: str,
        message: str,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable


@dataclass(frozen=True)
class AIResponse:
    text: str
    provider: str
    model: str
    fallback_used: bool = False
    fallback_reason: str | None = None
    latency_ms: int = 0


@dataclass(frozen=True)
class OllamaStatus:
    running: bool
    base_url: str
    models: list[str] = field(default_factory=list)
    selected_model_available: bool = False
    error: str | None = None
