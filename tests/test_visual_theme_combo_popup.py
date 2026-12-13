"""Regression coverage for the Visual Theme selector's shared rounded popup."""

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
def test_visual_theme_selector_reuses_the_shared_rounded_menu(qt_app, mode, visual_theme):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    from ui_.widgets.overlays import RoundedPopupMenu
    from ui_.window.design import VISUAL_THEMES, desktop_palette
    from ui_.window.setting_window import VisualThemeComboBox

    root = QWidget()
    combo = VisualThemeComboBox(root)
    combo.setObjectName("visualThemeSelector")
    for key, theme in VISUAL_THEMES.items():
        combo.addItem(theme.name, key)
    selected_index = combo.findData(visual_theme)
    combo.setCurrentIndex(selected_index)

    try:
        combo.set_popup_theme(mode, visual_theme)
        menu = combo.popup_menu
        palette = desktop_palette(mode, visual_theme)

        assert isinstance(menu, RoundedPopupMenu)
        assert menu.objectName() == "visualThemeSelectorMenu"
        assert menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert menu.windowFlags() & Qt.WindowType.FramelessWindowHint
        assert menu.windowFlags() & Qt.WindowType.NoDropShadowWindowHint
        assert palette.surface in menu.styleSheet()
        assert palette.border in menu.styleSheet()
        assert palette.selected in menu.styleSheet()
        assert palette.hover in menu.styleSheet()
        assert "border-radius: 11px" in menu.styleSheet()

        actions = {action.data(): action for action in menu.actions()}
        assert set(actions) == set(VISUAL_THEMES)
        assert actions[visual_theme].isCheckable()
        assert actions[visual_theme].isChecked()
        assert not actions[next(key for key in VISUAL_THEMES if key != visual_theme)].isChecked()
        assert all(not action.icon().isNull() for action in actions.values())
        original_actions = dict(actions)

        # Changing the active light/dark palette updates the same menu and
        # QAction objects, even when the update originates from a selection.
        next_mode = "dark" if mode == "light" else "light"
        combo.set_popup_theme(next_mode, visual_theme)
        next_palette = desktop_palette(next_mode, visual_theme)
        assert combo.popup_menu is menu
        assert next_palette.surface in menu.styleSheet()
        assert next_palette.border in menu.styleSheet()
        assert all(
            menu.actions()[index] is original_actions[key]
            for index, key in enumerate(VISUAL_THEMES)
        )

        # The control opens the custom menu, not QComboBox's platform popup.
        combo.setGeometry(20, 20, 180, 40)
        root.resize(360, 180)
        root.show()
        qt_app.processEvents()
        combo.showPopup()
        qt_app.processEvents()
        assert menu.isVisible()
        assert combo.property("popupOpen") is True
        assert menu.width() >= combo.width()
        combo.hidePopup()
        qt_app.processEvents()
        assert not menu.isVisible()
        assert combo.property("popupOpen") is False

        # Selecting a menu action updates the combo model and emits its usual
        # activated(index) signal so existing Settings persistence code remains
        # the single source of truth for saving the chosen theme.
        activated = []
        combo.activated.connect(activated.append)
        target_key = next(key for key in VISUAL_THEMES if key != visual_theme)
        target_index = combo.findData(target_key)
        actions = {action.data(): action for action in menu.actions()}
        actions[target_key].trigger()
        assert combo.currentData() == target_key
        assert activated == [target_index]
        assert actions[target_key].isChecked()
        assert not actions[visual_theme].isChecked()
    finally:
        root.deleteLater()
        qt_app.processEvents()
