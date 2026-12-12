"""Filesystem path resolution for the AI Desktop Companion."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    """Resolved directory and file paths for a project root."""

    base_dir: Path
    config_dir: Path
    settings_file: Path
    identity_file: Path
    secrets_file: Path
    data_dir: Path
    logs_dir: Path
    assets_dir: Path
    characters_dir: Path
    wallpaper_dir: Path
    desktop_ui_dir: Path

    @classmethod
    def from_base(cls, base_dir: Path | None = None) -> "AppPaths":
        root = (base_dir or Path(__file__).resolve().parents[2]).resolve()
        config_dir = root / "config"
        assets_dir = root / "assets"
        return cls(
            base_dir=root,
            config_dir=config_dir,
            settings_file=config_dir / "settings.json",
            identity_file=config_dir / "identity.txt",
            secrets_file=config_dir / ".secrets.json",
            data_dir=root / "data",
            logs_dir=root / "logs",
            assets_dir=assets_dir,
            characters_dir=assets_dir / "characters",
            wallpaper_dir=root / "wallpaper",
            desktop_ui_dir=root / "desktop_ui",
        )

    def ensure_directories(self) -> None:
        """Create required runtime directories if they do not exist."""
        for directory in (
            self.config_dir,
            self.data_dir,
            self.logs_dir,
            self.assets_dir,
            self.characters_dir,
            self.characters_dir / "default",
            self.wallpaper_dir,
            self.desktop_ui_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
