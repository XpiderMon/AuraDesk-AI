"""Orchestrates Push-to-Talk recording, Faster-Whisper STT, Hybrid AI chat, and TTS playback."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from backend.ai import AIProviderError, ChatService
from backend.ai.emotion import detect_emotion
from backend.config import SettingsManager
from backend.state import CompanionState, RuntimeState
from backend.voice.audio_io import AudioRecorder, decode_audio_bytes, list_audio_devices
from backend.voice.hotkeys import HotkeyManager
from backend.voice.stt import SpeechToTextEngine
from backend.voice.tts import TextToSpeechEngine
from backend.voice.types import TranscriptionResult, VoiceError

logger = logging.getLogger(__name__)


class VoiceService:
    """High-level coordinator for Push-to-Talk voice conversations."""

    def __init__(
        self,
        settings_manager: SettingsManager,
        chat_service: ChatService,
        runtime_state: RuntimeState,
        recorder: AudioRecorder | None = None,
        stt_engine: SpeechToTextEngine | None = None,
        tts_engine: TextToSpeechEngine | None = None,
    ) -> None:
        self._settings = settings_manager
        self._chat = chat_service
        self._runtime = runtime_state
        self.recorder = recorder or AudioRecorder()
        self.stt = stt_engine or SpeechToTextEngine()
        self.tts = tts_engine or TextToSpeechEngine()
        self._active_conversation_id: int | None = None
        self.hotkeys = HotkeyManager(
            get_keys=self._get_hotkey_config,
            on_ptt_press=self.start_ptt,
            on_ptt_release=self.stop_ptt_and_process,
            on_stop_press=self.stop_speaking,
        )

    def _get_hotkey_config(self) -> tuple[bool, str, str]:
        v = self._settings.get().voice
        return v.enabled, v.push_to_talk_key, v.stop_speaking_key

    def get_status(self) -> dict[str, Any]:
        v = self._settings.get().voice
        return {
            "enabled": v.enabled,
            "is_recording": self.recorder.is_recording,
            "is_speaking": self.tts.is_speaking,
            "hotkeys_active": self.hotkeys.is_running,
            "push_to_talk_key": v.push_to_talk_key,
            "stop_speaking_key": v.stop_speaking_key,
            "stt_engine": v.stt_engine,
            "stt_model": v.stt_model,
            "tts_engine": v.tts_engine,
            "language": v.language,
        }

    def list_devices_and_voices(self) -> dict[str, Any]:
        v = self._settings.get().voice
        devices = list_audio_devices()
        voices = self.tts.list_voices(engine=v.tts_engine)
        return {
            "inputs": devices["inputs"],
            "outputs": devices["outputs"],
            "voices": voices,
            "tts_engine": v.tts_engine,
        }

    async def start_ptt(self) -> dict[str, Any]:
        v = self._settings.get().voice
        if not v.enabled:
            raise VoiceError("Voice assistant is disabled in settings.")

        if self.tts.is_speaking:
            self.tts.stop()

        try:
            self.recorder.start(input_device=v.input_device)
        except VoiceError as exc:
            await self._runtime.set_companion_state(CompanionState.ERROR, str(exc))
            raise

        await self._runtime.set_companion_state(
            CompanionState.LISTENING,
            f"Listening ({v.push_to_talk_key})...",
        )
        return {"recording": True}

    async def stop_ptt_and_process(
        self,
        conversation_id: int | None = None,
        speak_reply: bool = True,
    ) -> dict[str, Any]:
        v = self._settings.get().voice
        audio = self.recorder.stop()
        if audio.size == 0:
            await self._runtime.set_companion_state(CompanionState.IDLE, "No audio captured")
            return {"transcript": "", "spoken": False, "skipped_reason": "empty_audio"}

        try:
            transcript = await asyncio.to_thread(
                self.stt.transcribe,
                audio,
                self.recorder.sample_rate,
                v.stt_model,
                v.stt_compute_type,
                v.language,
                v.vad_enabled,
            )
        except VoiceError as exc:
            await self._runtime.set_companion_state(CompanionState.ERROR, str(exc))
            raise

        return await self._process_transcript(
            transcript,
            conversation_id=conversation_id,
            speak_reply=speak_reply,
        )

    async def transcribe_audio_bytes(
        self,
        raw_bytes: bytes,
        run_chat: bool = False,
        conversation_id: int | None = None,
        speak_reply: bool = False,
    ) -> dict[str, Any]:
        v = self._settings.get().voice
        audio, sr = await asyncio.to_thread(decode_audio_bytes, raw_bytes)
        transcript = await asyncio.to_thread(
            self.stt.transcribe,
            audio,
            sr,
            v.stt_model,
            v.stt_compute_type,
            v.language,
            v.vad_enabled,
        )
        if not run_chat:
            return {
                "transcript": transcript.text,
                "language": transcript.language,
                "duration_seconds": transcript.duration_seconds,
                "vad_speech_detected": transcript.vad_speech_detected,
            }
        return await self._process_transcript(
            transcript,
            conversation_id=conversation_id,
            speak_reply=speak_reply,
        )

    async def _process_transcript(
        self,
        transcript: TranscriptionResult,
        conversation_id: int | None = None,
        speak_reply: bool = True,
    ) -> dict[str, Any]:
        if not transcript.text:
            await self._runtime.set_companion_state(CompanionState.IDLE, "No speech detected")
            return {
                "transcript": "",
                "language": transcript.language,
                "duration_seconds": transcript.duration_seconds,
                "spoken": False,
                "skipped_reason": "no_speech_detected",
            }

        await self._runtime.ws_manager.broadcast(
            "voice_transcript",
            {
                "text": transcript.text,
                "language": transcript.language,
                "duration_seconds": transcript.duration_seconds,
            },
        )

        target_conv = conversation_id if conversation_id is not None else self._active_conversation_id
        try:
            chat_res = await self._chat.process_user_message(
                message=transcript.text,
                conversation_id=target_conv,
            )
            self._active_conversation_id = chat_res["conversation_id"]
        except AIProviderError:
            raise

        spoken = False
        if speak_reply and chat_res.get("reply"):
            spoken = await self.speak_text(chat_res["reply"])

        return {
            "transcript": transcript.text,
            "language": transcript.language,
            "duration_seconds": transcript.duration_seconds,
            "spoken": spoken,
            "chat": chat_res,
        }

    async def speak_text(self, text: str) -> bool:
        v = self._settings.get().voice
        if not text.strip():
            return False

        emotion = detect_emotion(text)
        await self._runtime.set_emotion(emotion)

        async def _notify_sync(envelope: list[float], fps: int, duration_ms: int) -> None:
            await self._runtime.ws_manager.broadcast(
                "speech_sync",
                {
                    "active": True,
                    "fps": fps,
                    "duration_ms": duration_ms,
                    "envelope": envelope,
                    "emotion": emotion,
                    "text": text.strip(),
                },
            )

        await self._runtime.set_companion_state(CompanionState.SPEAKING, "Speaking...")
        try:
            completed = await self.tts.speak(
                text=text,
                engine=v.tts_engine,
                voice=v.tts_voice,
                rate=v.tts_rate,
                pitch=v.tts_pitch,
                volume=v.tts_volume,
                output_device=v.output_device,
                language=v.language,
                on_playback_start=_notify_sync,
            )
            await self._runtime.ws_manager.broadcast("speech_sync", {"active": False})
            await self._runtime.set_companion_state(
                CompanionState.IDLE,
                "Ready" if completed else "Speech stopped",
            )
            return completed
        except VoiceError as exc:
            await self._runtime.ws_manager.broadcast("speech_sync", {"active": False})
            await self._runtime.set_companion_state(CompanionState.ERROR, str(exc))
            raise

    async def stop_speaking(self) -> dict[str, Any]:
        was_speaking = self.tts.is_speaking
        self.tts.stop()
        if self.recorder.is_recording:
            self.recorder.stop()
        await self._runtime.ws_manager.broadcast("speech_sync", {"active": False})
        await self._runtime.set_companion_state(CompanionState.IDLE, "Stopped")
        return {"stopped": True, "was_speaking": was_speaking}
