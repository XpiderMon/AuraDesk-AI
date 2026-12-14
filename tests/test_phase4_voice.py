"""Phase 4 tests: Voice devices, PTT flow, Faster-Whisper STT interface, TTS, VAD, and hotkeys."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from backend.ai.ollama_client import OllamaClient
from backend.ai.openrouter_client import OpenRouterClient
from backend.ai.router import HybridAIRouter
from backend.ai.emotion import detect_emotion, prepare_speech_text
from backend.main import create_app
from backend.voice.audio_io import decode_audio_bytes, detect_speech_rms
from backend.voice.hotkeys import HotkeyManager, normalize_key_name
from backend.voice.tts import clean_text_for_speech, compute_speech_envelope
from backend.voice.types import TranscriptionResult, VoiceError


def test_voice_devices_and_status_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)
    with TestClient(app) as client:
        st = client.get("/api/voice/status")
        assert st.status_code == 200
        assert st.json()["push_to_talk_key"] == "F8"
        assert st.json()["stop_speaking_key"] == "F9"

        dev = client.get("/api/voice/devices")
        assert dev.status_code == 200
        body = dev.json()
        assert "inputs" in body and "outputs" in body and "voices" in body


def test_vad_rms_detection_and_wav_decoding() -> None:
    silence = np.zeros(16000, dtype=np.float32)
    assert detect_speech_rms(silence) is False

    # 1 second 440Hz tone at 0.2 amplitude
    t = np.linspace(0, 1.0, 16000, endpoint=False, dtype=np.float32)
    tone = 0.2 * np.sin(2 * np.pi * 440 * t).astype(np.float32)
    assert detect_speech_rms(tone) is True

    buf = io.BytesIO()
    sf.write(buf, tone, 16000, format="WAV")
    decoded, sr = decode_audio_bytes(buf.getvalue())
    assert sr == 16000
    assert decoded.shape[0] == 16000


def test_microphone_permission_error_is_reported_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)

    def raise_perm_denied(input_device=None):
        raise VoiceError("Microphone permission denied. Check Windows Settings -> Privacy -> Microphone.")

    app.state.container.voice_service.recorder.start = raise_perm_denied  # type: ignore[method-assign]

    with TestClient(app) as client:
        resp = client.post("/api/voice/ptt/start")
        assert resp.status_code == 503
        assert "permission denied" in resp.json()["detail"].lower()
        assert client.get("/api/health").json()["companion_state"] == "error"


def test_ptt_end_to_end_pipeline_with_ws_events_and_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)

    def ollama_ok(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "Voice reply from local AI."}})

    router = HybridAIRouter(
        ollama_client=OllamaClient(transport=httpx.MockTransport(ollama_ok)),
        openrouter_client=OpenRouterClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
    )
    app.state.container.ai_router = router
    app.state.container.chat_service._router = router

    vs = app.state.container.voice_service
    rec_state = {"active": False}

    def fake_start(input_device=None):
        rec_state["active"] = True

    def fake_stop():
        rec_state["active"] = False
        return np.ones(8000, dtype=np.float32) * 0.1

    spoken_texts: list[str] = []

    async def fake_speak(**kwargs):
        spoken_texts.append(kwargs["text"])
        return True

    vs.recorder.start = fake_start  # type: ignore[method-assign]
    vs.recorder.stop = fake_stop  # type: ignore[method-assign]
    vs.stt.transcribe = lambda *a, **kw: TranscriptionResult(  # type: ignore[method-assign]
        text="What is my status?", language="en", duration_seconds=0.5, vad_speech_detected=True
    )
    vs.tts.speak = fake_speak  # type: ignore[method-assign]

    with TestClient(app) as client, client.websocket_connect("/ws") as ws:
        sync = ws.receive_json()
        assert sync["type"] == "state_sync"

        start_resp = client.post("/api/voice/ptt/start")
        assert start_resp.status_code == 200
        assert start_resp.json()["recording"] is True

        ev_listen = ws.receive_json()
        assert ev_listen["type"] == "state_changed"
        assert ev_listen["data"]["companion_state"] == "listening"

        stop_resp = client.post("/api/voice/ptt/stop", json={"speak_reply": True})
        assert stop_resp.status_code == 200
        data = stop_resp.json()
        assert data["transcript"] == "What is my status?"
        assert data["spoken"] is True
        assert data["chat"]["reply"] == "Voice reply from local AI."
        assert spoken_texts == ["Voice reply from local AI."]

        # Stop speaking endpoint
        stop_tts = client.post("/api/voice/stop")
        assert stop_tts.status_code == 200
        assert stop_tts.json()["stopped"] is True


def test_audio_upload_transcribe_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False)
    vs = app.state.container.voice_service
    vs.stt.transcribe = lambda audio, sr, *a, **kw: TranscriptionResult(  # type: ignore[method-assign]
        text="Hello from wav", language="en", duration_seconds=round(len(audio) / sr, 2), vad_speech_detected=True
    )

    tone = 0.1 * np.sin(2 * np.pi * 440 * np.linspace(0, 0.5, 8000, endpoint=False, dtype=np.float32))
    buf = io.BytesIO()
    sf.write(buf, tone, 16000, format="WAV")

    with TestClient(app) as client:
        resp = client.post(
            "/api/voice/transcribe",
            files={"file": ("clip.wav", buf.getvalue(), "audio/wav")},
            data={"chat": "false"},
        )
        assert resp.status_code == 200
        assert resp.json()["transcript"] == "Hello from wav"
        assert resp.json()["language"] == "en"


def test_hotkey_manager_debounces_ptt_hold_and_stop() -> None:
    events: list[str] = []

    async def on_press():
        events.append("ptt_press")

    async def on_release():
        events.append("ptt_release")

    async def on_stop():
        events.append("stop_press")

    loop = asyncio.new_event_loop()
    try:
        hm = HotkeyManager(
            get_keys=lambda: (True, "F8", "F9"),
            on_ptt_press=on_press,
            on_ptt_release=on_release,
            on_stop_press=on_stop,
        )
        hm._loop = loop

        f8 = SimpleNamespace(name="f8")
        f9 = SimpleNamespace(name="f9")
        assert normalize_key_name(f8) == "F8"

        # Simulate OS key repeat while holding F8
        hm._handle_press(f8)
        hm._handle_press(f8)
        hm._handle_press(f8)
        hm._handle_release(f8)
        hm._handle_press(f9)

        loop.run_until_complete(asyncio.sleep(0.05))
        assert events == ["ptt_press", "ptt_release", "stop_press"]
    finally:
        loop.close()


def test_pyttsx3_offline_synthesis_produces_pcm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False, warm_up_ai=False)
    tts = app.state.container.voice_service.tts
    voices = tts.list_voices("pyttsx3")
    if voices:
        pcm, sr = asyncio.run(tts.synthesize_to_pcm("System check.", engine="pyttsx3", rate=190, pitch=6))
        assert sr > 0
        assert pcm.size > 100

    edge_voices = tts.list_voices("edge-tts")
    assert any(v["id"] == "en-US-AvaNeural" for v in edge_voices)
    assert any(v["id"] == "bn-BD-NabanitaNeural" for v in edge_voices)

    kokoro_voices = tts.list_voices("kokoro")
    assert any(v["id"] == "af_bella" for v in kokoro_voices)
    if (tts._kokoro_dir / "kokoro-v1.0.int8.onnx").exists():
        k_pcm, k_sr = asyncio.run(
            tts.synthesize_to_pcm("Hello there.", engine="kokoro", voice="af_bella", rate=175)
        )
        assert k_sr == 24000
        assert k_pcm.size > 1000


def test_language_modes_accept_bangla_and_banglish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    app = create_app(base_dir=tmp_path, enable_hotkeys=False, warm_up_ai=False)
    with TestClient(app) as client:
        for lang in ("auto", "en", "bn", "banglish"):
            resp = client.put("/api/settings", json={"voice": {"language": lang}})
            assert resp.status_code == 200
            assert resp.json()["settings"]["voice"]["language"] == lang


def test_speech_text_cleaning_and_lip_sync_envelope() -> None:
    cleaned = clean_text_for_speech("**Heyy!** Check [this](https://example.com) `code` *out*!")
    assert cleaned == "Heyy! Check this code out!"

    t = np.linspace(0, 0.5, 12000, endpoint=False, dtype=np.float32)
    wave = np.concatenate([
        np.zeros(2400, dtype=np.float32),
        0.5 * np.sin(2 * np.pi * 300 * t[:4800]).astype(np.float32),
        np.zeros(2400, dtype=np.float32),
    ])
    env = compute_speech_envelope(wave, 24000, fps=20)
    assert len(env) >= 7
    assert env[0] == 0.0
    assert max(env) >= 0.9
    assert env[-1] == 0.0

    emo1, spoken1 = prepare_speech_text("*laughs* That was hilarious! *smiles*")
    assert emo1 == "laughing"
    assert "laugh" not in spoken1.lower()
    assert "smiles" not in spoken1.lower()
    assert spoken1 == "Haha! That was hilarious!"

    emo2, spoken2 = prepare_speech_text("(laughing) Haha nice one! 😂")
    assert emo2 == "laughing"
    assert spoken2 == "Haha nice one!"
    assert detect_emotion("I love you so much! ❤️") == "love"
