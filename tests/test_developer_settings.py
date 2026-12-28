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


def test_developer_page_applies_saved_appearance_across_the_app(qt_app):
    from ui_.window.celebrations import EVENTS
    from ui_.window.developer_settings import DeveloperSettingsPage

    applied = []
    page = DeveloperSettingsPage(
        on_apply_settings=lambda key, enabled: applied.append((key, enabled)) or True,
    )
    try:
        assert page.event_selector.count() == len(EVENTS) + 1
        assert page.event_selector.findData("auto") >= 0
        assert page.current_event.key in {event.key for event in EVENTS}

        christmas_index = page.event_selector.findData("christmas")
        assert christmas_index >= 0
        page.event_selector.setCurrentIndex(christmas_index)
        assert page.current_event.key == "christmas"
        assert page.preview_event_title.text() == "Merry Christmas"
        assert applied == []

        page.refresh_language("fa")
        assert page.event_selector.currentData() == "christmas"
        assert page.preview_event_title.text() == "کریسمس مبارک"
        assert page.back_button.text() == "بازگشت به تنظیمات"
        assert page.apply_button.text() == "اعمال روی کل برنامه"
        assert page.effects_toggle.text() == "جلوه‌های پس‌زمینه: روشن"

        page.effects_toggle.setChecked(False)
        assert applied == []
        page.apply_button.click()
        assert applied == [("christmas", False)]
        assert "ذخیره شد" in page.notice_label.text()

        page.event_selector.setCurrentIndex(page.event_selector.findData("auto"))
        page.effects_toggle.setChecked(True)
        page.apply_button.click()
        assert applied[-1] == ("auto", True)
    finally:
        page.dismiss_preview()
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


def test_developer_page_exposes_persistent_global_application(qt_app):
    from ui_.window.developer_settings import DeveloperSettingsPage

    page = DeveloperSettingsPage(on_apply_settings=lambda _key, _enabled: True)
    try:
        assert "saved" in page.notice_label.text().lower()
        assert page.event_selector.findData("auto") >= 0
        assert page.apply_button.isEnabled()
        from ui_.window.celebrations import celebration_for_date

        expected_preview_enabled = (
            page._selected_event_key != "auto" or celebration_for_date() is not None
        )
        assert page.preview_button.isEnabled() is expected_preview_enabled
        assert page.effects_toggle.isChecked() == bool(
            __import__("config").CONFIG.get("seasonal_effects_enabled", True)
        )
    finally:
        page.close()
        page.deleteLater()



def test_window_persists_manual_seasonal_choice_and_applies_it_globally(
    qt_app, monkeypatch
):
    from types import MethodType

    import ui
    from config import DEFAULT_DATA
    from ui import Window
    from ui_.window.celebrations import EVENTS

    saved = dict(DEFAULT_DATA)

    class FakeConfig:
        def update_many(self, values):
            saved.update(values)

        def get(self, name, default=None):
            return saved.get(name, default)

    applied = []
    overlay = SimpleNamespace(
        set_event=lambda event: applied.append(event.key if event else None)
    )
    fake_window = SimpleNamespace(seasonal_effects_overlay=overlay)
    fake_window._refresh_automatic_seasonal_event = MethodType(
        Window._refresh_automatic_seasonal_event, fake_window
    )
    monkeypatch.setattr(ui, "CONFIG", FakeConfig())

    assert Window._set_seasonal_effect_settings(
        fake_window, "yalda-night", True
    )
    assert saved["seasonal_effect_event"] == "yalda-night"
    assert saved["seasonal_effects_enabled"] is True
    assert applied[-1] == "yalda-night"
    assert any(event.key == "yalda-night" for event in EVENTS)

    assert Window._set_seasonal_effect_settings(
        fake_window, "christmas", False
    )
    assert saved["seasonal_effect_event"] == "christmas"
    assert saved["seasonal_effects_enabled"] is False
    assert applied[-1] is None
