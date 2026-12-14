"""Phase 8-9 tests: diagnostics report, STT unload optimization, startup manager, and .bat scripts."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.startup import StartupManager


def test_diagnostics_report_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)
    # Create minimal wallpaper files inside isolated root for diagnostics check
    wp = tmp_path / "wallpaper"
    wp.mkdir(exist_ok=True)
    (wp / "index.html").write_text("<html></html>", encoding="utf-8")
    (wp / "project.json").write_text('{"file": "index.html", "type": "web"}', encoding="utf-8")

    with TestClient(app) as client:
        resp = client.get("/api/diagnostics/report")
        assert resp.status_code == 200
        data = resp.json()
        assert data["overall_ok"] is True
        checks = data["checks"]
        assert checks["python"]["ok"] is True
        assert checks["config"]["ok"] is True
        assert checks["sqlite"]["ok"] is True
        assert checks["character"]["ok"] is True
        assert checks["wallpaper"]["ok"] is True


def test_disabling_voice_unloads_stt_model_to_save_ram(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)
    unloaded = {"called": False}

    def track_unload():
        unloaded["called"] = True

    app.state.container.voice_service.stt.unload = track_unload  # type: ignore[method-assign]

    with TestClient(app) as client:
        resp = client.put("/api/settings", json={"voice": {"enabled": False}})
        assert resp.status_code == 200
        assert unloaded["called"] is True


def test_startup_manager_isolated_enable_and_disable(tmp_path: Path) -> None:
    base_dir = tmp_path / "app"
    base_dir.mkdir()
    startup_dir = tmp_path / "Startup"

    mgr = StartupManager(base_dir=base_dir, startup_dir=startup_dir)
    assert mgr.is_enabled() is False

    mgr.set_enabled(True)
    assert mgr.is_enabled() is True
    assert mgr.target_file.exists()
    content = mgr.target_file.read_text(encoding="utf-8")
    assert "backend.launcher --no-window" in content

    mgr.set_enabled(False)
    assert mgr.is_enabled() is False
    assert not mgr.target_file.exists()


def test_windows_batch_scripts_and_readme_present() -> None:
    root = Path(__file__).resolve().parents[1]
    for fname in (
        "setup.bat",
        "run.bat",
        "stop.bat",
        "update.bat",
        "diagnostics.bat",
        "uninstall.bat",
        "Launch Companion.bat",
        "Stop Companion.bat",
        "README.md",
    ):
        path = root / fname
        assert path.is_file(), f"Missing expected root file: {fname}"
        assert path.stat().st_size > 20

    setup_text = (root / "setup.bat").read_text(encoding="utf-8")
    assert "python -m venv .venv" in setup_text
    assert "requirements.txt" in setup_text
    assert "backend.diagnostics" in setup_text

    uninstall_text = (root / "uninstall.bat").read_text(encoding="utf-8")
    assert ".venv" in uninstall_text
    assert "--remove-data" in uninstall_text

    diag_text = (root / "diagnostics.bat").read_text(encoding="utf-8")
    assert "backend.diagnostics" in diag_text


def test_uninstall_endpoint_requires_confirm_and_cleans_startup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)

    with TestClient(app) as client:
        denied = client.post("/api/system/uninstall", json={"confirm": False})
        assert denied.status_code == 400

        res = client.post(
            "/api/system/uninstall",
            json={"confirm": True, "remove_user_data": False, "launch_uninstaller": False},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["uninstalling"] is True
        assert data["startup_removed"] is True
        assert data["uninstaller_launched"] is False
