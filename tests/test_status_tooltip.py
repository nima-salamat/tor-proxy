"""Regression tests for the application's single native Qt tooltip path."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_global_tooltip_controller_uses_native_qt_surface(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QPushButton, QWidget
    import ui_.widgets.status_tooltip as tooltip_module

    shown = []
    hidden = []

    class NativeTooltipStub:
        @staticmethod
        def showText(position, text, widget=None):
            shown.append((position, text, widget))

        @staticmethod
        def hideText():
            hidden.append(True)

    monkeypatch.setattr(tooltip_module, "QToolTip", NativeTooltipStub)
    controller = tooltip_module.StatusTooltipController(qt_app)
    owner = QWidget()
    button = QPushButton("System Proxy", owner)
    original = "Automatic mode sets the proxy on Tor connection."
    button.setToolTip(original)
    owner.resize(360, 90)
    button.setGeometry(10, 10, 120, 32)
    owner.show()

    try:
        global_pos = button.mapToGlobal(QPoint(10, 10))
        event = QHelpEvent(QEvent.Type.ToolTip, QPoint(10, 10), global_pos)
        assert controller.eventFilter(button, event) is True
        assert shown == [(global_pos, original, button)]
        assert controller.bubble is None
        assert button.toolTip() == original

        updated = "Updated localized tooltip."
        from ui_.window.i18n import set_localized_tooltip
        set_localized_tooltip(button, updated)
        event = QHelpEvent(QEvent.Type.ToolTip, QPoint(10, 10), global_pos)
        assert controller.eventFilter(button, event) is True
        assert shown[-1] == (global_pos, updated, button)
        assert len(shown) == 2
        assert button.toolTip() == updated

        leave = QEvent(QEvent.Type.Leave)
        assert controller.eventFilter(button, leave) is False
        assert hidden
    finally:
        qt_app.removeEventFilter(controller)
        controller.deleteLater()
        owner.close()
        qt_app.processEvents()


def test_global_tooltip_controller_uses_menu_action_tooltip(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QMenu
    import ui_.widgets.status_tooltip as tooltip_module

    shown = []

    class NativeTooltipStub:
        @staticmethod
        def showText(position, text, widget=None):
            shown.append((position, text, widget))

        @staticmethod
        def hideText():
            return None

    monkeypatch.setattr(tooltip_module, "QToolTip", NativeTooltipStub)
    controller = tooltip_module.StatusTooltipController(qt_app)
    menu = QMenu()
    action = menu.addAction("Copy")
    action.setToolTip("Copy the selected value.")
    menu.resize(180, 90)
    menu.show()
    qt_app.processEvents()

    try:
        position = menu.actionGeometry(action).center()
        event = QHelpEvent(
            QEvent.Type.ToolTip,
            position,
            menu.mapToGlobal(position),
        )
        assert controller.eventFilter(menu, event) is True
        assert shown[-1][1] == action.toolTip()
        assert shown[-1][2] is menu
        assert controller.bubble is None
    finally:
        qt_app.removeEventFilter(controller)
        controller.deleteLater()
        menu.close()
        qt_app.processEvents()


def test_global_tooltip_hides_stale_text_when_next_widget_has_no_tooltip(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QPushButton, QWidget
    import ui_.widgets.status_tooltip as tooltip_module

    shown = []
    hidden = []

    class NativeTooltipStub:
        @staticmethod
        def showText(position, text, widget=None):
            shown.append((position, text, widget))

        @staticmethod
        def hideText():
            hidden.append(True)

    monkeypatch.setattr(tooltip_module, "QToolTip", NativeTooltipStub)
    controller = tooltip_module.StatusTooltipController(qt_app)
    owner = QWidget()
    owner.resize(320, 100)
    described = QPushButton("Described", owner)
    undescribed = QPushButton("Undescribed", owner)
    described.setGeometry(8, 8, 130, 32)
    undescribed.setGeometry(150, 8, 150, 32)
    described.setToolTip("Helpful explanation.")
    owner.show()
    qt_app.processEvents()

    try:
        first_pos = described.mapToGlobal(QPoint(8, 8))
        first = QHelpEvent(QEvent.Type.ToolTip, QPoint(8, 8), first_pos)
        assert controller.eventFilter(described, first) is True
        assert shown[-1][1] == "Helpful explanation."

        second_pos = undescribed.mapToGlobal(QPoint(8, 8))
        second = QHelpEvent(QEvent.Type.ToolTip, QPoint(8, 8), second_pos)
        assert controller.eventFilter(undescribed, second) is True
        assert hidden
        assert controller._active_widget is None

        deactivate = QEvent(QEvent.Type.ApplicationDeactivate)
        assert controller.eventFilter(qt_app, deactivate) is False
        assert len(hidden) >= 2
    finally:
        qt_app.removeEventFilter(controller)
        controller.deleteLater()
        owner.close()
        qt_app.processEvents()


def test_menu_tooltip_falls_back_to_action_status_tip(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QMenu
    import ui_.widgets.status_tooltip as tooltip_module

    shown = []

    class NativeTooltipStub:
        @staticmethod
        def showText(position, text, widget=None):
            shown.append((position, text, widget))

        @staticmethod
        def hideText():
            return None

    monkeypatch.setattr(tooltip_module, "QToolTip", NativeTooltipStub)
    controller = tooltip_module.StatusTooltipController(qt_app)
    menu = QMenu()
    action = menu.addAction("Open")
    action.setStatusTip("Open the selected page.")
    menu.resize(180, 90)
    menu.show()
    qt_app.processEvents()

    try:
        position = menu.actionGeometry(action).center()
        event = QHelpEvent(
            QEvent.Type.ToolTip,
            position,
            menu.mapToGlobal(position),
        )
        assert controller.eventFilter(menu, event) is True
        assert shown[-1][1] == "Open the selected page."
    finally:
        qt_app.removeEventFilter(controller)
        controller.deleteLater()
        menu.close()
        qt_app.processEvents()


def test_menu_prefers_explicit_tooltip_over_status_tip(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QMenu
    import ui_.widgets.status_tooltip as tooltip_module

    shown = []

    class NativeTooltipStub:
        @staticmethod
        def showText(position, text, widget=None):
            shown.append((position, text, widget))

        @staticmethod
        def hideText():
            return None

    monkeypatch.setattr(tooltip_module, "QToolTip", NativeTooltipStub)
    controller = tooltip_module.StatusTooltipController(qt_app)
    menu = QMenu()
    action = menu.addAction("Open")
    action.setToolTip("Detailed action help.")
    action.setStatusTip("Short status hint.")
    menu.resize(180, 90)
    menu.show()
    qt_app.processEvents()

    try:
        position = menu.actionGeometry(action).center()
        event = QHelpEvent(
            QEvent.Type.ToolTip,
            position,
            menu.mapToGlobal(position),
        )
        assert controller.eventFilter(menu, event) is True
        assert shown[-1][1] == "Detailed action help."
    finally:
        qt_app.removeEventFilter(controller)
        controller.deleteLater()
        menu.close()
        qt_app.processEvents()


def test_status_tooltip_controller_is_installed_only_once(qt_app):
    from ui_.widgets.status_tooltip import install_status_tooltip_controller

    first = install_status_tooltip_controller(qt_app, "light", "lagoon")
    second = install_status_tooltip_controller(qt_app, "dark", "ember")

    assert first is second
    assert getattr(qt_app, "_torproxy_tooltip_controller") is first
    assert first._mode == "dark"
    assert first._visual_theme == "ember"


def test_startup_recovery_tooltip_does_not_expose_unbounded_diagnostics(qt_app):
    from PySide6.QtWidgets import QToolButton
    from ui_.window.proxy_window import ProxyWindow

    button = QToolButton()
    reason = "Traceback (most recent call last):\n" + ("diagnostic detail " * 500)
    host = type("StartupHost", (), {})()
    bundle_button = QToolButton()
    host.btn_retry_startup = button
    host.btn_install_bundle = bundle_button
    host._refresh_startup_action_icon = lambda: None

    ProxyWindow._set_startup_action_mode(host, "install_bundle", reason)

    assert getattr(button, "_torproxy_i18n_source_toolTip", None) == "Retry startup checks"
    assert getattr(
        bundle_button, "_torproxy_i18n_source_toolTip", None
    ) == "Install a Tor Expert Bundle from Updates"
    assert "Traceback" not in button.toolTip()
    assert "diagnostic detail" not in button.toolTip()
    assert "Traceback" not in bundle_button.toolTip()
    assert not button.isHidden()
    assert not bundle_button.isHidden()
    button.deleteLater()
    bundle_button.deleteLater()
    qt_app.processEvents()
