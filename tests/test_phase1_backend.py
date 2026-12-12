"""Phase 1 tests: project config, localhost security, identity hot-reload, secrets, and WebSocket hub."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.config.identity import parse_identity_text
from backend.main import create_app


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create a FastAPI app rooted in a temporary directory for isolated testing."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path)
    with TestClient(app) as client:
        yield app, client, tmp_path


def test_health_and_status_endpoints(isolated_app) -> None:
    _, client, tmp_path = isolated_app

    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    health = health_resp.json()
    assert health["status"] == "ok"
    assert health["companion_state"] == "idle"
    assert health["ws_clients"] == 0

    status_resp = client.get("/api/status")
    assert status_resp.status_code == 200
    status = status_resp.json()
    assert status["server"]["host"] == "127.0.0.1"
    assert status["ai"]["secrets"]["openrouter_configured"] is False
    assert (tmp_path / "config" / "settings.json").exists()
    assert (tmp_path / "config" / "identity.txt").exists()
    assert (tmp_path / "assets" / "characters" / "default").is_dir()


def test_settings_update_and_localhost_enforcement(isolated_app) -> None:
    _, client, tmp_path = isolated_app

    # Valid partial update
    resp = client.put(
        "/api/settings",
        json={"ai": {"mode": "local", "temperature": 0.4}, "wallpaper": {"fps_limit": 24}},
    )
    assert resp.status_code == 200
    data = resp.json()["settings"]
    assert data["ai"]["mode"] == "local"
    assert data["ai"]["temperature"] == 0.4
    assert data["wallpaper"]["fps_limit"] == 24

    # Verify persisted to disk
    persisted = json.loads((tmp_path / "config" / "settings.json").read_text(encoding="utf-8"))
    assert persisted["ai"]["mode"] == "local"

    # Reject non-localhost server host
    bad_resp = client.put("/api/settings", json={"server": {"host": "0.0.0.0"}})
    assert bad_resp.status_code == 422


def test_identity_parsing_and_hot_reload_without_restart(isolated_app) -> None:
    _, client, tmp_path = isolated_app

    custom_identity = """# Custom Test Identity
[Character Name]
Nova

[Personality]
Curious and analytical.

[Speaking Style]
Direct and clear.

[Behavior]
- Stay helpful.

[Introduction]
Hi, I am Nova.

[Favorite Topics]
Physics and code.

[User Relationship]
Coding partner.

[Custom Instructions]
Keep answers brief.
"""
    # Update via API
    put_resp = client.put("/api/identity", json={"raw_text": custom_identity})
    assert put_resp.status_code == 200
    profile = put_resp.json()["profile"]
    assert profile["character_name"] == "Nova"
    assert "Your name is Nova." in put_resp.json()["system_prompt_preview"]

    # Edit identity.txt directly on disk and confirm automatic reload without restart
    identity_file = tmp_path / "config" / "identity.txt"
    updated_disk = custom_identity.replace("Nova", "Echo")
    # Ensure mtime advances reliably across filesystems
    time.sleep(0.02)
    identity_file.write_text(updated_disk, encoding="utf-8")
    os.utime(identity_file, (time.time() + 1, time.time() + 1))

    get_resp = client.get("/api/identity")
    assert get_resp.status_code == 200
    assert get_resp.json()["profile"]["character_name"] == "Echo"

    # Explicit reload endpoint also works
    reload_resp = client.post("/api/identity/reload")
    assert reload_resp.status_code == 200
    assert reload_resp.json()["reloaded"] is True
    assert reload_resp.json()["profile"]["character_name"] == "Echo"


def test_secrets_are_never_exposed_in_api_responses(isolated_app) -> None:
    _, client, tmp_path = isolated_app
    raw_secret = "sk-or-v1-supersecretkeyvalue9876"

    save_resp = client.post("/api/secrets/openrouter", json={"api_key": raw_secret})
    assert save_resp.status_code == 200
    body = save_resp.json()
    assert body["saved"] is True
    assert body["secrets"]["openrouter_configured"] is True
    assert raw_secret not in json.dumps(body)

    # Check settings & status endpoints never expose raw secret
    settings_json = json.dumps(client.get("/api/settings").json())
    status_json = json.dumps(client.get("/api/status").json())
    assert raw_secret not in settings_json
    assert raw_secret not in status_json

    # Settings file itself must not contain the secret
    settings_disk = (tmp_path / "config" / "settings.json").read_text(encoding="utf-8")
    assert raw_secret not in settings_disk

    # Delete secret
    del_resp = client.delete("/api/secrets/openrouter")
    assert del_resp.status_code == 200
    assert del_resp.json()["secrets"]["openrouter_configured"] is False


def test_websocket_sync_ping_and_state_broadcast(isolated_app) -> None:
    _, client, _ = isolated_app

    with client.websocket_connect("/ws") as ws1, client.websocket_connect("/ws") as ws2:
        sync1 = ws1.receive_json()
        sync2 = ws2.receive_json()
        assert sync1["type"] == "state_sync"
        assert sync1["data"]["companion_state"] == "idle"
        assert sync2["type"] == "state_sync"

        ws1.send_json({"type": "ping"})
        pong = ws1.receive_json()
        assert pong["type"] == "pong"
        assert pong["data"]["companion_state"] == "idle"

        # State change from ws1 should broadcast to both ws1 and ws2
        ws1.send_json({"type": "set_state", "state": "listening", "message": "PTT active"})
        ev1 = ws1.receive_json()
        ev2 = ws2.receive_json()
        assert ev1["type"] == "state_changed"
        assert ev1["data"]["companion_state"] == "listening"
        assert ev2["type"] == "state_changed"
        assert ev2["data"]["status_message"] == "PTT active"

        # Invalid state returns structured error
        ws1.send_json({"type": "set_state", "state": "nonexistent"})
        err = ws1.receive_json()
        assert err["type"] == "error"


def test_logs_endpoint_returns_recent_entries(isolated_app) -> None:
    _, client, _ = isolated_app
    client.post("/api/identity/reload")
    resp = client.get("/api/logs?limit=20")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] >= 1
    assert any("hot-reloaded" in entry["message"].lower() for entry in data["entries"])


def test_parse_identity_fallback_name() -> None:
    profile = parse_identity_text("[Personality]\nFriendly")
    assert profile.character_name == "Companion"
    assert profile.personality == "Friendly"


def test_secrets_env_fallback_is_also_masked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env_secret = "sk-or-v1-env-fallback-secret-1234"
    monkeypatch.setenv("OPENROUTER_API_KEY", env_secret)
    app = create_app(base_dir=tmp_path)
    with TestClient(app) as client:
        resp = client.get("/api/status")
        assert resp.status_code == 200
        secrets_info = resp.json()["ai"]["secrets"]
        assert secrets_info["openrouter_configured"] is True
        assert secrets_info["openrouter_source"] == "environment"
        assert env_secret not in json.dumps(resp.json())
