"""Shared voice exception and result types."""

from __future__ import annotations

from dataclasses import dataclass


class VoiceError(RuntimeError):
    """Explicit voice pipeline error (microphone permissions, device missing, STT/TTS failure)."""


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    duration_seconds: float
    vad_speech_detected: bool = True
