"""Regression tests for the Visual Theme combo popup styling."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize(
    ("mode", "visual_theme"),
    [
        ("light", "lagoon"),
        ("light", "violet"),
        ("dark", "ember"),
        ("dark", "glacier"),
    ],
)
def test_visual_theme_combo_styles_the_popup_frame_and_list(qt_app, mode, visual_theme):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QComboBox, QFrame, QWidget

    from ui_.window.design import desktop_palette
    from ui_.window.setting_window import SettingWindow

    root = QWidget()
    combo = QComboBox(root)
    combo.setObjectName("visualThemeSelector")
    for value in ("violet", "lagoon", "ember", "glacier"):
        combo.addItem(value.title(), value)

    palette = desktop_palette(mode, visual_theme)
    try:
        # Exercise the same path used when the active Settings page is themed.
        SettingWindow._apply_control_theme(root, palette)

        view = combo.view()
        container = view.parentWidget()
        assert isinstance(container, QFrame)
        assert view.objectName() == "visualThemePopupView"
        assert container.objectName() == "visualThemePopupContainer"
        assert view.frameShape() == QFrame.Shape.NoFrame
        assert container.frameShape() == QFrame.Shape.NoFrame
        assert container.lineWidth() == 0
        assert container.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        assert container.autoFillBackground()
        assert view.viewport().autoFillBackground()

        for widget in (view, view.viewport(), container):
            widget_palette = widget.palette()
            assert widget_palette.color(
                QPaletteGroup.ACTIVE, QColorRole.BASE
            ) == QColor(palette.surface)
            assert widget_palette.color(
                QPaletteGroup.ACTIVE, QColorRole.TEXT
            ) == QColor(palette.text)
            assert widget_palette.color(
                QPaletteGroup.ACTIVE, QColorRole.HIGHLIGHT
            ) == QColor(palette.selected)

        assert palette.surface in view.styleSheet()
        assert palette.selected in view.styleSheet()
        assert palette.hover in view.styleSheet()
        assert palette.surface in container.styleSheet()
        assert palette.border in container.styleSheet()
        assert "border-radius: 10px" in container.styleSheet()

        # Switching the active palette must repaint the already-created popup,
        # not leave it using the palette from the first Settings visit.
        next_palette = desktop_palette(
            "dark" if mode == "light" else "light",
            "ember" if visual_theme != "ember" else "lagoon",
        )
        SettingWindow._apply_control_theme(root, next_palette)
        assert next_palette.surface in view.styleSheet()
        assert next_palette.surface in container.styleSheet()
        assert view.palette().color(
            QPaletteGroup.ACTIVE, QColorRole.BASE
        ) == QColor(next_palette.surface)
    finally:
        root.deleteLater()
        qt_app.processEvents()


# Keep enum aliases local to the test so assertions read consistently across
# PySide6's generated enum wrappers.
from PySide6.QtGui import QPalette

QPaletteGroup = QPalette.ColorGroup
QColorRole = QPalette.ColorRole
