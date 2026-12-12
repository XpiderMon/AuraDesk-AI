"""Audio device enumeration, push-to-talk capture, VAD filtering, and WAV/MP3 decoding."""

from __future__ import annotations

import io
import logging
from threading import Lock
from typing import Any

import numpy as np

from backend.voice.types import VoiceError

logger = logging.getLogger(__name__)

DEFAULT_SAMPLE_RATE = 16000


def list_audio_devices() -> dict[str, list[dict[str, Any]]]:
    """Enumerate available microphone input and speaker output devices."""
    try:
        import sounddevice as sd

        devices = sd.query_devices()
        default_in, default_out = sd.default.device
    except Exception as exc:
        logger.warning("Could not query audio devices: %s", exc)
        return {"inputs": [], "outputs": []}

    inputs: list[dict[str, Any]] = []
    outputs: list[dict[str, Any]] = []
    for idx, dev in enumerate(devices):
        name = str(dev.get("name", f"Device {idx}"))
        if dev.get("max_input_channels", 0) > 0:
            inputs.append(
                {
                    "index": idx,
                    "name": name,
                    "channels": int(dev["max_input_channels"]),
                    "is_default": idx == default_in,
                }
            )
        if dev.get("max_output_channels", 0) > 0:
            outputs.append(
                {
                    "index": idx,
                    "name": name,
                    "channels": int(dev["max_output_channels"]),
                    "is_default": idx == default_out,
                }
            )
    return {"inputs": inputs, "outputs": outputs}


def resolve_device_index(device: str | int | None, kind: str) -> int | None:
    """Resolve device index from int, numeric string, or substring name match."""
    if device is None or device == "":
        return None
    if isinstance(device, int):
        return device
    s = str(device).strip()
    if s.isdigit():
        return int(s)

    catalog = list_audio_devices()
    pool = catalog["inputs"] if kind == "input" else catalog["outputs"]
    s_lower = s.lower()
    for item in pool:
        if s_lower in item["name"].lower():
            return int(item["index"])
    return None


def detect_speech_rms(
    audio: np.ndarray,
    rms_threshold: float = 0.008,
    min_duration_seconds: float = 0.15,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
) -> bool:
    """Lightweight CPU-only energy VAD check."""
    if audio.size == 0:
        return False
    duration = audio.shape[0] / float(sample_rate)
    if duration < min_duration_seconds:
        return False
    rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    return rms >= rms_threshold


def decode_audio_bytes(raw_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode WAV/FLAC/OGG or MP3 bytes into mono float32 numpy array + sample rate."""
    try:
        import soundfile as sf

        data, sr = sf.read(io.BytesIO(raw_bytes), dtype="float32", always_2d=False)
        arr = np.asarray(data, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=1)
        return arr, int(sr)
    except Exception:
        # Fallback via PyAV for MP3/WebM/Opus streams
        try:
            import av

            container = av.open(io.BytesIO(raw_bytes))
            audio_stream = next((s for s in container.streams if s.type == "audio"), None)
            if audio_stream is None:
                raise VoiceError("Audio stream not found in uploaded audio.")
            resampler = av.AudioResampler(format="flt", layout="mono", rate=DEFAULT_SAMPLE_RATE)
            chunks: list[np.ndarray] = []
            for frame in container.decode(audio_stream):
                for resampled in resampler.resample(frame):
                    chunks.append(resampled.to_ndarray().reshape(-1))
            if not chunks:
                return np.zeros(0, dtype=np.float32), DEFAULT_SAMPLE_RATE
            return np.concatenate(chunks).astype(np.float32), DEFAULT_SAMPLE_RATE
        except Exception as exc:
            raise VoiceError(f"Unsupported or corrupted audio data: {exc}") from exc


class AudioRecorder:
    """Captures microphone audio between Push-to-Talk press and release."""

    def __init__(self, sample_rate: int = DEFAULT_SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self._lock = Lock()
        self._stream: Any = None
        self._chunks: list[np.ndarray] = []
        self._recording = False

    @property
    def is_recording(self) -> bool:
        return self._recording

    def start(self, input_device: str | int | None = None) -> None:
        with self._lock:
            if self._recording:
                return
            self._chunks = []
            dev_idx = resolve_device_index(input_device, "input")
            try:
                import sounddevice as sd

                def _callback(indata, frames, time_info, status):  # noqa: ARG001
                    if self._recording:
                        self._chunks.append(indata[:, 0].copy())

                self._stream = sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype="float32",
                    device=dev_idx,
                    callback=_callback,
                )
                self._recording = True
                self._stream.start()
            except Exception as exc:
                self._recording = False
                self._stream = None
                msg = str(exc)
                if "permission" in msg.lower() or "access" in msg.lower():
                    raise VoiceError(
                        "Microphone permission denied. Check Windows Settings -> Privacy -> Microphone."
                    ) from exc
                raise VoiceError(f"Could not open microphone: {msg}") from exc

    def stop(self) -> np.ndarray:
        with self._lock:
            self._recording = False
            stream = self._stream
            self._stream = None
            chunks = list(self._chunks)
            self._chunks = []

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception as exc:
                logger.warning("Error closing microphone stream: %s", exc)

        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks).astype(np.float32)
