"""Phase 6 tests: Wallpaper Engine assets, security isolation, serving, and WS reconnection."""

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


@pytest.fixture()
def wp_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)
    with TestClient(app) as client:
        yield app, client, tmp_path


def test_wallpaper_project_json_and_http_serving(wp_client) -> None:
    _, client, _ = wp_client

    manifest_path = Path(__file__).resolve().parents[1] / "wallpaper" / "project.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["file"] == "index.html"
    assert manifest["type"] == "web"
    props = manifest["general"]["properties"]
    assert props["backend_url"]["value"] == "http://127.0.0.1:8765"
    assert "show_chat_overlay" in props
    assert "show_status_badge" in props

    html_resp = client.get("/wallpaper/")
    assert html_resp.status_code == 200
    assert "characterAnchor" in html_resp.text
    assert "chatOverlay" in html_resp.text
    assert "vfxCanvas" in html_resp.text
    assert "speechCaption" in html_resp.text

    css_resp = client.get("/wallpaper/style.css")
    assert css_resp.status_code == 200
    assert "character-frame" in css_resp.text
    assert "pos-top-right" in css_resp.text

    js_resp = client.get("/wallpaper/app.js")
    assert js_resp.status_code == 200
    js_text = js_resp.text
    assert "wallpaperPropertyListener" in js_text
    assert "setPaused" in js_text
    assert "connectWebSocket" in js_text
    assert "reconnectDelayMs" in js_text
    assert "startVfxLoop" in js_text
    assert "startSpeechSync" in js_text
    assert "updateLipSyncFrame" in js_text


def test_wallpaper_frontend_contains_no_secrets_or_direct_ai_calls() -> None:
    wp_dir = Path(__file__).resolve().parents[1] / "wallpaper"
    combined = "\n".join(
        p.read_text(encoding="utf-8")
        for p in wp_dir.iterdir()
        if p.is_file()
    ).lower()

    for forbidden in ("openrouter.ai", "sk-or-", ".secrets.json", "api_key", "sqlite"):
        assert forbidden not in combined


def test_wallpaper_websocket_reconnection_and_live_broadcasts(wp_client) -> None:
    app, client, _ = wp_client

    def ollama_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "Wallpaper chat sync reply!"}})

    router = HybridAIRouter(
        ollama_client=OllamaClient(transport=httpx.MockTransport(ollama_ok)),
        openrouter_client=OpenRouterClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    app.state.container.ai_router = router
    app.state.container.chat_service._router = router

    # Initial connection -> disconnect (simulating backend/wallpaper restart)
    with client.websocket_connect("/ws") as ws1:
        sync1 = ws1.receive_json()
        assert sync1["type"] == "state_sync"
        assert sync1["data"]["active_character_id"] == "default"

    # Reconnect and verify live broadcasts arrive cleanly
    with client.websocket_connect("/ws") as ws2:
        sync2 = ws2.receive_json()
        assert sync2["type"] == "state_sync"

        # Settings update broadcast (position, opacity, vfx, visibility)
        client.put(
            "/api/settings",
            json={
                "wallpaper": {
                    "show_chat_overlay": False,
                    "chat_position": "top-right",
                    "chat_opacity": 0.65,
                    "vfx_enabled": True,
                    "fps_limit": 24,
                }
            },
        )
        ev_settings = ws2.receive_json()
        assert ev_settings["type"] == "settings_updated"
        assert ev_settings["data"]["wallpaper"]["show_chat_overlay"] is False
        assert ev_settings["data"]["wallpaper"]["chat_position"] == "top-right"
        assert ev_settings["data"]["wallpaper"]["chat_opacity"] == 0.65
        assert ev_settings["data"]["wallpaper"]["vfx_enabled"] is True
        assert ev_settings["data"]["wallpaper"]["fps_limit"] == 24

        # Chat reply broadcast
        chat_resp = client.post("/api/chat", json={"message": "Hello wallpaper"})
        assert chat_resp.status_code == 200

        received_types = []
        for _ in range(3):
            ev = ws2.receive_json()
            received_types.append(ev["type"])
        assert "state_changed" in received_types
        assert "chat_reply" in received_types
