"""Regression tests for transient mouse-capture loss in the top-bar island."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_all_four_right_island_controls_clear_pressed_state_after_mouse_ungrab(qt_app):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication
    from ui import (
        HoverIconButton,
        TopNotificationButton,
        TopStatusButton,
        _ReleaseSafeButton,
    )

    buttons = [
        HoverIconButton("Exit", "fa6s.right-from-bracket", "#ffffff"),
        TopNotificationButton(),
        _ReleaseSafeButton(),
        TopStatusButton(None),
    ]
    try:
        for button in buttons:
            button.setDown(True)
            assert button.isDown()
            QApplication.sendEvent(button, QEvent(QEvent.Type.UngrabMouse))
            assert not button.isDown()

        # The transient pressed state is independent from a toggle/check state.
        checkable = _ReleaseSafeButton()
        checkable.setCheckable(True)
        checkable.setChecked(True)
        checkable.setDown(True)
        QApplication.sendEvent(checkable, QEvent(QEvent.Type.UngrabMouse))
        assert not checkable.isDown()
        assert checkable.isChecked()
        checkable.deleteLater()
    finally:
        for button in buttons:
            button.deleteLater()
        qt_app.processEvents()


def test_exit_ip_timeout_is_presented_as_retryable_and_never_as_a_direct_fallback(qt_app, monkeypatch):
    from PySide6.QtWidgets import QLabel
    import ui_.window.proxy_window as proxy_window

    logged = []

    class EventLogStub:
        def update_log(self, message, level=None):
            logged.append((message, level))

    host = SimpleNamespace(
        tor_ip_label=QLabel(),
        logs_widget=EventLogStub(),
        _finish_exit_ip_check=lambda: logged.append(("finished", None)),
    )
    monkeypatch.setattr(
        proxy_window,
        "set_localized_text",
        lambda label, message: label.setText(message),
    )

    proxy_window.ProxyWindow._on_exit_ip_failed(
        host,
        "ProxyCheckTimeout: The proxied IP-check request timed out after 2 attempts.",
    )

    assert host.tor_ip_label.text() == "Timed out · Retry the exit-IP check"
    assert logged[0][1] == "warning"
    assert "No direct fallback was attempted." in logged[0][0]
    assert logged[-1] == ("finished", None)
