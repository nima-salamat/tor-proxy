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


def test_ungrab_mouse_does_not_fake_a_physical_release(qt_app):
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
            QApplication.sendEvent(button, QEvent(QEvent.Type.UngrabMouse))
            # Losing capture is not itself proof that the user released the
            # physical mouse button. The outside-panel monitor handles that.
            assert button.isDown()
            button.setDown(False)

        checkable = _ReleaseSafeButton()
        checkable.setCheckable(True)
        checkable.setChecked(True)
        checkable.setDown(True)
        QApplication.sendEvent(checkable, QEvent(QEvent.Type.UngrabMouse))
        assert checkable.isDown()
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
        button.setGeometry(80 + index * 80, 20, 70, 34)

    guard = _HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    guard.set_panel(panel)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        # Simulate each control owning a real left-button press, then deliver
        # the release to a different widget outside the island.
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

        guard.native_capture_lost()
        assert not active.isDown()

    finally:
        app.removeEventFilter(guard)
        panel.deleteLater()
        qt_app.processEvents()


def test_cursor_boundary_matches_the_glass_island_capsule(qt_app, monkeypatch):
    import ui
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget

    panel = QWidget()
    panel.resize(240, 70)
    panel.show()
    qt_app.processEvents()

    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_panel(panel)
    try:
        # This point is inside the widget rectangle but outside the capsule's
        # painted rounded corner.
        corner = panel.mapToGlobal(QPoint(1, 1))
        monkeypatch.setattr(guard, "_cursor_position", lambda: corner)
        assert guard._cursor_outside_panel()

        center = panel.mapToGlobal(QPoint(120, 35))
        monkeypatch.setattr(guard, "_cursor_position", lambda: center)
        assert not guard._cursor_outside_panel()
    finally:
        panel.deleteLater()
        qt_app.processEvents()


def test_release_outside_panel_clears_pressed_and_hover_colors(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QWidget
    import ui

    panel = QWidget()
    panel.resize(420, 90)
    buttons = [
        ui.HoverIconButton("Exit", "fa6s.right-from-bracket", "#ffffff", panel),
        ui.TopNotificationButton(panel),
        ui._ReleaseSafeButton(panel),
        ui.TopStatusButton(panel),
    ]
    for index, button in enumerate(buttons):
        button.setGeometry(10 + index * 100, 20, 80, 34)

    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    guard.set_panel(panel)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        # Simulate Qt having missed Leave for every control in the glass island.
        for button in buttons:
            button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
        buttons[0]._set_hovered(True)
        assert buttons[0]._hovered

        pressed = buttons[0]
        pressed.setDown(True)
        guard._pressed_button = pressed
        monkeypatch.setattr(guard, "_cursor_outside_panel", lambda: True)

        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            pressed.rect().center(),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        guard.eventFilter(pressed, release)
        qt_app.processEvents()

        assert not pressed.isDown()
        assert not buttons[0]._hovered
        assert all(
            not button.testAttribute(Qt.WidgetAttribute.WA_UnderMouse)
            for button in buttons
        )
    finally:
        app.removeEventFilter(guard)
        guard._native_poll_timer.stop()
        guard._release_timer.stop()
        panel.deleteLater()
        qt_app.processEvents()


def test_windows_poll_repairs_release_outside_the_entire_application(qt_app, monkeypatch):
    import ui
    from PySide6.QtWidgets import QApplication, QWidget

    monkeypatch.setattr(ui, "IS_WINDOWS", True)
    panel = QWidget()
    panel.resize(240, 70)
    button = ui._ReleaseSafeButton(panel)
    button.setGeometry(10, 10, 80, 34)
    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons((button,))
    guard.set_panel(panel)
    panel.show()
    qt_app.processEvents()

    try:
        # Simulate a mouse press followed by leaving the application entirely.
        button.setDown(True)
        guard._pressed_button = button
        monkeypatch.setattr(guard, "_cursor_outside_panel", lambda: True)
        monkeypatch.setattr(guard, "_left_button_is_down", lambda: False)

        guard._poll_native_release_state()
        assert guard._pending_release_button is button
        assert button.isDown()

        # Once the grace period expires, the physically released button resets.
        guard._finish_pending_release()
        assert guard._pressed_button is None
        assert not button.isDown()
    finally:
        guard._native_poll_timer.stop()
        panel.deleteLater()
        qt_app.processEvents()


def test_windows_poll_does_not_cancel_a_press_released_inside_the_island(qt_app, monkeypatch):
    import ui
    from PySide6.QtWidgets import QWidget

    monkeypatch.setattr(ui, "IS_WINDOWS", True)
    panel = QWidget()
    panel.resize(240, 70)
    button = ui._ReleaseSafeButton(panel)
    button.setGeometry(10, 10, 80, 34)
    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons((button,))
    guard.set_panel(panel)

    try:
        button.setDown(True)
        guard._pressed_button = button
        monkeypatch.setattr(guard, "_cursor_outside_panel", lambda: False)
        monkeypatch.setattr(guard, "_left_button_is_down", lambda: False)

        guard._poll_native_release_state()
        assert guard._pending_release_button is None
        assert button.isDown()
    finally:
        guard._native_poll_timer.stop()
        panel.deleteLater()
        qt_app.processEvents()


def test_all_home_island_controls_use_keyboard_only_focus_color(qt_app):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QFocusEvent
    from PySide6.QtWidgets import QWidget
    from ui import HoverIconButton, TopNotificationButton, TopStatusButton, _ReleaseSafeButton

    parent = QWidget()
    buttons = [
        HoverIconButton("Exit", "fa6s.right-from-bracket", "#ff5555", parent),
        TopNotificationButton(parent),
        _ReleaseSafeButton(parent),
        TopStatusButton(parent),
    ]
    try:
        for button in buttons:
            button.focusInEvent(
                QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason)
            )
            assert button.property("keyboardFocus") is False

            button.focusInEvent(
                QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason)
            )
            assert button.property("keyboardFocus") is True

            button.focusOutEvent(
                QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason)
            )
            assert button.property("keyboardFocus") is False
    finally:
        parent.deleteLater()
        qt_app.processEvents()


