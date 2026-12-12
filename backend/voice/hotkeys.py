"""Configurable global keyboard shortcut listener for Push-to-Talk and Stop Speaking."""

from __future__ import annotations

import asyncio
import logging
from threading import Lock
from typing import Callable

logger = logging.getLogger(__name__)


def normalize_key_name(key_obj) -> str:
    """Convert a pynput Key or KeyCode into a normalized uppercase token (e.g. 'F8', 'SPACE', 'A')."""
    name = getattr(key_obj, "name", None)
    if name:
        return str(name).strip().upper()
    char = getattr(key_obj, "char", None)
    if char:
        return str(char).strip().upper()
    return str(key_obj).strip().upper()


class HotkeyManager:
    """Listens globally for configurable Push-to-Talk (hold) and Stop-Speaking (tap) keys."""

    def __init__(
        self,
        get_keys: Callable[[], tuple[bool, str, str]],
        on_ptt_press: Callable[[], asyncio.Future | object],
        on_ptt_release: Callable[[], asyncio.Future | object],
        on_stop_press: Callable[[], asyncio.Future | object],
    ) -> None:
        self._get_keys = get_keys
        self._on_ptt_press = on_ptt_press
        self._on_ptt_release = on_ptt_release
        self._on_stop_press = on_stop_press
        self._loop: asyncio.AbstractEventLoop | None = None
        self._listener = None
        self._ptt_held = False
        self._lock = Lock()

    @property
    def is_running(self) -> bool:
        return self._listener is not None

    def start(self, loop: asyncio.AbstractEventLoop) -> bool:
        with self._lock:
            if self._listener is not None:
                return True
            self._loop = loop
            try:
                from pynput import keyboard

                self._listener = keyboard.Listener(
                    on_press=self._handle_press,
                    on_release=self._handle_release,
                )
                self._listener.daemon = True
                self._listener.start()
                logger.info("Global Push-to-Talk hotkey listener started")
                return True
            except Exception as exc:
                logger.warning("Global hotkey listener unavailable: %s", exc)
                self._listener = None
                return False

    def stop(self) -> None:
        with self._lock:
            listener = self._listener
            self._listener = None
            self._ptt_held = False
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass
            logger.info("Global Push-to-Talk hotkey listener stopped")

    def _schedule(self, coro_factory: Callable[[], object]) -> None:
        if self._loop is None or self._loop.is_closed():
            return
        try:
            coro = coro_factory()
            if asyncio.iscoroutine(coro):
                asyncio.run_coroutine_threadsafe(coro, self._loop)
        except Exception as exc:
            logger.warning("Failed to schedule hotkey callback: %s", exc)

    def _handle_press(self, key) -> None:
        enabled, ptt_key, stop_key = self._get_keys()
        if not enabled:
            return
        token = normalize_key_name(key)
        if token == ptt_key.strip().upper():
            with self._lock:
                if self._ptt_held:
                    return  # Ignore OS auto-repeat while key is held
                self._ptt_held = True
            self._schedule(self._on_ptt_press)
        elif token == stop_key.strip().upper():
            self._schedule(self._on_stop_press)

    def _handle_release(self, key) -> None:
        _, ptt_key, _ = self._get_keys()
        token = normalize_key_name(key)
        if token == ptt_key.strip().upper():
            should_trigger = False
            with self._lock:
                if self._ptt_held:
                    self._ptt_held = False
                    should_trigger = True
            if should_trigger:
                self._schedule(self._on_ptt_release)
