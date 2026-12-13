"""Regression tests for the one-shot desktop startup appearance snapshot."""

import pytest


def test_startup_context_resolves_platform_and_theme_once(monkeypatch):
    pytest.importorskip("PySide6.QtCore")

    from ui_.window import startup

    calls = []

    def resolve_theme(application):
        calls.append(application)
        return "light"

    monkeypatch.setattr(startup, "resolve_system_theme", resolve_theme)
    application = object()
    context = startup.resolve_startup_context(
        {
            "theme_preference": "system",
            "visual_theme": "lagoon",
            "language": "fa",
        },
        application,
        platform_name="linux",
    )

    assert calls == [application]
    assert context.platform == "linux"
    assert context.is_linux
    assert not context.is_windows
    assert context.window_decoration == "native"
    assert context.client_surface == "native-rounded-lower-corners"
    assert context.theme_mode == "light"
    assert context.visual_theme == "lagoon"
    assert context.language == "fa"


def test_explicit_theme_does_not_probe_desktop_again(monkeypatch):
    pytest.importorskip("PySide6.QtCore")

    from ui_.window import startup

    def unexpected_probe(_application):
        raise AssertionError("an explicit theme must not trigger OS theme detection")

    monkeypatch.setattr(startup, "resolve_system_theme", unexpected_probe)
    context = startup.resolve_startup_context(
        {
            "theme_preference": "dark",
            "visual_theme": "not-a-theme",
            "language": "xx",
        },
        None,
        platform_name="win32",
    )

    assert context.platform == "windows"
    assert context.is_windows
    assert not context.is_linux
    assert context.window_decoration == "custom"
    assert context.theme_mode == "dark"
    assert context.visual_theme == "violet"
    assert context.language == "en"
