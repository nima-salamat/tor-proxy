"""Platform policy tests for the main window's outer frame and client surface."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_custom_window_frame_overlay_is_only_created_for_windows(qt_app, monkeypatch):
    from PySide6.QtWidgets import QWidget

    import ui

    parent = QWidget()
    try:
        monkeypatch.setattr(ui, "IS_WINDOWS", False)
        assert ui.Window._create_window_frame_overlay(parent) is None

        monkeypatch.setattr(ui, "IS_WINDOWS", True)
        overlay = ui.Window._create_window_frame_overlay(parent)
        assert isinstance(overlay, ui.WindowFrameOverlay)
        overlay.deleteLater()
        qt_app.processEvents()
    finally:
        parent.deleteLater()
        qt_app.processEvents()


def test_custom_window_frame_border_application_is_a_linux_noop(monkeypatch):
    from types import SimpleNamespace

    import ui

    calls = []

    class OverlayStub:
        def set_border(self, *args, **kwargs):
            calls.append((args, kwargs))

    monkeypatch.setattr(ui, "IS_WINDOWS", False)
    window = SimpleNamespace(window_frame_overlay=OverlayStub())

    ui.Window._apply_window_frame_border(window, force_native=True)

    assert calls == []


def test_window_border_thickness_setting_is_hidden_on_linux(qt_app, monkeypatch):
    from PySide6.QtWidgets import QFrame

    import ui_.window.setting_window as setting_window_module

    monkeypatch.setattr(setting_window_module, "IS_WINDOWS", False)
    settings = setting_window_module.SettingWindow()
    try:
        border_row = settings.findChild(QFrame, "windowBorderRow")
        assert border_row is not None
        assert border_row.isHidden()
    finally:
        settings.close()
        settings.deleteLater()
        qt_app.processEvents()


def test_linux_native_window_keeps_system_decorations_and_enables_alpha(qt_app, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMainWindow

    import ui

    window = QMainWindow()
    try:
        monkeypatch.setattr(ui, "IS_LINUX", True)
        ui.Window._configure_linux_native_surface(window)

        assert window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert window.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        assert not window.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        assert not window.autoFillBackground()
        assert not (window.windowFlags() & Qt.WindowType.FramelessWindowHint)
        assert "background: transparent" in window.styleSheet()
    finally:
        window.close()
        window.deleteLater()
        qt_app.processEvents()


def test_native_client_surface_has_smooth_transparent_lower_corners(qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPalette

    from ui_.widgets.overlays import NativeClientSurface

    surface = NativeClientSurface()
    surface.resize(140, 90)
    palette = surface.palette()
    canvas = QColor("#182838")
    for group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    ):
        palette.setColor(group, QPalette.ColorRole.Window, canvas)
    surface.setPalette(palette)
    assert surface.autoFillBackground()
    assert not surface.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    # A transparent loading/page widget must reveal the shared canvas,
    # not the desktop wallpaper underneath the top-level window.
    from PySide6.QtWidgets import QWidget
    page = QWidget(surface)
    page.setObjectName("transparentLoadingPage")
    page.setGeometry(surface.rect())
    page.setStyleSheet(
        "QWidget#transparentLoadingPage { background: transparent; border: none; }"
    )
    page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
    page.setAutoFillBackground(False)

    def render_surface():
        image = QImage(
            surface.size(),
            QImage.Format.Format_ARGB32_Premultiplied,
        )
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        surface.render(painter)
        painter.end()
        return image

    try:
        surface.show()
        qt_app.processEvents()
        image = render_surface()

        # The top remains square because the native title bar joins this
        # client surface there. Only the two bottom corners are transparent.
        assert image.pixelColor(0, 0) == canvas
        assert image.pixelColor(139, 0) == canvas
        assert image.pixelColor(0, 89).alpha() == 0
        assert image.pixelColor(139, 89).alpha() == 0
        assert image.pixelColor(70, 89) == canvas
        assert image.pixelColor(70, 40) == canvas

        # Transparent loading pages still reveal the opaque shared canvas.
        assert page.isVisible()
        assert image.pixelColor(70, 40).alpha() == 255

        # A maximized/full-screen transition removes the client-corner radius.
        surface.set_corner_radius(0)
        qt_app.processEvents()
        square_image = render_surface()
        assert square_image.pixelColor(0, 89) == canvas
        assert square_image.pixelColor(139, 89) == canvas
    finally:
        surface.close()
        surface.deleteLater()
        qt_app.processEvents()


def test_linux_client_surface_corner_policy_tracks_maximized_and_fullscreen(qt_app, monkeypatch):
    from types import SimpleNamespace

    import ui
    from ui_.widgets.overlays import NativeClientSurface

    surface = NativeClientSurface()
    state = {"maximized": False, "fullscreen": False}
    window = SimpleNamespace(
        main_widget=surface,
        isMaximized=lambda: state["maximized"],
        isFullScreen=lambda: state["fullscreen"],
    )

    try:
        monkeypatch.setattr(ui, "IS_LINUX", True)
        ui.Window._sync_linux_client_surface_corners(window)
        assert surface._corner_radius == NativeClientSurface.DEFAULT_CORNER_RADIUS

        state["maximized"] = True
        ui.Window._sync_linux_client_surface_corners(window)
        assert surface._corner_radius == 0.0

        state["maximized"] = False
        state["fullscreen"] = True
        ui.Window._sync_linux_client_surface_corners(window)
        assert surface._corner_radius == 0.0

        state["fullscreen"] = False
        ui.Window._sync_linux_client_surface_corners(window)
        assert surface._corner_radius == NativeClientSurface.DEFAULT_CORNER_RADIUS
    finally:
        surface.deleteLater()
        qt_app.processEvents()