def test_home_island_styles_do_not_use_mouse_focus_pseudo_state():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "ui.py").read_text(
        encoding="utf-8"
    )
    panel_styles = source[
        source.index("QWidget#menuBarCorner QPushButton#globalState {{"):
        source.index("QWidget#customTitleBar {{")
    ]
    assert "QPushButton#globalState:focus" not in panel_styles
    assert "QPushButton#notificationButton:focus" not in panel_styles
    assert "QPushButton#themeToggle:focus" not in panel_styles
    assert panel_styles.count('[keyboardFocus="true"]') == 3


land."""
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


def test_ungrab_mouse_does_not_fake_a_physical_release(qt_app):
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
            QApplication.sendEvent(button, QEvent(QEvent.Type.UngrabMouse))
            # Losing capture is not itself proof that the user released the
            # physical mouse button. The outside-panel monitor handles that.
            assert button.isDown()
            button.setDown(False)

        checkable = _ReleaseSafeButton()
        checkable.setCheckable(True)
        checkable.setChecked(True)
        checkable.setDown(True)
        QApplication.sendEvent(checkable, QEvent(QEvent.Type.UngrabMouse))
        assert checkable.isDown()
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
        button.setGeometry(80 + index * 80, 20, 70, 34)

    guard = _HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    guard.set_panel(panel)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        # Simulate each control owning a real left-button press, then deliver
        # the release to a different widget outside the island.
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

        guard.native_capture_lost()
        assert not active.isDown()

    finally:
        app.removeEventFilter(guard)
        panel.deleteLater()
        qt_app.processEvents()


def test_cursor_boundary_matches_the_glass_island_capsule(qt_app, monkeypatch):
    import ui
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QWidget

    panel = QWidget()
    panel.resize(240, 70)
    panel.show()
    qt_app.processEvents()

    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_panel(panel)
    try:
        # This point is inside the widget rectangle but outside the capsule's
        # painted rounded corner.
        corner = panel.mapToGlobal(QPoint(1, 1))
        monkeypatch.setattr(guard, "_cursor_position", lambda: corner)
        assert guard._cursor_outside_panel()

        center = panel.mapToGlobal(QPoint(120, 35))
        monkeypatch.setattr(guard, "_cursor_position", lambda: center)
        assert not guard._cursor_outside_panel()
    finally:
        panel.deleteLater()
        qt_app.processEvents()


def test_release_outside_panel_clears_pressed_and_hover_colors(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication, QWidget
    import ui

    panel = QWidget()
    panel.resize(420, 90)
    buttons = [
        ui.HoverIconButton("Exit", "fa6s.right-from-bracket", "#ffffff", panel),
        ui.TopNotificationButton(panel),
        ui._ReleaseSafeButton(panel),
        ui.TopStatusButton(panel),
    ]
    for index, button in enumerate(buttons):
        button.setGeometry(10 + index * 100, 20, 80, 34)

    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    guard.set_panel(panel)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        # Simulate Qt having missed Leave for every control in the glass island.
        for button in buttons:
            button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, True)
        buttons[0]._set_hovered(True)
        assert buttons[0]._hovered

        pressed = buttons[0]
        pressed.setDown(True)
        guard._pressed_button = pressed
        monkeypatch.setattr(guard, "_cursor_outside_panel", lambda: True)

        release = QMouseEvent(
            QEvent.Type.MouseButtonRelease,
            pressed.rect().center(),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        guard.eventFilter(pressed, release)
        qt_app.processEvents()

        assert not pressed.isDown()
        assert not buttons[0]._hovered
        assert all(
            not button.testAttribute(Qt.WidgetAttribute.WA_UnderMouse)
            for button in buttons
        )
    finally:
        app.removeEventFilter(guard)
        guard._native_poll_timer.stop()
        guard._release_timer.stop()
        panel.deleteLater()
        qt_app.processEvents()


def test_windows_poll_repairs_release_outside_the_entire_application(qt_app, monkeypatch):
    import ui
    from PySide6.QtWidgets import QApplication, QWidget

    monkeypatch.setattr(ui, "IS_WINDOWS", True)
    panel = QWidget()
    panel.resize(240, 70)
    button = ui._ReleaseSafeButton(panel)
    button.setGeometry(10, 10, 80, 34)
    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons((button,))
    guard.set_panel(panel)
    panel.show()
    qt_app.processEvents()

    try:
        # Simulate a mouse press followed by leaving the application entirely.
        button.setDown(True)
        guard._pressed_button = button
        monkeypatch.setattr(guard, "_cursor_outside_panel", lambda: True)
        monkeypatch.setattr(guard, "_left_button_is_down", lambda: False)

        guard._poll_native_release_state()
        assert guard._pending_release_button is button
        assert button.isDown()

        # Once the grace period expires, the physically released button resets.
        guard._finish_pending_release()
        assert guard._pressed_button is None
        assert not button.isDown()
    finally:
        guard._native_poll_timer.stop()
        panel.deleteLater()
        qt_app.processEvents()


def test_windows_poll_does_not_cancel_a_press_released_inside_the_island(qt_app, monkeypatch):
    import ui
    from PySide6.QtWidgets import QWidget

    monkeypatch.setattr(ui, "IS_WINDOWS", True)
    panel = QWidget()
    panel.resize(240, 70)
    button = ui._ReleaseSafeButton(panel)
    button.setGeometry(10, 10, 80, 34)
    guard = ui._HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons((button,))
    guard.set_panel(panel)

    try:
        button.setDown(True)
        guard._pressed_button = button
        monkeypatch.setattr(guard, "_cursor_outside_panel", lambda: False)
        monkeypatch.setattr(guard, "_left_button_is_down", lambda: False)

        guard._poll_native_release_state()
        assert guard._pending_release_button is None
        assert button.isDown()
    finally:
        guard._native_poll_timer.stop()
        panel.deleteLater()
        qt_app.processEvents()


def test_exit_focus_color_is_reserved_for_keyboard_navigation(qt_app):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QFocusEvent
    from PySide6.QtWidgets import QWidget
    from ui import HoverIconButton

    parent = QWidget()
    button = HoverIconButton(
        "Exit", "fa6s.right-from-bracket", "#ff5555", parent
    )
    try:
        button.focusInEvent(
            QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason)
        )
        assert not button.property("keyboardFocus")

        button.focusInEvent(
            QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason)
        )
        assert button.property("keyboardFocus")

        button.focusOutEvent(
            QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason)
        )
        assert not button.property("keyboardFocus")
    finally:
        parent.deleteLater()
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
        button.setGeometry(10 + index * 100, 20, 80, 34)

    guard = _HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    guard.set_panel(panel)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        for button in buttons:
            clicked = []
            button.clicked.connect(lambda clicked=clicked: clicked.append(True))
            QTest.mouseClick(
                button,
                Qt.MouseButton.LeftButton,
                pos=button.rect().center(),
            )
            qt_app.processEvents()
            assert clicked == [True]
            assert not button.isDown()
    finally:
        app.removeEventFilter(guard)
        guard._native_poll_timer.stop()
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
    assert "self._home_island_mouse_guard.set_panel(corner)" in source
    assert "GetAsyncKeyState" in source
    assert "button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)" in source
    assert "self._clear_panel_hover_state()" in source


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

    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QFocusEvent
    from PySide6.QtWidgets import QWidget
    from ui import HoverIconButton

    parent = QWidget()
    button = HoverIconButton(
        "Exit", "fa6s.right-from-bracket", "#ff5555", parent
    )
    try:
        button.focusInEvent(
            QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason)
        )
        assert not button.property("keyboardFocus")

        button.focusInEvent(
            QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason)
        )
        assert button.property("keyboardFocus")

        button.focusOutEvent(
            QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.OtherFocusReason)
        )
        assert not button.property("keyboardFocus")
    finally:
        parent.deleteLater()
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
        button.setGeometry(10 + index * 100, 20, 80, 34)

    guard = _HomeIslandMouseReleaseGuard(panel)
    guard.set_buttons(buttons)
    guard.set_panel(panel)
    app = QApplication.instance()
    app.installEventFilter(guard)
    panel.show()
    qt_app.processEvents()

    try:
        for button in buttons:
            clicked = []
            button.clicked.connect(lambda clicked=clicked: clicked.append(True))
            QTest.mouseClick(
                button,
                Qt.MouseButton.LeftButton,
                pos=button.rect().center(),
            )
            qt_app.processEvents()
            assert clicked == [True]
            assert not button.isDown()
    finally:
        app.removeEventFilter(guard)
        guard._native_poll_timer.stop()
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
    assert "self._home_island_mouse_guard.set_panel(corner)" in source
    assert "GetAsyncKeyState" in source
    assert "button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)" in source
    assert "self._clear_panel_hover_state()" in source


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
