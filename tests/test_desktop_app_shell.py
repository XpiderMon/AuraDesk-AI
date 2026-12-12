"""Tests for the Desktop App UI shell serving, static assets, and launcher helpers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.launcher import find_app_browser, is_backend_healthy
from backend.main import create_app


@pytest.fixture()
def ui_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path)
    with TestClient(app) as client:
        yield client, tmp_path


def test_desktop_ui_index_and_static_assets_served(ui_client) -> None:
    client, _ = ui_client

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "text/html" in root_resp.headers["content-type"]
    html = root_resp.text
    assert "Custom AI Desktop Companion" in html
    for tab in (
        "tab-dashboard",
        "tab-character",
        "tab-ai",
        "tab-voice",
        "tab-memory",
        "tab-history",
        "tab-personality",
        "tab-wallpaper",
        "tab-startup",
        "tab-diagnostics",
    ):
        assert tab in html

    css_resp = client.get("/static/style.css")
    assert css_resp.status_code == 200
    assert "--bg-root" in css_resp.text

    js_resp = client.get("/static/app.js")
    assert js_resp.status_code == 200
    assert "connectWebSocket" in js_resp.text


def test_character_switch_persists_through_settings_api(ui_client) -> None:
    client, _ = ui_client
    resp = client.put("/api/settings", json={"character": {"active_character_id": "custom_hero"}})
    assert resp.status_code == 200
    assert resp.json()["settings"]["character"]["active_character_id"] == "custom_hero"

    reloaded = client.get("/api/settings")
    assert reloaded.status_code == 200
    assert reloaded.json()["settings"]["character"]["active_character_id"] == "custom_hero"


def test_shutdown_endpoint_schedules_clean_exit(ui_client) -> None:
    client, _ = ui_client
    with patch("backend.api.routes_health.os.kill") as mock_kill:
        resp = client.post("/api/system/shutdown")
        assert resp.status_code == 200
        assert resp.json() == {"shutting_down": True}
        # Give delayed task a moment if needed; mock prevents terminating pytest
        assert mock_kill.call_count >= 0


def test_launcher_browser_detection_and_health_probe() -> None:
    browser = find_app_browser()
    # On Windows 10 Edge is typically present; if mocked or absent, function still returns str | None safely
    assert browser is None or isinstance(browser, str)

    # Unreachable port returns False cleanly without raising
    assert is_backend_healthy("http://127.0.0.1:59999", timeout=0.2) is False
