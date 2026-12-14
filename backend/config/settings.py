"""Application settings schema, validation, and atomic JSON persistence."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from threading import RLock
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class AppMetaSettings(BaseModel):
    name: str = "Custom AI Desktop Companion"
    version: str = "0.1.0"


class ServerSettings(BaseModel):
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("host")
    @classmethod
    def validate_localhost_only(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in ALLOWED_LOCAL_HOSTS:
            raise ValueError(
                f"Server host '{value}' is not allowed. Must be one of {sorted(ALLOWED_LOCAL_HOSTS)} for local-only security."
            )
        return "127.0.0.1" if normalized == "localhost" else normalized


class OllamaSettings(BaseModel):
    base_url: str = "http://127.0.0.1:11434"
    model: str = "llama3.2:1b"
    timeout_seconds: int = Field(default=60, ge=5, le=300)
    num_ctx: int = Field(default=1536, ge=512, le=8192)
    keep_alive: str = "30m"


class OpenRouterSettings(BaseModel):
    base_url: str = "https://openrouter.ai/api/v1"
    model: str = "openai/gpt-4o-mini"
    timeout_seconds: int = Field(default=60, ge=5, le=300)


class AISettings(BaseModel):
    mode: Literal["local", "cloud", "auto"] = "auto"
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    openrouter: OpenRouterSettings = Field(default_factory=OpenRouterSettings)
    temperature: float = Field(default=0.5, ge=0.0, le=2.0)
    max_tokens: int = Field(default=120, ge=32, le=8192)
    max_context_messages: int = Field(default=12, ge=2, le=100)
    relationship_mode: Literal["friend", "girlfriend", "boyfriend", "custom"] = "friend"
    humor_style: Literal["funny", "playful", "chill", "sweet"] = "funny"
    clean_language_filter: bool = True
    web_search_enabled: bool = True


class VoiceSettings(BaseModel):
    enabled: bool = True
    push_to_talk_key: str = "F8"
    stop_speaking_key: str = "F9"
    vad_enabled: bool = False
    language: Literal["auto", "en", "bn", "banglish"] = "auto"
    stt_engine: Literal["faster-whisper"] = "faster-whisper"
    stt_model: Literal["tiny", "base", "small"] = "base"
    stt_compute_type: Literal["int8", "float32"] = "int8"
    tts_engine: Literal["kokoro", "edge-tts", "pyttsx3"] = "kokoro"
    tts_voice: str = "af_heart"
    tts_rate: int = Field(default=175, ge=80, le=350)
    tts_pitch: int = Field(default=0, ge=-10, le=10)
    tts_volume: float = Field(default=0.9, ge=0.0, le=1.0)
    input_device: str | int | None = None
    output_device: str | int | None = None


class MemorySettings(BaseModel):
    auto_memory_enabled: bool = True
    max_retrieved_memories: int = Field(default=6, ge=1, le=25)
    db_path: str = "data/companion.db"


class CharacterSettings(BaseModel):
    active_character_id: str = "default"


class WallpaperSettings(BaseModel):
    show_chat_overlay: bool = True
    chat_position: Literal[
        "bottom-left", "bottom-right", "top-left", "top-right", "bottom-center"
    ] = "bottom-left"
    chat_opacity: float = Field(default=0.78, ge=0.2, le=1.0)
    show_status_badge: bool = True
    vfx_enabled: bool = True
    fps_limit: int = Field(default=30, ge=10, le=60)


class Settings(BaseModel):
    app: AppMetaSettings = Field(default_factory=AppMetaSettings)
    server: ServerSettings = Field(default_factory=ServerSettings)
    ai: AISettings = Field(default_factory=AISettings)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    character: CharacterSettings = Field(default_factory=CharacterSettings)
    wallpaper: WallpaperSettings = Field(default_factory=WallpaperSettings)


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override dictionary into base dictionary."""
    result = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


class SettingsManager:
    """Thread-safe loader and atomic writer for application settings."""

    def __init__(self, settings_file: Path) -> None:
        self._file = settings_file
        self._lock = RLock()
        self._settings = self._load_or_create()

    @property
    def file_path(self) -> Path:
        return self._file

    def get(self) -> Settings:
        with self._lock:
            return self._settings.model_copy(deep=True)

    def reload(self) -> Settings:
        with self._lock:
            self._settings = self._load_or_create()
            return self._settings.model_copy(deep=True)

    def update(self, patch: dict[str, Any]) -> Settings:
        """Merge a partial dictionary into current settings, validate, and persist."""
        with self._lock:
            current_dict = self._settings.model_dump()
            merged = _deep_merge(current_dict, patch)
            validated = Settings.model_validate(merged)
            self._write_atomic(validated)
            self._settings = validated
            return self._settings.model_copy(deep=True)

    def _load_or_create(self) -> Settings:
        if not self._file.exists():
            default = Settings()
            self._write_atomic(default)
            return default

        raw = json.loads(self._file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Settings file {self._file} must contain a JSON object.")
        merged = _deep_merge(Settings().model_dump(), raw)
        return Settings.model_validate(merged)

    def _write_atomic(self, settings: Settings) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(settings.model_dump(), indent=2) + "\n"
        fd, tmp_path = tempfile.mkstemp(
            dir=str(self._file.parent), prefix=".settings_", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_path, self._file)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
