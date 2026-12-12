"""Voice assistant package — Push-to-Talk, Faster-Whisper STT, and interruptible TTS."""

from backend.voice.audio_io import AudioRecorder, decode_audio_bytes, detect_speech_rms, list_audio_devices
from backend.voice.hotkeys import HotkeyManager
from backend.voice.stt import SpeechToTextEngine
from backend.voice.tts import TextToSpeechEngine
from backend.voice.types import TranscriptionResult, VoiceError
from backend.voice.voice_service import VoiceService

__all__ = [
    "AudioRecorder",
    "HotkeyManager",
    "SpeechToTextEngine",
    "TextToSpeechEngine",
    "TranscriptionResult",
    "VoiceError",
    "VoiceService",
    "decode_audio_bytes",
    "detect_speech_rms",
    "list_audio_devices",
]
