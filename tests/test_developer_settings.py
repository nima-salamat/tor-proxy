from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_developer_unlock_requires_eight_consecutive_quick_clicks():
    from ui_.window.developer_settings import DeveloperUnlockSequence

    unlock = DeveloperUnlockSequence()
    assert [unlock.register_click(now=i * 0.25) for i in range(7)] == [False] * 7
    assert unlock.click_count == 7
    assert unlock.register_click(now=1.75) is True
    assert unlock.click_count == 0
    assert unlock.register_click(now=2.0) is False


def test_developer_unlock_resets_after_a_slow_click():
    from ui_.window.developer_settings import DeveloperUnlockSequence

    unlock = DeveloperUnlockSequence(max_interval_seconds=1.5)
    results = [unlock.register_click(now=index * 2.0) for index in range(16)]
    assert results == [False] * 16
    assert unlock.click_count == 1


@pytest.fixture()
def qt_app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_developer_page_lists_every_event_and_updates_preview_in_both_languages(qt_app):
    from ui_.window.celebrations import EVENTS
    from ui_.window.developer_settings import DeveloperSettingsPage

    page = DeveloperSettingsPage()
    try:
        assert page.event_selector.count() == len(EVENTS)
        christmas_index = page.event_selector.findData("christmas")
        assert christmas_index >= 0
        page.event_selector.setCurrentIndex(christmas_index)
        assert page.current_event.key == "christmas"
        assert page.preview_event_title.text() == "Merry Christmas"

        page.refresh_language("fa")
        assert page.event_selector.currentData() == "christmas"
        assert page.preview_event_title.text() == "کریسمس مبارک"
        assert page.back_button.text() == "بازگشت به تنظیمات"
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


def test_developer_page_is_a_preview_only_surface(qt_app):
    from ui_.window.developer_settings import DeveloperSettingsPage

    page = DeveloperSettingsPage()
    try:
        assert "does not save" in page.notice_label.text()
        assert page.event_selector.count() > 0
        assert page.preview_button.isEnabled()
    finally:
        page.close()
        page.deleteLater()
