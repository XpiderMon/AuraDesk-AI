"""Phase 3 tests: Ollama local AI, OpenRouter cloud AI, fallback, errors, and chat pipeline."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.ai.ollama_client import OllamaClient
from backend.ai.openrouter_client import OpenRouterClient
from backend.ai.router import HybridAIRouter
from backend.main import create_app


def _make_app_with_transports(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    ollama_handler,
    openrouter_handler,
):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path)
    router = HybridAIRouter(
        ollama_client=OllamaClient(transport=httpx.MockTransport(ollama_handler)),
        openrouter_client=OpenRouterClient(transport=httpx.MockTransport(openrouter_handler)),
    )
    app.state.container.ai_router = router
    app.state.container.chat_service._router = router
    return app


def test_ollama_status_and_unavailable_detection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ollama_ok(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={"models": [{"name": "llama3.2:1b"}, {"name": "llama3.2:3b"}, {"name": "qwen2.5:3b"}]},
            )
        return httpx.Response(404)

    def openrouter_unused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    app = _make_app_with_transports(tmp_path, monkeypatch, ollama_ok, openrouter_unused)
    with TestClient(app) as client:
        resp = client.get("/api/ai/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ollama"]["running"] is True
        assert "llama3.2:3b" in data["ollama"]["models"]
        assert data["ollama"]["selected_model_available"] is True

    # Now simulate Ollama offline
    def ollama_down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    app_down = _make_app_with_transports(tmp_path / "down", monkeypatch, ollama_down, openrouter_unused)
    with TestClient(app_down) as client:
        resp = client.get("/api/ai/ollama/models")
        assert resp.status_code == 200
        data = resp.json()
        assert data["running"] is False
        assert "not running" in data["error"].lower()


def test_provider_switching_and_identity_memory_injection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_payloads: list[dict] = []

    def ollama_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append({"provider": "ollama", "body": body})
        return httpx.Response(200, json={"message": {"content": "Local Ollama answer!"}})

    def openrouter_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append({"provider": "openrouter", "body": body})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Cloud OpenRouter answer!"}}]},
        )

    app = _make_app_with_transports(tmp_path, monkeypatch, ollama_handler, openrouter_handler)
    with TestClient(app) as client:
        # Customize identity & save a memory
        client.put("/api/identity", json={"raw_text": "[Character Name]\nZephyr\n\n[Personality]\nHelpful."})
        client.post("/api/memories", json={"content": "User builds Python desktop apps", "category": "project"})
        client.post("/api/secrets/openrouter", json={"api_key": "sk-or-v1-testkey123456"})

        # 1. Local mode + Banglish language instruction check
        client.put("/api/settings", json={"ai": {"mode": "local"}, "voice": {"language": "banglish"}})
        r_local = client.post("/api/chat", json={"message": "What Python app am I building?"})
        assert r_local.status_code == 200
        d_local = r_local.json()
        assert d_local["provider"] == "ollama"
        assert d_local["fallback_used"] is False
        assert d_local["reply"] == "Local Ollama answer!"
        assert d_local["retrieved_memories_count"] >= 1

        # Verify identity + Banglish rule + retrieved memory were injected into system prompt
        sys_msg = captured_payloads[-1]["body"]["messages"][0]["content"]
        assert "Your name is Zephyr." in sys_msg
        assert "Banglish" in sys_msg
        assert "User builds Python desktop apps" in sys_msg
        assert captured_payloads[-1]["body"]["keep_alive"] == "30m"
        assert captured_payloads[-1]["body"]["options"]["num_ctx"] == 1536

        # 2. Switch to Cloud mode + Girlfriend / Funny persona check
        client.put(
            "/api/settings",
            json={
                "ai": {
                    "mode": "cloud",
                    "relationship_mode": "girlfriend",
                    "humor_style": "funny",
                    "clean_language_filter": True,
                }
            },
        )
        r_cloud = client.post(
            "/api/chat",
            json={"message": "Say hi from cloud", "conversation_id": d_local["conversation_id"]},
        )
        assert r_cloud.status_code == 200
        d_cloud = r_cloud.json()
        assert d_cloud["provider"] == "openrouter"
        assert d_cloud["fallback_used"] is False
        assert d_cloud["reply"] == "Cloud OpenRouter answer!"
        gf_sys = captured_payloads[-1]["body"]["messages"][0]["content"]
        assert "girlfriend" in gf_sys.lower()
        assert "pg-13" in gf_sys.lower()


def test_auto_mode_fallback_and_strict_no_fake_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ollama_down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    def openrouter_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Answered via cloud fallback."}}]},
        )

    app = _make_app_with_transports(tmp_path, monkeypatch, ollama_down, openrouter_ok)
    with TestClient(app) as client:
        # In auto mode WITHOUT cloud key -> must fail honestly (HTTP 503), never pretend it worked
        r_fail = client.post("/api/chat", json={"message": "Hello"})
        assert r_fail.status_code == 503
        assert "not configured" in r_fail.json()["detail"].lower()

        # In local-only mode WITH cloud key -> must still fail honestly without using cloud
        client.post("/api/secrets/openrouter", json={"api_key": "sk-or-v1-testkey123456"})
        client.put("/api/settings", json={"ai": {"mode": "local"}})
        r_local_fail = client.post("/api/chat", json={"message": "Hello"})
        assert r_local_fail.status_code == 503

        # In auto mode WITH cloud key -> falls back cleanly and reports fallback_used=True
        client.put("/api/settings", json={"ai": {"mode": "auto"}})
        r_fb = client.post("/api/chat", json={"message": "Hello"})
        assert r_fb.status_code == 200
        data = r_fb.json()
        assert data["provider"] == "openrouter"
        assert data["fallback_used"] is True
        assert "ollama" in data["fallback_reason"].lower()


def test_openrouter_rate_limit_and_auth_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ollama_unused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    def openrouter_429(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Rate limit reached"}})

    app_429 = _make_app_with_transports(tmp_path / "rl", monkeypatch, ollama_unused, openrouter_429)
    with TestClient(app_429) as client:
        client.post("/api/secrets/openrouter", json={"api_key": "sk-or-v1-testkey123456"})
        client.put("/api/settings", json={"ai": {"mode": "cloud"}})
        resp = client.post("/api/chat", json={"message": "Test rate limit"})
        assert resp.status_code == 429
        assert "rate limit" in resp.json()["detail"].lower()

    def openrouter_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "Unauthorized"}})

    app_401 = _make_app_with_transports(tmp_path / "auth", monkeypatch, ollama_unused, openrouter_401)
    with TestClient(app_401) as client:
        client.post("/api/secrets/openrouter", json={"api_key": "sk-or-v1-badkey123456"})
        client.put("/api/settings", json={"ai": {"mode": "cloud"}})
        test_res = client.get("/api/ai/openrouter/test")
        assert test_res.status_code == 200
        assert test_res.json()["valid"] is False
        resp = client.post("/api/chat", json={"message": "Test auth"})
        assert resp.status_code == 502
        assert "authentication" in resp.json()["detail"].lower()


def test_chat_handles_manual_memory_commands_without_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def should_not_be_called(request: httpx.Request) -> httpx.Response:
        raise AssertionError("LLM should not be called for manual memory commands")

    app = _make_app_with_transports(tmp_path, monkeypatch, should_not_be_called, should_not_be_called)
    with TestClient(app) as client:
        resp = client.post("/api/chat", json={"message": "Remember this: My keyboard shortcut is F8"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["provider"] == "memory_system"
        assert "Remembered" in data["reply"]

        recall = client.post("/api/chat", json={"message": "What do you remember about me?"})
        assert recall.status_code == 200
        assert "F8" in recall.json()["reply"]


def test_ollama_thinking_model_empty_content_retries_without_thinking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_payloads: list[dict] = []

    def ollama_thinking_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:1.7b"}]})
        body = json.loads(request.content.decode("utf-8"))
        seen_payloads.append(body)
        if len(seen_payloads) == 1:
            return httpx.Response(
                200,
                json={"message": {"content": "", "thinking": "Thinking too long..."}},
            )
        assert body.get("think") is False
        return httpx.Response(
            200,
            json={"message": {"content": "<think>internal</think>Doing great!"}},
        )

    def openrouter_unused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    app = _make_app_with_transports(tmp_path, monkeypatch, ollama_thinking_handler, openrouter_unused)
    with TestClient(app) as client:
        client.put("/api/settings", json={"ai": {"mode": "local", "ollama": {"model": "qwen3:1.7b"}}})
        res = client.post("/api/chat", json={"message": "how have you been"})
        assert res.status_code == 200
        assert res.json()["reply"] == "Doing great!"
        assert len(seen_payloads) == 2
