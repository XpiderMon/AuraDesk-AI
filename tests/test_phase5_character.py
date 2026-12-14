"""Phase 5 tests: Character Manager, multi-format import, Live2D/VRM fallback, and switching."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app

# Minimal valid 1x1 transparent PNG bytes
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\x0bIDATx\x9cc`\x00\x00\x00"
    b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture()
def char_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)
    with TestClient(app) as client:
        yield client, tmp_path


def test_default_character_created_and_served_via_http(char_client) -> None:
    client, tmp_path = char_client

    resp = client.get("/api/characters")
    assert resp.status_code == 200
    data = resp.json()
    assert data["active_character_id"] == "default"
    assert any(c["id"] == "default" for c in data["characters"])
    assert (tmp_path / "assets" / "characters" / "default" / "character.json").exists()

    asset = client.get("/assets/characters/default/idle.svg")
    assert asset.status_code == 200
    assert "<svg" in asset.text


def test_manual_character_folder_autodiscovery(char_client) -> None:
    client, tmp_path = char_client
    custom_dir = tmp_path / "assets" / "characters" / "custom_character_1"
    custom_dir.mkdir(parents=True)
    (custom_dir / "idle.png").write_bytes(_TINY_PNG)
    (custom_dir / "speaking.png").write_bytes(_TINY_PNG)

    resp = client.get("/api/characters/custom_character_1")
    assert resp.status_code == 200
    char = resp.json()["character"]
    assert char["resolved_format"] == "image"
    assert char["state_urls"]["idle"].endswith("/idle.png")
    assert char["state_urls"]["speaking"].endswith("/speaking.png")
    # Missing listening file gracefully falls back to idle
    assert char["state_urls"]["listening"].endswith("/idle.png")


def test_import_png_sprite_sheet_and_live2d_graceful_fallback(char_client) -> None:
    client, _ = char_client

    # 1. Import PNG character with custom listening/speaking assets
    imp_png = client.post(
        "/api/characters/import",
        data={"name": "Astra", "personality": "Energetic coder", "format_hint": "auto"},
        files={
            "idle_file": ("idle.png", _TINY_PNG, "image/png"),
            "listening_file": ("listen.png", _TINY_PNG, "image/png"),
        },
    )
    assert imp_png.status_code == 200
    astra = imp_png.json()["character"]
    assert astra["id"] == "astra"
    assert astra["resolved_format"] == "image"
    assert astra["fallback_active"] is False

    # 2. Import Sprite Sheet
    imp_sprite = client.post(
        "/api/characters/import",
        data={
            "name": "Pixel Buddy",
            "format_hint": "sprite_sheet",
            "sprite_cols": "6",
            "sprite_rows": "2",
            "sprite_fps": "12",
        },
        files={"idle_file": ("sheet.png", _TINY_PNG, "image/png")},
    )
    assert imp_sprite.status_code == 200
    sprite = imp_sprite.json()["character"]
    assert sprite["resolved_format"] == "sprite_sheet"
    assert sprite["sprite_sheet"] == {"cols": 6, "rows": 2, "fps": 12}

    # 3. Import Live2D model -> must gracefully fall back without crashing
    imp_l2d = client.post(
        "/api/characters/import",
        data={"name": "L2D Model", "format_hint": "live2d"},
        files={"idle_file": ("avatar.model3.json", b'{"Version": 3}', "application/json")},
    )
    assert imp_l2d.status_code == 200
    l2d = imp_l2d.json()["character"]
    assert l2d["resolved_format"] == "live2d"
    assert l2d["fallback_active"] is True
    assert len(l2d["warnings"]) >= 1
    assert l2d["preview_url"] == "/assets/characters/default/idle.svg"

    # 4. Reject unsafe / unsupported extension
    bad = client.post(
        "/api/characters/import",
        data={"name": "Bad"},
        files={"idle_file": ("malware.exe", b"MZ", "application/octet-stream")},
    )
    assert bad.status_code == 422


def test_character_customization_activation_ws_broadcast_and_delete(char_client) -> None:
    client, _ = char_client

    imp = client.post(
        "/api/characters/import",
        data={"name": "Orion", "personality": "Calm navigator"},
        files={"idle_file": ("orion.png", _TINY_PNG, "image/png")},
    )
    assert imp.status_code == 200
    char_id = imp.json()["character"]["id"]

    # Update scale, position, transparency, and upload speaking animation
    upd = client.put(
        f"/api/characters/{char_id}",
        json={"scale": 1.4, "position_x": 70.0, "position_y": 65.0, "background_transparent": False},
    )
    assert upd.status_code == 200
    assert upd.json()["character"]["scale"] == 1.4

    up_spk = client.post(
        f"/api/characters/{char_id}/upload/speaking",
        files={"file": ("talk.gif", b"GIF89a", "image/gif")},
    )
    assert up_spk.status_code == 200
    assert up_spk.json()["character"]["state_urls"]["speaking"].endswith("/speaking.gif")

    # Activate and check WS broadcast + identity sync
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state_sync"
        act = client.post(f"/api/characters/{char_id}/activate", json={"sync_identity": True})
        assert act.status_code == 200
        assert act.json()["active_character_id"] == char_id

        events = [ws.receive_json(), ws.receive_json()]
        types = {e["type"] for e in events}
        assert "identity_updated" in types
        assert "character_changed" in types

    assert client.get("/api/identity").json()["profile"]["character_name"] == "Orion"

    # Default cannot be deleted
    assert client.delete("/api/characters/default").status_code == 400

    # Deleting active character reverts safely to default
    del_resp = client.delete(f"/api/characters/{char_id}")
    assert del_resp.status_code == 200
    assert client.get("/api/characters/active").json()["active_character_id"] == "default"


def test_lip_sync_frames_discovered_in_character_manifest(char_client) -> None:
    client, tmp_path = char_client
    cdir = tmp_path / "assets" / "characters" / "lip_test"
    cdir.mkdir(parents=True)
    (cdir / "idle.png").write_bytes(_TINY_PNG)
    (cdir / "speaking.png").write_bytes(_TINY_PNG)
    (cdir / "speaking_closed.png").write_bytes(_TINY_PNG)
    (cdir / "speaking_mid.png").write_bytes(_TINY_PNG)

    res = client.get("/api/characters/lip_test")
    assert res.status_code == 200
    lip = res.json()["character"]["lip_sync_urls"]
    assert lip["closed"].endswith("/speaking_closed.png")
    assert lip["mid"].endswith("/speaking_mid.png")
    assert lip["open"].endswith("/speaking.png")


def test_emotion_frames_discovered_and_ws_emotion_broadcast(char_client) -> None:
    client, tmp_path = char_client
    cdir = tmp_path / "assets" / "characters" / "emo_test"
    cdir.mkdir(parents=True)
    (cdir / "idle.png").write_bytes(_TINY_PNG)
    (cdir / "laughing.png").write_bytes(_TINY_PNG)
    (cdir / "happy.png").write_bytes(_TINY_PNG)

    res = client.get("/api/characters/emo_test")
    assert res.status_code == 200
    emos = res.json()["character"]["emotion_urls"]
    assert emos["laughing"].endswith("/laughing.png")
    assert emos["happy"].endswith("/happy.png")

    with client.websocket_connect("/ws") as ws:
        sync = ws.receive_json()
        assert sync["type"] == "state_sync"
        ws.send_json({"type": "set_emotion", "emotion": "laughing"})
        ev = ws.receive_json()
        assert ev["type"] == "emotion_changed"
        assert ev["data"]["emotion"] == "laughing"
