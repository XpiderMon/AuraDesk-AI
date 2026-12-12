"""CPU-only Faster-Whisper speech-to-text engine with single-model memory management."""

from __future__ import annotations

import logging
import os
from threading import Lock
from typing import Any

import numpy as np

from backend.voice.audio_io import DEFAULT_SAMPLE_RATE, detect_speech_rms
from backend.voice.types import TranscriptionResult, VoiceError

logger = logging.getLogger(__name__)


def _resample_linear(audio: np.ndarray, src_rate: int, dst_rate: int = DEFAULT_SAMPLE_RATE) -> np.ndarray:
    if src_rate == dst_rate or audio.size == 0:
        return audio
    ratio = dst_rate / float(src_rate)
    new_len = max(1, int(round(audio.shape[0] * ratio)))
    x_old = np.linspace(0.0, 1.0, num=audio.shape[0], endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)


class SpeechToTextEngine:
    """Lazy-loads a single Faster-Whisper CPU model at a time to conserve RAM."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._model: Any = None
        self._loaded_key: tuple[str, str] | None = None

    def _get_or_load_model(self, model_size: str, compute_type: str) -> Any:
        key = (model_size, compute_type)
        with self._lock:
            if self._model is not None and self._loaded_key == key:
                return self._model

            # Unload previous model before loading a new size so RAM stays bounded
            self._model = None
            self._loaded_key = None

            try:
                from faster_whisper import WhisperModel

                logger.info("Loading Faster-Whisper model '%s' (cpu/%s)...", model_size, compute_type)
                self._model = WhisperModel(
                    model_size,
                    device="cpu",
                    compute_type=compute_type,
                    cpu_threads=min(6, os.cpu_count() or 4),
                )
                self._loaded_key = key
                return self._model
            except Exception as exc:
                raise VoiceError(f"Failed to load Faster-Whisper model '{model_size}': {exc}") from exc

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._loaded_key = None

    def transcribe(
        self,
        audio: np.ndarray,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        model_size: str = "base",
        compute_type: str = "int8",
        language: str = "auto",
        vad_enabled: bool = False,
    ) -> TranscriptionResult:
        if audio.size == 0:
            return TranscriptionResult(text="", language="unknown", duration_seconds=0.0, vad_speech_detected=False)

        audio_16k = _resample_linear(audio.astype(np.float32), sample_rate, DEFAULT_SAMPLE_RATE)
        duration = round(audio_16k.shape[0] / float(DEFAULT_SAMPLE_RATE), 2)

        # Ignore accidental sub-0.22s key taps to prevent hallucinated gibberish
        if duration < 0.22:
            return TranscriptionResult(
                text="",
                language=language,
                duration_seconds=duration,
                vad_speech_detected=False,
            )

        if vad_enabled and not detect_speech_rms(audio_16k):
            return TranscriptionResult(
                text="",
                language=language,
                duration_seconds=duration,
                vad_speech_detected=False,
            )

        # Normalize quiet microphone input cleanly without boosting pure background silence
        peak = float(np.max(np.abs(audio_16k)))
        if peak < 0.004:
            return TranscriptionResult(
                text="",
                language=language,
                duration_seconds=duration,
                vad_speech_detected=False,
            )
        if peak < 0.65:
            audio_16k = np.clip(audio_16k * min(12.0, 0.75 / peak), -1.0, 1.0).astype(np.float32)

        model = self._get_or_load_model(model_size, compute_type)
        norm_lang = (language or "auto").strip().lower()
        initial_prompt: str | None = None
        if norm_lang == "en":
            lang_arg: str | None = "en"
        elif norm_lang == "bn":
            lang_arg = "bn"
            initial_prompt = "বাংলা কথোপকথন। আমি, তুমি, কেমন আছো, কী করছো, ধন্যবাদ।"
        elif norm_lang == "banglish":
            lang_arg = None
            initial_prompt = (
                "Banglish conversation mixing English and Bangla: "
                "ami, tumi, kemon acho, ki korcho, amar, bhalo achi, korbo, hobe, bhai, accha."
            )
        else:
            lang_arg = None
            initial_prompt = "Natural English or Bangla conversation."

        try:
            segments, info = model.transcribe(
                audio_16k,
                language=lang_arg,
                initial_prompt=initial_prompt,
                vad_filter=vad_enabled,
                beam_size=2,
                condition_on_previous_text=False,
                no_speech_threshold=0.6,
            )
            text = " ".join(seg.text.strip() for seg in segments if seg.text).strip()
            raw_lang = getattr(info, "language", None) or (lang_arg or "auto")
            lang_prob = float(getattr(info, "language_probability", 1.0) or 1.0)

            # Prevent auto/banglish mode from mis-detecting Korean/Chinese/Thai/Hindi on short clips
            if lang_arg is None and raw_lang not in ("en", "bn") and lang_prob < 0.75:
                segments2, info2 = model.transcribe(
                    audio_16k,
                    language="en",
                    initial_prompt=initial_prompt,
                    vad_filter=vad_enabled,
                    beam_size=2,
                    condition_on_previous_text=False,
                    no_speech_threshold=0.6,
                )
                text = " ".join(seg.text.strip() for seg in segments2 if seg.text).strip()
                raw_lang = getattr(info2, "language", None) or "en"

            detected_lang = norm_lang if norm_lang == "banglish" else raw_lang
            return TranscriptionResult(
                text=text,
                language=str(detected_lang),
                duration_seconds=duration,
                vad_speech_detected=bool(text),
            )
        except Exception as exc:
            raise VoiceError(f"Speech recognition error: {exc}") from exc
