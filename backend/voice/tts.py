"""Interruptible Text-to-Speech engine supporting offline Windows SAPI5 (pyttsx3) and Edge TTS."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import tempfile
from pathlib import Path
from threading import Event, Lock
from typing import Any, Awaitable, Callable

import numpy as np

from backend.ai.emotion import prepare_speech_text
from backend.voice.audio_io import decode_audio_bytes, resolve_device_index
from backend.voice.types import VoiceError

logger = logging.getLogger(__name__)

EDGE_DEFAULT_VOICES = {
    "en": "en-US-AvaMultilingualNeural",
    "banglish": "en-US-AvaMultilingualNeural",
    "bn": "bn-BD-NabanitaNeural",
    "auto": "en-US-AvaMultilingualNeural",
}

KOKORO_VOICES = [
    {"id": "af_heart", "name": "Heart — Expressive Warm Adult Female (Offline Neural)", "language": "en"},
    {"id": "af_bella", "name": "Bella — Smooth Adult Female (Offline Neural)", "language": "en"},
    {"id": "af_sarah", "name": "Sarah — Clear Adult Female (Offline Neural)", "language": "en"},
    {"id": "af_nicole", "name": "Nicole — Soft Adult Female (Offline Neural)", "language": "en"},
    {"id": "af_nova", "name": "Nova — Bright Adult Female (Offline Neural)", "language": "en"},
    {"id": "bf_emma", "name": "Emma — British Adult Female (Offline Neural)", "language": "en"},
]


def _has_bangla_script(text: str) -> bool:
    return any("\u0980" <= ch <= "\u09ff" for ch in text)


def clean_text_for_speech(text: str) -> str:
    """Remove stage directions/markdown symbols so TTS expresses emotion without reading 'laughing'."""
    _, cleaned = prepare_speech_text(text)
    return cleaned


_EMOTION_PROSODY: dict[str, tuple[int, int]] = {
    "laughing": (12, 3),
    "happy": (8, 2),
    "love": (-5, 1),
    "surprised": (10, 3),
    "sad": (-14, -2),
    "angry": (8, -1),
    "neutral": (0, 0),
}


def compute_speech_envelope(audio: np.ndarray, sample_rate: int, fps: int = 20) -> list[float]:
    """Compute a normalized 0..1 amplitude envelope for word/syllable-synced lip movement."""
    if audio.size == 0 or sample_rate <= 0:
        return []
    win = max(1, int(round(sample_rate / float(fps))))
    frames: list[float] = []
    for start in range(0, audio.shape[0], win):
        chunk = audio[start : start + win]
        rms = float(np.sqrt(np.mean(np.square(chunk, dtype=np.float64))))
        frames.append(rms)
    peak = max(frames) if frames else 0.0
    if peak < 1e-6:
        return [0.0 for _ in frames]
    return [round(min(1.0, val / (peak * 0.72)), 2) for val in frames]


class TextToSpeechEngine:
    """Synthesizes humanlike speech via offline Kokoro ONNX, online Edge Neural TTS, or SAPI5."""

    def __init__(self, models_dir: Path | None = None) -> None:
        self._play_lock = Lock()
        self._kokoro_lock = Lock()
        self._stop_event = Event()
        self._speaking = False
        self._kokoro: Any = None
        default_dir = Path(__file__).resolve().parents[2] / "data" / "tts_models" / "kokoro"
        self._kokoro_dir = (models_dir / "kokoro") if models_dir else default_dir

    @property
    def is_speaking(self) -> bool:
        return self._speaking

    def list_voices(self, engine: str = "kokoro") -> list[dict[str, str]]:
        if engine == "kokoro":
            return list(KOKORO_VOICES)

        if engine == "edge-tts":
            return [
                {"id": "en-US-AvaMultilingualNeural", "name": "English/Mix — Ava Multilingual (Humanlike Adult Female)", "language": "en"},
                {"id": "en-US-EmmaMultilingualNeural", "name": "English/Mix — Emma Multilingual (Warm Adult Female)", "language": "en"},
                {"id": "en-US-AvaNeural", "name": "English (US) — Ava (Adult Female Neural)", "language": "en"},
                {"id": "en-US-AriaNeural", "name": "English (US) — Aria (Adult Female Neural)", "language": "en"},
                {"id": "en-US-JennyNeural", "name": "English (US) — Jenny (Adult Female Neural)", "language": "en"},
                {"id": "en-GB-SoniaNeural", "name": "English (UK) — Sonia (Adult Female Neural)", "language": "en"},
                {"id": "bn-BD-NabanitaNeural", "name": "Bangla (BD) — Nabanita (Adult Female Neural)", "language": "bn"},
                {"id": "bn-BD-PradeepNeural", "name": "Bangla (BD) — Pradeep (Male Neural)", "language": "bn"},
                {"id": "ja-JP-NanamiNeural", "name": "Japanese — Nanami (Female Neural)", "language": "ja"},
            ]

        try:
            import pyttsx3

            eng = pyttsx3.init()
            voices = []
            for v in eng.getProperty("voices") or []:
                langs = [str(x) for x in (getattr(v, "languages", None) or [])]
                voices.append(
                    {
                        "id": str(v.id),
                        "name": str(v.name),
                        "language": ", ".join(langs) if langs else "system",
                    }
                )
            try:
                eng.stop()
            except Exception:
                pass
            return voices
        except Exception as exc:
            logger.warning("Could not list pyttsx3 voices: %s", exc)
            return []

    def stop(self) -> None:
        """Immediately stop active playback."""
        self._stop_event.set()
        self._speaking = False
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass

    async def synthesize_to_pcm(
        self,
        text: str,
        engine: str = "kokoro",
        voice: str = "",
        rate: int = 175,
        pitch: int = 0,
        language: str = "auto",
        emotion: str | None = None,
    ) -> tuple[np.ndarray, int]:
        detected_emo, cleaned = prepare_speech_text(text)
        active_emo = (emotion or detected_emo or "neutral").strip().lower()
        rate_delta, pitch_delta = _EMOTION_PROSODY.get(active_emo, (0, 0))
        eff_rate = max(90, min(320, int(rate) + rate_delta))
        eff_pitch = max(-10, min(10, int(pitch) + pitch_delta))

        if not cleaned:
            return np.zeros(0, dtype=np.float32), 16000

        # Bangla script needs Edge Bangla Neural voice (or fallback) because Kokoro is Latin/en-us
        if (_has_bangla_script(cleaned) or language == "bn") and engine == "kokoro":
            try:
                pcm, sr = await self._synthesize_edge_tts(
                    cleaned, voice="bn-BD-NabanitaNeural", rate=eff_rate, pitch=eff_pitch, language="bn"
                )
                return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)
            except VoiceError:
                logger.warning("Bangla Edge TTS unavailable offline; falling back.")

        if engine == "kokoro":
            try:
                pcm, sr = await asyncio.to_thread(self._synthesize_kokoro, cleaned, voice, eff_rate)
                return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)
            except VoiceError as exc:
                logger.warning("Kokoro offline TTS unavailable (%s); falling back to Edge/SAPI5.", exc)
                try:
                    pcm, sr = await self._synthesize_edge_tts(
                        cleaned, voice="", rate=eff_rate, pitch=eff_pitch, language=language
                    )
                    return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)
                except VoiceError:
                    pcm, sr = await asyncio.to_thread(self._synthesize_pyttsx3, cleaned, "", eff_rate, eff_pitch)
                    return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)

        if engine == "edge-tts":
            try:
                pcm, sr = await self._synthesize_edge_tts(
                    cleaned, voice=voice, rate=eff_rate, pitch=eff_pitch, language=language
                )
                return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)
            except VoiceError as exc:
                logger.warning("Edge TTS failed (%s); falling back to Kokoro/SAPI5.", exc)
                try:
                    pcm, sr = await asyncio.to_thread(self._synthesize_kokoro, cleaned, "af_bella", eff_rate)
                    return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)
                except VoiceError:
                    pcm, sr = await asyncio.to_thread(self._synthesize_pyttsx3, cleaned, "", eff_rate, eff_pitch)
                    return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)

        pcm, sr = await asyncio.to_thread(self._synthesize_pyttsx3, cleaned, voice, eff_rate, eff_pitch)
        return self._maybe_prepend_emotion_clip(pcm, sr, active_emo)

    def _maybe_prepend_emotion_clip(
        self, pcm: np.ndarray, sample_rate: int, emotion: str
    ) -> tuple[np.ndarray, int]:
        """Prepend an optional user-provided human reaction clip from assets/voice_clips/<emotion>.(wav|mp3)."""
        if emotion == "neutral" or len(self._kokoro_dir.parents) < 3:
            return pcm, sample_rate
        clips_dir = self._kokoro_dir.parents[2] / "assets" / "voice_clips"
        if not clips_dir.is_dir():
            return pcm, sample_rate

        aliases = [emotion, "laugh"] if emotion == "laughing" else [emotion]
        clip_path: Path | None = None
        for name in aliases:
            for ext in (".wav", ".mp3", ".ogg"):
                cand = clips_dir / f"{name}{ext}"
                if cand.is_file():
                    clip_path = cand
                    break
            if clip_path is not None:
                break
        if clip_path is None:
            return pcm, sample_rate

        try:
            clip_pcm, clip_sr = decode_audio_bytes(clip_path.read_bytes())
            if clip_pcm.size == 0:
                return pcm, sample_rate
            if clip_sr != sample_rate and clip_sr > 0 and sample_rate > 0:
                new_len = max(1, int(round(clip_pcm.shape[0] * (sample_rate / float(clip_sr)))))
                x_old = np.linspace(0.0, 1.0, clip_pcm.shape[0], endpoint=False)
                x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
                clip_pcm = np.interp(x_new, x_old, clip_pcm).astype(np.float32)
            gap = np.zeros(int(sample_rate * 0.08), dtype=np.float32)
            return np.concatenate([clip_pcm, gap, pcm]), sample_rate
        except Exception as exc:
            logger.debug("Skipping optional voice clip %s (%s)", clip_path, exc)
            return pcm, sample_rate

    def _get_or_load_kokoro(self) -> Any:
        with self._kokoro_lock:
            if self._kokoro is not None:
                return self._kokoro
            model_path = self._kokoro_dir / "kokoro-v1.0.int8.onnx"
            voices_path = self._kokoro_dir / "voices-v1.0.bin"
            if not model_path.exists() or not voices_path.exists():
                raise VoiceError(
                    f"Kokoro ONNX model files missing in {self._kokoro_dir}."
                )
            try:
                from kokoro_onnx import Kokoro

                self._kokoro = Kokoro(str(model_path), str(voices_path))
                logger.info("Loaded offline humanlike Kokoro TTS model from %s", model_path)
                return self._kokoro
            except Exception as exc:
                raise VoiceError(f"Failed to load Kokoro TTS: {exc}") from exc

    def _synthesize_kokoro(self, text: str, voice: str, rate: int) -> tuple[np.ndarray, int]:
        kokoro = self._get_or_load_kokoro()
        available = set(kokoro.get_voices())
        selected = voice.strip() if voice and voice.strip() in available else "af_bella"
        lang = "en-gb" if selected.startswith("b") else "en-us"
        speed = max(0.65, min(1.5, float(rate) / 175.0))
        try:
            samples, sr = kokoro.create(text, voice=selected, speed=speed, lang=lang)
            return np.asarray(samples, dtype=np.float32), int(sr)
        except Exception as exc:
            raise VoiceError(f"Kokoro synthesis failed: {exc}") from exc

    async def speak(
        self,
        text: str,
        engine: str = "kokoro",
        voice: str = "",
        rate: int = 175,
        pitch: int = 0,
        volume: float = 0.9,
        output_device: str | int | None = None,
        language: str = "auto",
        on_playback_start: Callable[[list[float], int, int], Awaitable[None]] | None = None,
    ) -> bool:
        """Synthesize and play speech. Returns True if finished, False if stopped early."""
        cleaned = clean_text_for_speech(text)
        if not cleaned:
            return True

        self._stop_event.clear()
        pcm, sr = await self.synthesize_to_pcm(
            cleaned, engine=engine, voice=voice, rate=rate, pitch=pitch, language=language
        )
        if pcm.size == 0 or self._stop_event.is_set():
            return False

        scaled = np.clip(pcm * max(0.0, min(1.0, float(volume))), -1.0, 1.0).astype(np.float32)
        dev_idx = resolve_device_index(output_device, "output")

        if on_playback_start is not None:
            envelope = compute_speech_envelope(scaled, sr, fps=20)
            duration_ms = int(round((scaled.shape[0] / float(sr)) * 1000))
            await on_playback_start(envelope, 20, duration_ms)

        return await asyncio.to_thread(self._play_blocking, scaled, sr, dev_idx)

    def _play_blocking(self, audio: np.ndarray, sample_rate: int, device_idx: int | None) -> bool:
        with self._play_lock:
            if self._stop_event.is_set():
                return False
            try:
                import sounddevice as sd

                self._speaking = True
                sd.play(audio, samplerate=sample_rate, device=device_idx, blocking=False)
                duration = audio.shape[0] / float(sample_rate)
                elapsed = 0.0
                step = 0.05
                while elapsed < duration + 0.15:
                    if self._stop_event.is_set():
                        sd.stop()
                        return False
                    sd.sleep(int(step * 1000))
                    elapsed += step
                sd.wait()
                return not self._stop_event.is_set()
            except Exception as exc:
                raise VoiceError(f"Audio playback error: {exc}") from exc
            finally:
                self._speaking = False

    def _synthesize_pyttsx3(self, text: str, voice: str, rate: int, pitch: int = 0) -> tuple[np.ndarray, int]:
        fd, tmp_wav = tempfile.mkstemp(prefix="tts_", suffix=".wav")
        os.close(fd)
        com_initialized = False
        try:
            try:
                import pythoncom

                pythoncom.CoInitialize()
                com_initialized = True
            except Exception:
                pass

            import pyttsx3

            eng = pyttsx3.init()
            eng.setProperty("rate", int(rate))
            if voice:
                eng.setProperty("voice", voice)
            else:
                # Prefer a bright female system voice (e.g. Zira) when pitch > 0 and no voice was chosen
                if pitch > 0:
                    for v in eng.getProperty("voices") or []:
                        if "zira" in str(v.name).lower() or "hazel" in str(v.name).lower():
                            eng.setProperty("voice", str(v.id))
                            break
            spoken_payload = (
                f'<pitch absmiddle="{max(-10, min(10, int(pitch)))}">{html.escape(text)}</pitch>'
                if pitch != 0
                else text
            )
            eng.save_to_file(spoken_payload, tmp_wav)
            eng.runAndWait()
            try:
                eng.stop()
            except Exception:
                pass

            if not os.path.exists(tmp_wav) or os.path.getsize(tmp_wav) == 0:
                raise VoiceError("Offline TTS produced empty audio.")

            with open(tmp_wav, "rb") as f:
                raw = f.read()
            return decode_audio_bytes(raw)
        except VoiceError:
            raise
        except Exception as exc:
            raise VoiceError(f"Offline TTS (pyttsx3) error: {exc}") from exc
        finally:
            if com_initialized:
                try:
                    import pythoncom

                    pythoncom.CoUninitialize()
                except Exception:
                    pass
            if os.path.exists(tmp_wav):
                try:
                    os.unlink(tmp_wav)
                except OSError:
                    pass

    async def _synthesize_edge_tts(
        self, text: str, voice: str, rate: int, pitch: int, language: str
    ) -> tuple[np.ndarray, int]:
        try:
            import edge_tts

            selected_voice = voice.strip()
            if not selected_voice:
                if _has_bangla_script(text) or language == "bn":
                    selected_voice = EDGE_DEFAULT_VOICES["bn"]
                else:
                    selected_voice = EDGE_DEFAULT_VOICES["en"]

            pct = int(round(((rate - 175) / 175.0) * 100))
            rate_str = f"{pct:+d}%"
            pitch_hz = max(-30, min(40, int(pitch) * 3))
            pitch_str = f"{pitch_hz:+d}Hz"
            comm = edge_tts.Communicate(
                text=text, voice=selected_voice, rate=rate_str, pitch=pitch_str
            )
            chunks = bytearray()
            async for chunk in comm.stream():
                if self._stop_event.is_set():
                    return np.zeros(0, dtype=np.float32), 16000
                if chunk.get("type") == "audio":
                    chunks.extend(chunk["data"])
            if not chunks:
                raise VoiceError("Edge TTS returned empty audio stream.")
            return decode_audio_bytes(bytes(chunks))
        except VoiceError:
            raise
        except Exception as exc:
            raise VoiceError(f"Edge TTS error: {exc}") from exc
