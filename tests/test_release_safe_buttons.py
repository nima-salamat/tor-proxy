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


def test_home_island_guard_repairs_only_the_original_press_owner(qt_app):
    from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton, QWidget

    from ui import (
        HoverIconButton,
        TopNotificationButton,
        TopStatusButton,
        _HomeIslandMouseReleaseGuard,
        _ReleaseSafeButton,
    )

    panel = QWidget()
    panel.resize(420, 90)
    outside_target = QPushButton("Outside", panel)
    outside_target.setGeometry(0, 0, 70, 32)
    buttons = [
        HoverIconButton("Exit", "fa6s.right-from-bracket", "#ffffff", panel),
        TopNotificationButton(panel),
        _ReleaseSafeButton(panel),
        TopStatusButton(panel),
    ]
    for index, button in enumerate(buttons):
        button.move(80 + index * 80, 20)

    guard = _HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        # Simulate each control owning a real left-button press, then deliver
        # the release to a different widget outside the glass island.
        for button in buttons:
            QTest.mousePress(button, Qt.MouseButton.LeftButton)
            assert button.isDown()

            release = QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(5, 5),
                QPointF(5, 5),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QCoreApplication.sendEvent(outside_target, release)
            qt_app.processEvents()
            assert not button.isDown()

        # An unrelated UngrabMouse must not clear the active button.
        active = buttons[0]
        QTest.mousePress(active, Qt.MouseButton.LeftButton)
        assert active.isDown()
        QCoreApplication.sendEvent(
            outside_target, QEvent(QEvent.Type.UngrabMouse)
        )
        assert active.isDown()

        # Simulate Windows reporting genuine native capture loss. Only the
        # button that owned the active press is reset; unrelated controls stay.
        unrelated = buttons[1]
        unrelated.setDown(True)
        guard.native_capture_lost()
        assert not active.isDown()
        assert unrelated.isDown()
        unrelated.setDown(False)

        # If the OS first delivered release to another widget, native capture
        # loss must finish the queued cleanup rather than cancel and strand it.
        QTest.mousePress(active, Qt.MouseButton.LeftButton)
        assert active.isDown()
        outside_release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            QPointF(5, 5),
            QPointF(5, 5),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QCoreApplication.sendEvent(outside_target, outside_release)
        assert guard._pending_release_button is active
        unrelated.setDown(True)
        guard.native_capture_lost()
        assert not active.isDown()
        assert unrelated.isDown()
        unrelated.setDown(False)
        qt_app.processEvents()

    finally:
        app.removeEventFilter(guard)
        panel.deleteLater()
        qt_app.processEvents()


def test_home_island_guard_never_interferes_with_a_normal_qpushbutton_click(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    from ui import (
        HoverIconButton,
        TopNotificationButton,
        TopStatusButton,
        _HomeIslandMouseReleaseGuard,
        _ReleaseSafeButton,
    )

    panel = QWidget()
    panel.resize(420, 90)
    buttons = [
        HoverIconButton("Exit", "fa6s.right-from-bracket", "#ffffff", panel),
        TopNotificationButton(panel),
        _ReleaseSafeButton(panel),
        TopStatusButton(panel),
    ]
    for index, button in enumerate(buttons):
        button.move(10 + index * 95, 20)

    guard = _HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        for button in buttons:
            clicked = []
            button.clicked.connect(lambda clicked=clicked: clicked.append(True))
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            qt_app.processEvents()
            assert clicked == [True]
            assert not button.isDown()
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
    assert "guard.native_capture_lost()" in source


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
