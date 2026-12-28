"""Resolve desktop appearance and motion preferences for TorProxy."""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import threading
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QPalette


def _windows_animations_enabled() -> bool:
    """Read the Windows client-area animation setting, including Accessibility."""
    try:
        enabled = ctypes.c_int()
        result = ctypes.windll.user32.SystemParametersInfoW(
            0x1042, 0, ctypes.byref(enabled), 0
        )
        return bool(result and enabled.value)
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _read_desktop_setting(command: list[str]) -> str:
    """Read one desktop preference without blocking the UI for long."""
    try:
        if not command or shutil.which(command[0]) is None:
            return ""
        result = subprocess.run(
            command, check=False, capture_output=True, text=True, timeout=0.4
        )
        if result.returncode == 0:
            return result.stdout.strip().strip("'").strip('"').lower()
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return ""


_SYSTEM_ANIMATION_CACHE_LOCK = threading.Lock()
_SYSTEM_ANIMATION_CACHE: dict[str, tuple[bool, float]] = {}
_SYSTEM_ANIMATION_REFRESH_PENDING: set[str] = set()
_SYSTEM_ANIMATION_CACHE_TTL_SECONDS = 2.0


def _detect_system_animations_enabled(current_platform: str) -> bool:
    """Read the real desktop motion preference; this may invoke a slow OS command."""
    if current_platform == "win32":
        return _windows_animations_enabled()

    if current_platform == "darwin":
        try:
            from AppKit import NSWorkspace  # type: ignore[import-not-found]

            return not bool(
                NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()
            )
        except (ImportError, AttributeError, RuntimeError):
            preference = _read_desktop_setting(
                ["defaults", "read", "com.apple.universalaccess", "reduceMotion"]
            )
            if preference in {"1", "true", "yes"}:
                return False
            if preference in {"0", "false", "no"}:
                return True
            return False

    if current_platform.startswith("linux"):
        gtk_override = os.environ.get("GTK_ENABLE_ANIMATIONS", "").strip().lower()
        if gtk_override in {"0", "false", "no"}:
            return False
        if gtk_override in {"1", "true", "yes"}:
            return True

        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
        if "KDE" in desktop or os.environ.get("KDE_FULL_SESSION"):
            # KDE's own setting is authoritative even when gsettings is also
            # installed and reports a different GNOME compatibility value.
            for reader in ("kreadconfig6", "kreadconfig5"):
                factor = _read_desktop_setting(
                    [reader, "--file", "kdeglobals", "--group", "KDE", "--key", "AnimationDurationFactor"]
                )
                if factor:
                    try:
                        return float(factor) > 0
                    except ValueError:
                        continue

        gnome_setting = _read_desktop_setting(
            ["gsettings", "get", "org.gnome.desktop.interface", "enable-animations"]
        )
        if gnome_setting in {"true", "1", "yes"}:
            return True
        if gnome_setting in {"false", "0", "no"}:
            return False
        # Prefer the reduced-motion-safe behavior when the desktop setting
        # cannot be read, rather than forcing an animation on the user.
        return False

    return False


def _refresh_system_animations_enabled_async(current_platform: str) -> None:
    """Refresh the OS motion setting off the GUI thread, without duplicate probes."""
    with _SYSTEM_ANIMATION_CACHE_LOCK:
        if current_platform in _SYSTEM_ANIMATION_REFRESH_PENDING:
            return
        _SYSTEM_ANIMATION_REFRESH_PENDING.add(current_platform)

    def refresh() -> None:
        enabled = False
        try:
            enabled = _detect_system_animations_enabled(current_platform)
        except Exception:
            # Unknown motion settings retain the reduced-motion-safe behavior.
            pass
        with _SYSTEM_ANIMATION_CACHE_LOCK:
            _SYSTEM_ANIMATION_CACHE[current_platform] = (
                bool(enabled), time.monotonic()
            )
            _SYSTEM_ANIMATION_REFRESH_PENDING.discard(current_platform)

    worker = threading.Thread(
        target=refresh,
        name="torproxy-motion-preference",
        daemon=True,
    )
    try:
        worker.start()
    except RuntimeError:
        with _SYSTEM_ANIMATION_CACHE_LOCK:
            _SYSTEM_ANIMATION_REFRESH_PENDING.discard(current_platform)


