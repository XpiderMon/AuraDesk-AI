"""Configuration package for settings, identity, secrets, paths, and logging."""

from backend.config.identity import IdentityManager, IdentityProfile, parse_identity_text
from backend.config.logging_config import RingBufferHandler, configure_logging
from backend.config.paths import AppPaths
from backend.config.secrets import SecretsManager, mask_secret
from backend.config.settings import Settings, SettingsManager

__all__ = [
    "AppPaths",
    "IdentityManager",
    "IdentityProfile",
    "RingBufferHandler",
    "SecretsManager",
    "Settings",
    "SettingsManager",
    "configure_logging",
    "mask_secret",
    "parse_identity_text",
]
