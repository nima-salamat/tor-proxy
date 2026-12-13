"""Regression tests for the shared application-wide tooltip bubble."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("visual_theme", ["violet", "lagoon", "ember", "glacier"])
def test_shared_tooltip_controller_uses_active_palette(qt_app, mode, visual_theme):
    from PySide6.QtGui import QColor
    from ui_.window.design import desktop_palette
    from ui_.widgets.status_tooltip import StatusTooltipBubble

    bubble = StatusTooltipBubble()
    bubble.set_theme_mode(mode, visual_theme)
    tokens = desktop_palette(mode, visual_theme)

    assert bubble.background_color == QColor(tokens.surface)
    assert bubble.foreground_color == QColor(tokens.text)
    assert bubble.corner_radius >= 8.0
    bubble.deleteLater()
    qt_app.processEvents()


def test_global_tooltip_controller_replaces_native_tooltips_for_every_widget(qt_app):
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QPushButton, QWidget
    from ui_.widgets.status_tooltip import StatusTooltipController

    controller = StatusTooltipController(qt_app)
    owner = QWidget()
    button = QPushButton("Check IP", owner)
    button.setToolTip("Check the public IP observed through the Tor HTTP proxy.")
    owner.resize(360, 90)
    button.setGeometry(10, 10, 120, 32)
    owner.show()

    event = QHelpEvent(
        QEvent.Type.ToolTip,
        QPoint(10, 10),
        button.mapToGlobal(QPoint(10, 10)),
    )
    original_tooltip = button.toolTip()
    assert controller.eventFilter(button, event) is True
    assert controller.bubble.isVisible()
    assert controller.bubble.text == original_tooltip
    # Keep the source widget tooltip intact; the controller consumes the
    # native help event rather than blanking the text and leaving an empty shell.
    assert button.toolTip() == original_tooltip
    from ui_.window.i18n import set_localized_tooltip
    set_localized_tooltip(button, "Updated tooltip after theme or language refresh.")
    assert button.toolTip() == "Updated tooltip after theme or language refresh."
    repeated_event = QHelpEvent(
        QEvent.Type.ToolTip,
        QPoint(10, 10),
        button.mapToGlobal(QPoint(10, 10)),
    )
    assert controller.eventFilter(button, repeated_event) is True
    assert controller.bubble.text == "Updated tooltip after theme or language refresh."
    assert button.toolTip() == "Updated tooltip after theme or language refresh."
    # The custom tooltip must be a child overlay, not a second top-level
    # Qt.ToolTip window whose position is controlled by the compositor.
    assert controller.bubble.parentWidget() is owner
    assert not controller.bubble.isWindow()
    assert owner.rect().contains(controller.bubble.geometry())

    leave = QEvent(QEvent.Type.Leave)
    assert controller.eventFilter(button, leave) is False
    assert not controller.bubble.isVisible()
    assert button.toolTip() == "Updated tooltip after theme or language refresh."

    bubble = controller.bubble
    bubble.hide()
    bubble.setParent(None)
    qt_app.removeEventFilter(controller)
    controller.deleteLater()
    bubble.deleteLater()
    owner.close()
    qt_app.processEvents()


def test_global_tooltip_controller_uses_menu_action_tooltip(qt_app):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QMenu
    from ui_.widgets.status_tooltip import StatusTooltipController

    controller = StatusTooltipController(qt_app)
    menu = QMenu()
    action = menu.addAction("Copy")
    action.setToolTip("Copy the selected value.")
    menu.resize(180, 90)
    menu.show()
    qt_app.processEvents()

    position = menu.actionGeometry(action).center()
    event = QHelpEvent(
        QEvent.Type.ToolTip,
        position,
        menu.mapToGlobal(position),
    )
    assert controller.eventFilter(menu, event) is True
    assert controller.bubble.text == action.toolTip()

    bubble = controller.bubble
    bubble.hide()
    bubble.setParent(None)
    qt_app.removeEventFilter(controller)
    controller.deleteLater()
    bubble.deleteLater()
    menu.close()
    qt_app.processEvents()



def test_long_tooltip_is_bounded_to_its_owner_window(qt_app):
    from PySide6.QtWidgets import QPushButton, QWidget
    from ui_.widgets.status_tooltip import StatusTooltipBubble

    owner = QWidget()
    anchor = QPushButton("Recovery", owner)
    owner.resize(360, 90)
    anchor.setGeometry(150, 28, 36, 36)
    owner.show()
    qt_app.processEvents()

    original = ("Detailed startup diagnostic with stack information. " * 300).strip()

    bubble = StatusTooltipBubble()
    try:
        bubble.show_for(anchor, original)
        qt_app.processEvents()

        assert bubble.isVisible()
        assert len(bubble.text) < len(original)
        assert bubble.text.endswith("…")
        assert bubble.parentWidget() is owner
        assert not bubble.isWindow()
        assert bubble.width() <= max(1, owner.width() - 16)
        assert bubble.height() <= max(1, min(320, owner.height() - 16))
        assert owner.rect().contains(bubble.geometry())
    finally:
        bubble.close()
        owner.close()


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



def test_custom_tooltip_hides_existing_native_qt_tooltip(qt_app, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QHelpEvent
    from PySide6.QtWidgets import QPushButton, QWidget
    import ui_.widgets.status_tooltip as tooltip_module

    native_hide_calls = []

    class NativeTooltipStub:
        @staticmethod
        def hideText():
            native_hide_calls.append(True)

    monkeypatch.setattr(tooltip_module, "QToolTip", NativeTooltipStub)
    controller = tooltip_module.StatusTooltipController(qt_app)
    owner = QWidget()
    button = QPushButton("Connect", owner)
    button.setToolTip("Connect to the verified Tor service.")
    owner.resize(240, 100)
    button.setGeometry(50, 30, 120, 34)
    owner.show()
    qt_app.processEvents()

    event = QHelpEvent(
        QEvent.Type.ToolTip,
        QPoint(10, 10),
        button.mapToGlobal(QPoint(10, 10)),
    )
    original_tooltip = button.toolTip()
    try:
        assert controller.eventFilter(button, event) is True
        assert native_hide_calls == [True]
        assert controller.bubble.isVisible()
        assert controller.bubble.text == original_tooltip
        assert button.toolTip() == original_tooltip
    finally:
        bubble = controller.bubble
        bubble.hide()
        bubble.setParent(None)
        qt_app.removeEventFilter(controller)
        controller.deleteLater()
        bubble.deleteLater()
        owner.close()
        qt_app.processEvents()



def test_tooltip_overlay_uses_active_stacked_page_not_main_window(qt_app):
    from PySide6.QtWidgets import QMainWindow, QPushButton, QStackedWidget, QWidget
    from ui_.widgets.status_tooltip import StatusTooltipBubble

    main_window = QMainWindow()
    stack = QStackedWidget(main_window)
    main_window.setCentralWidget(stack)
    page = QWidget()
    stack.addWidget(page)
    anchor = QPushButton("System Proxy", page)
    anchor.setToolTip("Automatic mode sets the proxy on Tor connection.")
    page.resize(700, 500)
    anchor.setGeometry(250, 220, 180, 34)
    main_window.resize(900, 650)
    main_window.show()
    qt_app.processEvents()

    bubble = StatusTooltipBubble()
    try:
        assert anchor.window() is main_window
        assert StatusTooltipBubble._overlay_parent(anchor) is page
        bubble.show_for(anchor, anchor.toolTip())
        qt_app.processEvents()

        assert bubble.parentWidget() is page
        assert bubble.parentWidget() is not main_window
        assert not bubble.isWindow()
        assert page.rect().contains(bubble.geometry())
        assert bubble.geometry().center().x() >= 0
        assert bubble.geometry().center().y() >= 0
    finally:
        bubble.close()
        main_window.close()
