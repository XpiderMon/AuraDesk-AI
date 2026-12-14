"""Character Manager: directory discovery, asset import, per-character config, and graceful fallbacks."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path
from threading import RLock
from typing import Any

from backend.character.models import (
    ALL_ALLOWED_EXTS,
    DEFAULT_AVATAR_SVG,
    SUPPORTED_IMAGE_EXTS,
    CharacterConfig,
    SpriteSheetConfig,
    StateAnimationConfig,
    detect_format_from_file,
    slugify_character_id,
)

logger = logging.getLogger(__name__)

_DEFAULT_CHAR_CONFIG = CharacterConfig(
    id="default",
    name="Companion",
    personality="Helpful, calm, attentive, and adaptable.",
    format="image",
    animations=StateAnimationConfig(idle="idle.svg"),
    scale=1.0,
    position_x=82.0,
    position_y=78.0,
    background_transparent=True,
    background_opacity=0.0,
)

_STATE_DEFAULT_EFFECTS = {
    "idle": "float",
    "listening": "glow",
    "thinking": "tilt",
    "speaking": "talk_bob",
}


class CharacterManager:
    """Manages interchangeable character packs under assets/characters/<id>/."""

    def __init__(self, characters_dir: Path) -> None:
        self._dir = characters_dir
        self._lock = RLock()
        self._ensure_default_character()

    @property
    def characters_dir(self) -> Path:
        return self._dir

    def _ensure_default_character(self) -> None:
        default_dir = self._dir / "default"
        default_dir.mkdir(parents=True, exist_ok=True)
        svg_path = default_dir / "idle.svg"
        if not svg_path.exists():
            svg_path.write_text(DEFAULT_AVATAR_SVG, encoding="utf-8")
        cfg_path = default_dir / "character.json"
        if not cfg_path.exists():
            self._write_config(default_dir, _DEFAULT_CHAR_CONFIG)

    def _validate_char_id(self, char_id: str) -> str:
        cleaned = char_id.strip()
        if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
            raise ValueError(f"Invalid character id: '{char_id}'")
        return cleaned

    def _char_dir(self, char_id: str) -> Path:
        safe_id = self._validate_char_id(char_id)
        return self._dir / safe_id

    def list_characters(self) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_default_character()
            results: list[dict[str, Any]] = []
            for entry in sorted(self._dir.iterdir(), key=lambda p: (p.name != "default", p.name.lower())):
                if not entry.is_dir():
                    continue
                results.append(self.build_render_manifest(entry.name))
            return results

    def get_character(self, char_id: str) -> dict[str, Any] | None:
        with self._lock:
            cdir = self._char_dir(char_id)
            if not cdir.is_dir():
                return None
            return self.build_render_manifest(char_id)

    def _load_or_infer_config(self, char_id: str) -> CharacterConfig:
        cdir = self._char_dir(char_id)
        cfg_path = cdir / "character.json"
        if cfg_path.exists():
            try:
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                raw["id"] = char_id
                return CharacterConfig.model_validate(raw)
            except Exception as exc:
                logger.warning("Corrupt character.json in '%s' (%s); inferring defaults.", char_id, exc)

        # Auto-discover assets dropped manually into assets/characters/<id>/
        files = [f.name for f in sorted(cdir.iterdir()) if f.is_file() and f.suffix.lower() in ALL_ALLOWED_EXTS]
        idle_file = self._pick_state_file(files, "idle") or (files[0] if files else "")
        anims = StateAnimationConfig(
            idle=idle_file,
            listening=self._pick_state_file(files, "listening"),
            thinking=self._pick_state_file(files, "thinking"),
            speaking=self._pick_state_file(files, "speaking"),
        )
        cfg = CharacterConfig(
            id=char_id,
            name=char_id.replace("_", " ").title(),
            format="auto",
            animations=anims,
        )
        self._write_config(cdir, cfg)
        return cfg

    @staticmethod
    def _pick_state_file(files: list[str], state_name: str) -> str:
        for fname in files:
            stem = Path(fname).stem.lower()
            if stem == state_name or stem.startswith(f"{state_name}_"):
                return fname
        return ""

    def build_render_manifest(self, char_id: str) -> dict[str, Any]:
        """Return full config + resolved URLs + graceful fallback instructions for UI & Wallpaper."""
        cdir = self._char_dir(char_id)
        if not cdir.is_dir():
            raise LookupError(f"Character '{char_id}' does not exist.")

        cfg = self._load_or_infer_config(char_id)
        files = [f.name for f in sorted(cdir.iterdir()) if f.is_file()]
        warnings: list[str] = []

        # Determine primary asset
        primary_file = cfg.animations.idle or next(
            (f for f in files if Path(f).suffix.lower() in ALL_ALLOWED_EXTS),
            "",
        )
        resolved_format, format_warn = (
            detect_format_from_file(primary_file, cfg.format)
            if primary_file
            else ("fallback", "No character asset file found; using default companion emblem.")
        )
        if format_warn:
            warnings.append(format_warn)

        fallback_url = "/assets/characters/default/idle.svg"
        # Prefer any preview image inside the character folder if primary is Live2D/VRM
        preview_img = next(
            (f for f in files if Path(f).suffix.lower() in SUPPORTED_IMAGE_EXTS),
            None,
        )
        if preview_img:
            preview_url = f"/assets/characters/{char_id}/{preview_img}"
        else:
            preview_url = fallback_url

        fallback_active = resolved_format in ("live2d", "vrm", "fallback")

        state_urls: dict[str, str] = {}
        state_effects: dict[str, str] = {}
        for state_name in ("idle", "listening", "thinking", "speaking"):
            configured_file = getattr(cfg.animations, state_name, "").strip()
            if configured_file and (cdir / configured_file).is_file():
                fmt, _ = detect_format_from_file(configured_file, cfg.format)
                if fmt in ("live2d", "vrm", "fallback"):
                    state_urls[state_name] = preview_url
                else:
                    state_urls[state_name] = f"/assets/characters/{char_id}/{configured_file}"
            else:
                if configured_file and not (cdir / configured_file).is_file():
                    warnings.append(f"Missing {state_name} animation file '{configured_file}'; falling back.")
                state_urls[state_name] = (
                    state_urls.get("idle")
                    if state_name != "idle" and "idle" in state_urls
                    else preview_url
                )
            state_effects[state_name] = _STATE_DEFAULT_EFFECTS[state_name]

        lip_sync_urls: dict[str, str] = {}
        closed_file = next((f for f in files if Path(f).stem.lower() == "speaking_closed"), None)
        mid_file = next((f for f in files if Path(f).stem.lower() == "speaking_mid"), None)
        open_url = state_urls.get("speaking") or preview_url
        if closed_file:
            lip_sync_urls["closed"] = f"/assets/characters/{char_id}/{closed_file}"
        else:
            lip_sync_urls["closed"] = state_urls.get("idle") or preview_url
        if mid_file:
            lip_sync_urls["mid"] = f"/assets/characters/{char_id}/{mid_file}"
        else:
            lip_sync_urls["mid"] = open_url
        lip_sync_urls["open"] = open_url

        emotion_urls: dict[str, str] = {}
        for emo_name in ("happy", "laughing", "love", "surprised", "sad", "angry"):
            emo_file = next(
                (
                    f
                    for f in files
                    if Path(f).stem.lower() == emo_name
                    and Path(f).suffix.lower() in SUPPORTED_IMAGE_EXTS | {".gif", ".webp"}
                ),
                None,
            )
            if emo_file:
                emotion_urls[emo_name] = f"/assets/characters/{char_id}/{emo_file}"

        return {
            **cfg.model_dump(),
            "resolved_format": resolved_format,
            "fallback_active": fallback_active,
            "warnings": warnings,
            "preview_url": preview_url,
            "state_urls": state_urls,
            "lip_sync_urls": lip_sync_urls,
            "emotion_urls": emotion_urls,
            "state_effects": state_effects,
            "files": files,
        }

    def import_character(
        self,
        name: str,
        personality: str = "",
        format_hint: str = "auto",
        scale: float = 1.0,
        position_x: float = 82.0,
        position_y: float = 78.0,
        background_transparent: bool = True,
        background_opacity: float = 0.0,
        sprite_cols: int = 4,
        sprite_rows: int = 1,
        sprite_fps: int = 8,
        files: dict[str, tuple[str, bytes]] | None = None,
    ) -> dict[str, Any]:
        """Import a new character pack into assets/characters/<slug>/ with validation."""
        if not files or "idle" not in files:
            raise ValueError("An idle/main character file is required.")

        with self._lock:
            base_slug = slugify_character_id(name)
            char_id = base_slug
            suffix = 2
            while (self._dir / char_id).exists():
                char_id = f"{base_slug}_{suffix}"
                suffix += 1

            cdir = self._dir / char_id
            cdir.mkdir(parents=True, exist_ok=True)

            saved_animations: dict[str, str] = {}
            try:
                for state_key, (orig_name, content) in files.items():
                    if not content:
                        continue
                    safe_name = self._sanitize_filename(orig_name)
                    ext = Path(safe_name).suffix.lower()
                    if ext not in ALL_ALLOWED_EXTS:
                        raise ValueError(
                            f"Unsupported file extension '{ext}'. Allowed: {sorted(ALL_ALLOWED_EXTS)}"
                        )
                    target_name = f"{state_key}{ext}" if state_key in {"idle", "listening", "thinking", "speaking"} else safe_name
                    (cdir / target_name).write_bytes(content)
                    if state_key in {"idle", "listening", "thinking", "speaking"}:
                        saved_animations[state_key] = target_name

                cfg = CharacterConfig(
                    id=char_id,
                    name=name.strip() or char_id,
                    personality=personality.strip() or "Helpful, calm, and attentive.",
                    format=format_hint if format_hint in {"auto", "image", "animated", "sprite_sheet", "live2d", "vrm"} else "auto",
                    animations=StateAnimationConfig(**saved_animations),
                    sprite_sheet=SpriteSheetConfig(
                        cols=sprite_cols, rows=sprite_rows, fps=sprite_fps
                    ),
                    scale=scale,
                    position_x=position_x,
                    position_y=position_y,
                    background_transparent=background_transparent,
                    background_opacity=background_opacity,
                )
                self._write_config(cdir, cfg)
            except Exception:
                shutil.rmtree(cdir, ignore_errors=True)
                raise

            logger.info("Imported new character '%s' (%s)", cfg.name, char_id)
            return self.build_render_manifest(char_id)

    def update_character(self, char_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            cdir = self._char_dir(char_id)
            if not cdir.is_dir():
                raise LookupError(f"Character '{char_id}' not found.")

            current = self._load_or_infer_config(char_id).model_dump()
            for key, val in patch.items():
                if key == "id":
                    continue
                if isinstance(val, dict) and isinstance(current.get(key), dict):
                    current[key] = {**current[key], **val}
                else:
                    current[key] = val

            updated = CharacterConfig.model_validate(current)
            self._write_config(cdir, updated)
            logger.info("Updated character config for '%s'", char_id)
            return self.build_render_manifest(char_id)

    def delete_character(self, char_id: str) -> bool:
        with self._lock:
            safe_id = self._validate_char_id(char_id)
            if safe_id == "default":
                raise ValueError("The built-in 'default' fallback character cannot be deleted.")
            cdir = self._dir / safe_id
            if not cdir.is_dir():
                return False
            shutil.rmtree(cdir)
            logger.info("Deleted character '%s'", safe_id)
            return True

    @staticmethod
    def _sanitize_filename(filename: str) -> str:
        name = Path(filename).name.strip()
        cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", name)
        if not cleaned or cleaned.startswith("."):
            raise ValueError(f"Invalid filename: '{filename}'")
        return cleaned

    @staticmethod
    def _write_config(cdir: Path, cfg: CharacterConfig) -> None:
        target = cdir / "character.json"
        payload = json.dumps(cfg.model_dump(), indent=2) + "\n"
        fd, tmp_path = tempfile.mkstemp(dir=str(cdir), prefix=".char_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_path, target)
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
