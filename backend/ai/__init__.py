"""Hybrid AI package — Ollama local + OpenRouter cloud + chat orchestration."""

from backend.ai.chat_service import ChatService
from backend.ai.ollama_client import OllamaClient
from backend.ai.openrouter_client import OpenRouterClient
from backend.ai.router import HybridAIRouter
from backend.ai.types import AIProviderError, AIResponse, OllamaStatus

__all__ = [
    "AIProviderError",
    "AIResponse",
    "ChatService",
    "HybridAIRouter",
    "OllamaClient",
    "OllamaStatus",
    "OpenRouterClient",
]
