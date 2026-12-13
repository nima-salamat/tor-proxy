"""Regression coverage for the keyboard-shortcuts page geometry."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def qt_app():
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_shortcut_row_minimum_height_tracks_its_actual_width(qt_app):
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QSizePolicy, QWidget

    from ui_.window.shortcuts_window import ShortcutRowFrame

    class WidthSensitiveContent(QWidget):
        def hasHeightForWidth(self):
            return True

        def heightForWidth(self, width):
            return max(24, 220 - int(width) // 4)

        def sizeHint(self):
            return QSize(600, 60)

    content = WidthSensitiveContent()
    content_policy = QSizePolicy(
        QSizePolicy.Policy.Expanding,
        QSizePolicy.Policy.Preferred,
    )
    content_policy.setHeightForWidth(True)
    content.setSizePolicy(content_policy)

    actions = QWidget()
    actions.setFixedSize(100, 30)

    row = ShortcutRowFrame()
    row.set_group_widgets(content, actions, is_rtl=False)
    try:
        row.resize(1000, 60)
        qt_app.processEvents()

        wide_minimum = row.minimumSizeHint().height()
        assert wide_minimum == row.heightForWidth(1000)
        assert wide_minimum < row.heightForWidth(240)

        row.resize(320, 60)
        qt_app.processEvents()

        narrow_minimum = row.minimumSizeHint().height()
        assert narrow_minimum == row.heightForWidth(320)
        assert narrow_minimum > wide_minimum
    finally:
        row.deleteLater()
        qt_app.processEvents()


def test_shortcuts_page_scrolls_only_when_its_content_exceeds_available_height(qt_app):
    from ui_.window.shortcuts_window import ShortcutsWindow

    page = ShortcutsWindow()
    try:
        page.resize(1600, 900)
        page.show()
        for _ in range(4):
            qt_app.processEvents()

        # The full list fits at this size, so there must be no hidden blank
        # vertical range after the final shortcut.
        assert page.scroll_area.verticalScrollBar().maximum() == 0

        page.resize(760, 480)
        for _ in range(4):
            qt_app.processEvents()

        # A genuinely constrained window must still retain normal scrolling.
        assert page.scroll_area.verticalScrollBar().maximum() > 0
    finally:
        page.close()
        page.deleteLater()
        qt_app.processEvents()
