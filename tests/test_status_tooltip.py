"""Regression tests for the custom Home status tooltip bubble."""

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
def test_status_tooltip_uses_the_active_theme_and_rounded_surface(
    qt_app, mode, visual_theme
):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor
    from ui_.window.design import desktop_palette
    from ui_.widgets.status_tooltip import StatusTooltipBubble

    bubble = StatusTooltipBubble()
    bubble.set_theme_mode(mode, visual_theme)
    tokens = desktop_palette(mode, visual_theme)

    assert bubble.background_color == QColor(tokens.surface)
    assert bubble.foreground_color == QColor(tokens.text)
    assert bubble.corner_radius >= 8.0
    assert bubble.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    bubble.close()


def test_status_tooltip_positions_below_the_capsule_and_stays_on_screen(qt_app):
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QWidget
    from ui_.widgets.status_tooltip import StatusTooltipBubble

    owner = QWidget()
    owner.setGeometry(120, 120, 360, 56)
    owner.show()
    bubble = StatusTooltipBubble(owner)
    bubble.show_for(owner, "Current stage: Completing startup checks\nElapsed: 0s")
    qt_app.processEvents()

    screen = QGuiApplication.screenAt(owner.mapToGlobal(owner.rect().center()))
    if screen is not None:
        area = screen.availableGeometry()
        assert area.contains(bubble.frameGeometry().topLeft())
        assert bubble.frameGeometry().right() <= area.right()
        assert bubble.frameGeometry().bottom() <= area.bottom()
    assert bubble.isVisible()
    assert bubble.width() > 180
    assert bubble.height() > 30

    bubble.close()
    owner.close()
