"""Resolve desktop appearance and motion preferences for TorProxy."""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys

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


def system_animations_enabled(platform: str | None = None) -> bool:
    """Return whether the OS permits motion effects; unknown means no animation.

    The preference is queried when the theme changes, so enabling Reduce Motion
    while TorProxy is running is respected without restarting the application.
    """
    current_platform = platform or sys.platform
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


def resolve_system_theme(app=None) -> str:
    """Return dark or light using Qt's native platform color scheme.

    Qt 6.5+ reports desktop appearance through QStyleHints and emits
    colorSchemeChanged when the OS theme changes. If a platform plugin cannot
    report a scheme, use its current window palette as a conservative fallback.
    """
    app = app or QGuiApplication.instance()
    if app is None:
        return "light"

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
