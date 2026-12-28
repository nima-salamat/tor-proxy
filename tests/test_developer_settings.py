from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_developer_unlock_requires_eight_consecutive_quick_clicks():
    from ui_.window.developer_unlock import DeveloperUnlockSequence

    unlock = DeveloperUnlockSequence()
    assert [unlock.register_click(now=i * 0.25) for i in range(7)] == [False] * 7
    assert unlock.click_count == 7
    assert unlock.register_click(now=1.75) is True
    assert unlock.click_count == 0
    assert unlock.register_click(now=2.0) is False


def test_developer_unlock_resets_after_a_slow_click():
    from ui_.window.developer_unlock import DeveloperUnlockSequence

    unlock = DeveloperUnlockSequence(max_interval_seconds=1.5)
    results = [unlock.register_click(now=index * 2.0) for index in range(16)]
    assert results == [False] * 16
    assert unlock.click_count == 1


@pytest.fixture()
def qt_app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_only_top_settings_button_unlocks_developer_after_eight_clicks(qt_app):
    from ui import Window
    from ui_.window.developer_unlock import DeveloperUnlockSequence

    opened = []
    shown_settings = []

    class FakeStack:
        index = Window.PAGE_SETTINGS

        def currentIndex(self):
            return self.index

    fake = SimpleNamespace(
        stack=FakeStack(),
        PAGE_SETTINGS=Window.PAGE_SETTINGS,
        settingWidget=SimpleNamespace(
            _show_developer_settings=lambda: opened.append(True)
        ),
        _developer_unlock_sequence=DeveloperUnlockSequence(),
        _show_setting=lambda: shown_settings.append(True),
    )

    for _ in range(7):
        Window._on_settings_navigation_clicked(fake)
    assert opened == []
    assert fake._developer_unlock_sequence.click_count == 7

    Window._on_settings_navigation_clicked(fake)
    assert opened == [True]
    assert fake._developer_unlock_sequence.click_count == 0
    assert shown_settings == []


def test_settings_unlock_does_not_count_when_settings_is_not_current(qt_app):
    from ui import Window
    from ui_.window.developer_unlock import DeveloperUnlockSequence

    opened = []
    shown_settings = []

    class FakeStack:
        def currentIndex(self):
            return Window.PAGE_HOME

    fake = SimpleNamespace(
        stack=FakeStack(),
        PAGE_SETTINGS=Window.PAGE_SETTINGS,
        settingWidget=SimpleNamespace(
            _show_developer_settings=lambda: opened.append(True)
        ),
        _developer_unlock_sequence=DeveloperUnlockSequence(),
        _show_setting=lambda: shown_settings.append(True),
    )

    for _ in range(8):
        Window._on_settings_navigation_clicked(fake)
    assert opened == []
    assert shown_settings == [True] * 8
    assert fake._developer_unlock_sequence.click_count == 0


def test_extra_torproxy_brand_button_is_not_added_to_settings():
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "ui_"
        / "window"
        / "setting_window.py"
    ).read_text(encoding="utf-8")
    assert "settingsBrandButton" not in source
    assert "settings_brand_button" not in source
    assert "_settings_brand_header" not in source


def test_developer_page_lists_events_and_previews_effects_in_both_languages(qt_app):
    from ui_.window.celebrations import EVENTS
    from ui_.window.developer_settings import DeveloperSettingsPage

    previewed = []
    resets = []
    page = DeveloperSettingsPage(
        on_event_preview=lambda event: previewed.append(event.key if event else None),
        on_preview_reset=lambda: resets.append(True),
    )
    try:
        assert page.event_selector.count() == len(EVENTS)
        assert page.current_event.key in {event.key for event in EVENTS}
        assert previewed[-1] == page.current_event.key

        christmas_index = page.event_selector.findData("christmas")
        assert christmas_index >= 0
        page.event_selector.setCurrentIndex(christmas_index)
        assert page.current_event.key == "christmas"
        assert previewed[-1] == "christmas"
        assert page.preview_event_title.text() == "Merry Christmas"

        page.refresh_language("fa")
        assert page.event_selector.currentData() == "christmas"
        assert page.preview_event_title.text() == "کریسمس مبارک"
        assert page.back_button.text() == "بازگشت به تنظیمات"
        assert page.effects_toggle.text() == "جلوه‌های پس‌زمینه: روشن"

        page.effects_toggle.setChecked(False)
        assert previewed[-1] is None
        page.effects_toggle.setChecked(True)
        assert previewed[-1] == "christmas"
    finally:
        page.dismiss_preview()
        page.reset_effect_preview()
        assert resets
        page.close()
        page.deleteLater()


def test_developer_page_back_button_returns_to_settings(qt_app):
    from ui_.window.developer_settings import DeveloperSettingsPage

    calls = []
    page = DeveloperSettingsPage(on_back=lambda: calls.append("back"))
    page.back_button.click()
    assert calls == ["back"]
    page.close()
    page.deleteLater()


def test_developer_page_is_a_preview_only_surface(qt_app):
    from ui_.window.developer_settings import DeveloperSettingsPage

    page = DeveloperSettingsPage()
    try:
        assert "Nothing is saved" in page.notice_label.text()
        assert page.event_selector.count() > 0
        assert page.preview_button.isEnabled()
        assert page.effects_toggle.isChecked()
    finally:
        page.close()
        page.deleteLater()
