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


def test_home_island_guard_catches_release_delivered_outside_the_panel(qt_app):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget
    from ui import (
        HoverIconButton,
        TopNotificationButton,
        TopStatusButton,
        _HomeIslandMouseReleaseGuard,
        _ReleaseSafeButton,
    )

    panel = QWidget()
    outside_target = QPushButton("outside panel", panel)
    outside_target.setGeometry(0, 0, 100, 34)
    buttons = [
        HoverIconButton("Exit", "fa6s.right-from-bracket", "#ffffff", panel),
        TopNotificationButton(panel),
        _ReleaseSafeButton(panel),
        TopStatusButton(panel),
    ]
    guard = _HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    app = QApplication.instance()
    app.installEventFilter(guard)

    try:
        # Windows/Qt may deliver the release to the widget under the pointer,
        # not to the button that originally received the press.
        for button in buttons:
            button.setDown(True)
            assert button.isDown()

        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(2, 2),
            QPointF(2, 2),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QCoreApplication.sendEvent(outside_target, release)
        qt_app.processEvents()
        assert all(not button.isDown() for button in buttons)

        # A capture-loss notification sent to another widget must also clear all
        # four controls, not just whichever child happens to receive the event.
        for button in buttons:
            button.setDown(True)
        QCoreApplication.sendEvent(
            outside_target, QEvent(QEvent.Type.UngrabMouse)
        )
        assert all(not button.isDown() for button in buttons)

        # Cleanup after the global release filter must not swallow a normal click.
        clicked = []
        theme_button = buttons[2]
        theme_button.setGeometry(0, 0, 34, 34)
        theme_button.clicked.connect(lambda: clicked.append(True))
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        normal_release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QCoreApplication.sendEvent(theme_button, press)
        QCoreApplication.sendEvent(theme_button, normal_release)
        qt_app.processEvents()
        assert clicked == [True]
        assert not theme_button.isDown()
    finally:
        app.removeEventFilter(guard)
        panel.deleteLater()
        qt_app.processEvents()


def test_window_installs_the_guard_as_an_application_event_filter():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "ui.py").read_text(
        encoding="utf-8"
    )
    assert "self._home_island_mouse_guard = _HomeIslandMouseReleaseGuard(self)" in source
    assert "app.installEventFilter(self._home_island_mouse_guard)" in source
    assert "guard.release_pressed_buttons()" in source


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
