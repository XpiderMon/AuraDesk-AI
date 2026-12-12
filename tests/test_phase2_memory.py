"""Phase 2 tests: SQLite persistence, auto/manual memory, safety guard, retrieval, and conversations."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture()
def app_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path)
    with TestClient(app) as client:
        yield client, tmp_path


def test_memory_database_created_and_survives_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    # First run: create memory & conversation
    app1 = create_app(base_dir=tmp_path)
    with TestClient(app1) as c1:
        assert (tmp_path / "data" / "companion.db").exists()
        mem_resp = c1.post(
            "/api/memories",
            json={"content": "User runs Windows 10 with 8 GB RAM", "category": "fact", "importance": 5},
        )
        assert mem_resp.status_code == 200

        conv_resp = c1.post("/api/conversations", json={"title": "Hardware Chat"})
        assert conv_resp.status_code == 200
        conv_id = conv_resp.json()["conversation"]["id"]
        msg_resp = c1.post(
            f"/api/conversations/{conv_id}/messages",
            json={"role": "user", "content": "Remember my specs across restarts."},
        )
        assert msg_resp.status_code == 200

    # Second run (simulating app/Windows restart + switching AI mode/model)
    app2 = create_app(base_dir=tmp_path)
    with TestClient(app2) as c2:
        c2.put("/api/settings", json={"ai": {"mode": "cloud"}})
        mems = c2.get("/api/memories").json()["memories"]
        assert len(mems) == 1
        assert "Windows 10" in mems[0]["content"]

        convs = c2.get("/api/conversations").json()["conversations"]
        assert len(convs) == 1
        assert convs[0]["title"] == "Hardware Chat"
        loaded = c2.get(f"/api/conversations/{convs[0]['id']}").json()["conversation"]
        assert len(loaded["messages"]) == 1


def test_memory_crud_search_export_and_clear_confirmation(app_client) -> None:
    client, _ = app_client

    m1 = client.post("/api/memories", json={"content": "I prefer dark mode UI", "category": "preference"}).json()["memory"]
    m2 = client.post("/api/memories", json={"content": "Always respond concisely", "category": "instruction", "importance": 5}).json()["memory"]

    # Search
    pref_list = client.get("/api/memories?category=preference").json()["memories"]
    assert len(pref_list) == 1
    assert pref_list[0]["id"] == m1["id"]

    # Edit
    upd = client.put(
        f"/api/memories/{m1['id']}",
        json={"content": "I strongly prefer dark futuristic UI", "importance": 5},
    )
    assert upd.status_code == 200
    assert "futuristic" in upd.json()["memory"]["content"]

    # Export
    exp = client.get("/api/memories/export")
    assert exp.status_code == 200
    assert exp.json()["count"] == 2

    # Delete single
    del_resp = client.delete(f"/api/memories/{m2['id']}")
    assert del_resp.status_code == 200
    assert client.get("/api/memories").json()["count"] == 1

    # Clear requires confirm=true
    bad_clear = client.post("/api/memories/clear", json={"confirm": False})
    assert bad_clear.status_code == 400
    good_clear = client.post("/api/memories/clear", json={"confirm": True})
    assert good_clear.status_code == 200
    assert good_clear.json()["deleted_count"] == 1


def test_sensitive_information_is_blocked_from_memory(app_client) -> None:
    client, _ = app_client

    for bad_text in (
        "My OpenRouter key is sk-or-v1-abc123def456ghi789",
        "My password is superSecretPassword123",
        "API key: ghp_1234567890abcdefghijklmnop",
    ):
        resp = client.post("/api/memories", json={"content": bad_text})
        assert resp.status_code == 422

    # Also verify auto-extraction during conversation skips sensitive text and trivial chatter
    conv_id = client.post("/api/conversations", json={}).json()["conversation"]["id"]
    client.post(f"/api/conversations/{conv_id}/messages", json={"role": "user", "content": "hello"})
    client.post(f"/api/conversations/{conv_id}/messages", json={"role": "user", "content": "thanks!"})
    client.post(
        f"/api/conversations/{conv_id}/messages",
        json={"role": "user", "content": "I prefer tea, and my password is secret999."},
    )
    mems = client.get("/api/memories").json()["memories"]
    assert len(mems) == 0


def test_auto_extraction_manual_commands_and_relevant_retrieval(app_client) -> None:
    client, _ = app_client

    # Manual remember
    r1 = client.post("/api/memories/command", json={"text": "Remember this: I am building a desktop AI companion in Python."})
    assert r1.status_code == 200
    assert r1.json()["matched"] is True
    assert r1.json()["action"] == "remember"

    # Populate several unrelated memories
    for topic in (
        "My favorite color is cyan",
        "I enjoy cycling on weekends",
        "I prefer green tea in the morning",
        "My cat is named Pixel",
        "I dislike loud background music",
    ):
        client.post("/api/memories", json={"content": topic, "category": "fact"})

    # Recall command
    recall = client.post("/api/memories/command", json={"text": "What do you remember about me?"})
    assert recall.status_code == 200
    assert recall.json()["action"] == "recall"
    assert len(recall.json()["memories"]) == 6

    # Relevance retrieval should return a small relevant subset (limit=2), not all 6
    ret = client.post("/api/memories/retrieve", json={"query": "Tell me about my Python AI project", "limit": 2})
    assert ret.status_code == 200
    items = ret.json()["memories"]
    assert 1 <= len(items) <= 2
    assert any("Python" in m["content"] for m in items)

    # Auto-extraction via conversation message
    conv_id = client.post("/api/conversations", json={}).json()["conversation"]["id"]
    msg_res = client.post(
        f"/api/conversations/{conv_id}/messages",
        json={"role": "user", "content": "I prefer fast local models because my PC has 8 GB RAM."},
    )
    assert msg_res.status_code == 200
    assert len(msg_res.json()["auto_saved_memories"]) >= 1

    # Manual forget
    fgt = client.post("/api/memories/command", json={"text": "Forget this: Pixel"})
    assert fgt.status_code == 200
    assert fgt.json()["action"] == "forget"
    assert len(fgt.json()["memories"]) == 1
    remaining = client.get("/api/memories?q=Pixel").json()["memories"]
    assert remaining == []


def test_conversation_search_rename_and_delete(app_client) -> None:
    client, _ = app_client

    c1 = client.post("/api/conversations", json={}).json()["conversation"]
    c2 = client.post("/api/conversations", json={"title": "Music Ideas"}).json()["conversation"]

    client.post(
        f"/api/conversations/{c1['id']}/messages",
        json={"role": "user", "content": "Help me optimize Faster-Whisper for CPU", "extract_memory": False},
    )
    client.post(
        f"/api/conversations/{c1['id']}/messages",
        json={"role": "assistant", "content": "Use tiny with int8 quantization.", "provider": "ollama", "model": "llama3.2:3b"},
    )

    # Search by message text
    found = client.get("/api/conversations?q=Faster-Whisper").json()["conversations"]
    assert len(found) == 1
    assert found[0]["id"] == c1["id"]
    # Auto-titled from first user message
    assert "Faster-Whisper" in found[0]["title"]

    # Rename
    ren = client.put(f"/api/conversations/{c2['id']}", json={"title": "Renamed Thread"})
    assert ren.status_code == 200
    assert ren.json()["conversation"]["title"] == "Renamed Thread"

    # Delete
    assert client.delete(f"/api/conversations/{c1['id']}").status_code == 200
    assert client.get(f"/api/conversations/{c1['id']}").status_code == 404
