"""Pydantic models and format detection for user-customizable characters."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

CharacterFormat = Literal["auto", "image", "animated", "sprite_sheet", "live2d", "vrm"]
ResolvedFormat = Literal["image", "animated", "sprite_sheet", "live2d", "vrm", "fallback"]

SUPPORTED_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
SUPPORTED_ANIMATED_EXTS = {".gif", ".webp"}
SUPPORTED_LIVE2D_EXTS = {".json", ".moc3", ".moc"}
SUPPORTED_VRM_EXTS = {".vrm"}
ALL_ALLOWED_EXTS = SUPPORTED_IMAGE_EXTS | SUPPORTED_LIVE2D_EXTS | SUPPORTED_VRM_EXTS

DEFAULT_AVATAR_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 260" width="260" height="260">
  <defs>
    <radialGradient id="coreGlow" cx="50%" cy="45%" r="50%">
      <stop offset="0%" stop-color="#67e8f9" stop-opacity="0.95"/>
      <stop offset="55%" stop-color="#6366f1" stop-opacity="0.75"/>
      <stop offset="100%" stop-color="#0f172a" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="ringGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22d3ee"/>
      <stop offset="100%" stop-color="#818cf8"/>
    </linearGradient>
  </defs>
  <circle cx="130" cy="130" r="110" fill="url(#coreGlow)"/>
  <circle cx="130" cy="130" r="88" fill="none" stroke="url(#ringGrad)" stroke-width="3.5" stroke-dasharray="12 8"/>
  <circle cx="130" cy="130" r="64" fill="#0b1326" fill-opacity="0.88" stroke="#22d3ee" stroke-width="2"/>
  <circle cx="108" cy="122" r="7" fill="#67e8f9"/>
  <circle cx="152" cy="122" r="7" fill="#67e8f9"/>
  <path d="M108 148 Q130 163 152 148" fill="none" stroke="#67e8f9" stroke-width="4" stroke-linecap="round"/>
</svg>
"""


class StateAnimationConfig(BaseModel):
    idle: str = ""
    listening: str = ""
    thinking: str = ""
    speaking: str = ""


class SpriteSheetConfig(BaseModel):
    cols: int = Field(default=4, ge=1, le=64)
    rows: int = Field(default=1, ge=1, le=64)
    fps: int = Field(default=8, ge=1, le=60)


class CharacterConfig(BaseModel):
    id: str
    name: str = "Companion"
    personality: str = "Helpful, calm, and attentive."
    format: CharacterFormat = "auto"
    animations: StateAnimationConfig = Field(default_factory=StateAnimationConfig)
    sprite_sheet: SpriteSheetConfig = Field(default_factory=SpriteSheetConfig)
    scale: float = Field(default=1.0, ge=0.2, le=3.0)
    position_x: float = Field(default=82.0, ge=0.0, le=100.0)
    position_y: float = Field(default=78.0, ge=0.0, le=100.0)
    background_transparent: bool = True
    background_opacity: float = Field(default=0.0, ge=0.0, le=1.0)


def slugify_character_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw.strip().lower()).strip("_-")
    return cleaned[:48] or "custom_character"


def detect_format_from_file(filename: str, hint: CharacterFormat = "auto") -> tuple[ResolvedFormat, str | None]:
    """Resolve character format safely without assuming every asset is Live2D."""
    ext = Path(filename).suffix.lower()

    if hint == "sprite_sheet":
        if ext in SUPPORTED_IMAGE_EXTS:
            return "sprite_sheet", None
        return "fallback", f"Sprite sheet requires an image file; falling back for '{filename}'."

    if hint == "live2d" or ext in SUPPORTED_LIVE2D_EXTS or filename.lower().endswith(".model3.json"):
        return (
            "live2d",
            "Live2D model detected. Uses fallback visual preview unless a licensed Live2D Web SDK runtime is added.",
        )

    if hint == "vrm" or ext in SUPPORTED_VRM_EXTS:
        return (
            "vrm",
            "VRM 3D model detected (future extension). Rendering graceful fallback preview.",
        )

    if hint == "animated" or ext in SUPPORTED_ANIMATED_EXTS:
        if ext in SUPPORTED_IMAGE_EXTS:
            return "animated", None
        return "fallback", f"Unsupported animated format '{ext}'; using fallback."

    if ext in SUPPORTED_IMAGE_EXTS:
        return "image", None

    return "fallback", f"Unsupported character format '{ext}'; using graceful fallback."