def prefetch_system_animations_enabled() -> None:
    """Start loading Reduce Motion in the background before the user requests a transition."""
    _refresh_system_animations_enabled_async(sys.platform)


def system_animations_enabled(platform: str | None = None) -> bool:
    """Return the cached OS motion preference without blocking the GUI thread.

    Explicit platform arguments remain synchronous for diagnostics and tests.
    The live application uses the cached value; the first read is conservative
    until the background probe completes. Stale values refresh in the background
    and fail closed (animations disabled) until the fresh preference is available.
    """
    if platform is not None:
        return _detect_system_animations_enabled(platform)

    current_platform = sys.platform
    now = time.monotonic()
    with _SYSTEM_ANIMATION_CACHE_LOCK:
        cached = _SYSTEM_ANIMATION_CACHE.get(current_platform)

    if cached is None:
        _refresh_system_animations_enabled_async(current_platform)
        return False

    enabled, checked_at = cached
    if now - checked_at >= _SYSTEM_ANIMATION_CACHE_TTL_SECONDS:
        _refresh_system_animations_enabled_async(current_platform)
        # A stale "enabled" value must never animate after the user has turned
        # desktop motion off. Stay conservative until the background refresh lands.
        return False
    return bool(enabled)


def system_animations_enabled_live() -> bool:
    """Return the last known motion preference while refreshing stale values.

    Long-running decorative effects poll this helper so desktop Reduce Motion
    changes are picked up without restarting the application. While a background
    probe is in flight, the last known value is retained to avoid a periodic
    stop/start flicker at the cache TTL boundary. A missing first value remains
    fail-closed until the first probe completes.
    """
    current_platform = sys.platform
    now = time.monotonic()
    with _SYSTEM_ANIMATION_CACHE_LOCK:
        cached = _SYSTEM_ANIMATION_CACHE.get(current_platform)

    if cached is None:
        _refresh_system_animations_enabled_async(current_platform)
        return False

    enabled, checked_at = cached
    if now - checked_at >= _SYSTEM_ANIMATION_CACHE_TTL_SECONDS:
        _refresh_system_animations_enabled_async(current_platform)
    return bool(enabled)


def system_animations_enabled_for_status() -> bool:
    """Compatibility wrapper for the persistent Tor status indicator."""
    return system_animations_enabled_live()


def _windows_application_theme() -> str:
    """Read Windows' actual AppsUseLightTheme value when Qt reports Unknown."""
    try:
        import winreg
    except ImportError:
        return ""

    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _value_type = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return "light" if int(value) != 0 else "dark"
    except (OSError, TypeError, ValueError, OverflowError):
        return ""


def resolve_system_theme(app=None) -> str:
    """Resolve the OS appearance without reading TorProxy's own themed palette.

    Qt 6.5+ reports desktop appearance through QStyleHints. When a platform
    plugin reports Unknown, Windows' native AppsUseLightTheme registry value is
    authoritative; only then do we fall back to the application palette.
    """
    app = app or QGuiApplication.instance()
    if app is None:
        return "light"

    # AppsUseLightTheme is the setting Windows applies specifically to
    # applications. Read it first because QApplication's palette may already
    # contain TorProxy's own dark/light stylesheet rather than the OS palette.
    if sys.platform == "win32":
        native_mode = _windows_application_theme()
        if native_mode:
            return native_mode

    try:
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return "dark"
        if scheme == Qt.ColorScheme.Light:
            return "light"
    except (AttributeError, RuntimeError, TypeError):
        pass

    try:
        window_color = app.palette().color(QPalette.ColorRole.Window)
        return "dark" if window_color.lightness() < 128 else "light"
    except (AttributeError, RuntimeError, TypeError):
        return "light"
