"""Immutable, resolved state for the first desktop frame."""

from __future__ import annotations

from dataclasses import dataclass
import sys
from typing import Any

from ui_.window.design import VISUAL_THEMES
from ui_.window.theme import resolve_system_theme


@dataclass(frozen=True, slots=True)
class StartupContext:
    """One startup-time decision for platform policy and visual preferences.

    The context is resolved after configuration and QApplication initialization,
    then shared by the application bootstrap and the main window. Runtime theme
    or language changes remain separate operations.
    """

    platform: str
    is_linux: bool
    is_windows: bool
    is_macos: bool
    window_decoration: str
    client_surface: str
    theme_preference: str
    theme_mode: str
    visual_theme: str
    language: str


def resolve_startup_context(
    configuration: Any,
    application: Any,
    *,
    platform_name: str | None = None,
) -> StartupContext:
    """Resolve all first-frame policy before the main widget tree is created."""
    raw_platform = str(platform_name or sys.platform).strip().lower()
    is_windows = raw_platform.startswith(("win", "cygwin"))
    is_linux = raw_platform.startswith("linux")
    is_macos = raw_platform == "darwin"

    if is_windows:
        platform = "windows"
    elif is_linux:
        platform = "linux"
    elif is_macos:
        platform = "macos"
    else:
        platform = "other"

    preference = str(configuration.get("theme_preference", "system") or "system")
    if preference not in {"system", "dark", "light"}:
        preference = "system"
    theme_mode = (
        resolve_system_theme(application)
        if preference == "system"
        else preference
    )
    if theme_mode not in {"dark", "light"}:
        theme_mode = "dark"

    selected_visual_theme = str(
        configuration.get("visual_theme", "violet") or "violet"
    )
    visual_theme = (
        selected_visual_theme
        if selected_visual_theme in VISUAL_THEMES
        else "violet"
    )
    selected_language = str(configuration.get("language", "en") or "en")
    language = selected_language if selected_language in {"en", "fa"} else "en"

    return StartupContext(
        platform=platform,
        is_linux=is_linux,
        is_windows=is_windows,
        is_macos=is_macos,
        window_decoration="custom" if is_windows else "native",
        client_surface=(
            "native-rounded-lower-corners" if is_linux else "standard"
        ),
        theme_preference=preference,
        theme_mode=theme_mode,
        visual_theme=visual_theme,
        language=language,
    )
