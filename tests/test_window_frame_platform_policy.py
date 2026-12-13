"""Platform policy tests for the main window's outer frame."""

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
