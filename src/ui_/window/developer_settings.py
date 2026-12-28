"""Hidden developer-only settings for previewing seasonal UI treatments.

This module deliberately contains no persistence or Tor/network controls. The
first developer surface is a safe playground for the celebration banner styles.
"""
from __future__ import annotations

import time
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config import CONFIG
from ui_.window.celebrations import CelebrationBanner, CelebrationEvent, EVENTS
from ui_.window.design import desktop_palette
from ui_.window.theme import system_animations_enabled


class DeveloperUnlockSequence:
    """Require a fixed number of consecutive quick clicks to unlock a hidden page."""

    def __init__(self, required_clicks: int = 8, max_interval_seconds: float = 2.0):
        self.required_clicks = max(1, int(required_clicks))
        self.max_interval_seconds = max(0.1, float(max_interval_seconds))
        self._click_count = 0
        self._last_click_at: float | None = None

    @property
    def click_count(self) -> int:
        return self._click_count

    def reset(self) -> None:
        self._click_count = 0
        self._last_click_at = None

    def register_click(self, now: float | None = None) -> bool:
        """Return True exactly when the unlock sequence has just completed."""
        current = time.monotonic() if now is None else float(now)
        if (
            self._last_click_at is None
            or current < self._last_click_at
            or current - self._last_click_at > self.max_interval_seconds
        ):
            self._click_count = 0

        self._click_count += 1
        self._last_click_at = current
        if self._click_count >= self.required_clicks:
            self.reset()
            return True
        return False


class DeveloperSettingsPage(QWidget):
    """Hidden preview playground, currently limited to seasonal celebration styles."""

    _COPY = {
        "en": {
            "back": "Back to Settings",
            "eyebrow": "TORPROXY · DEVELOPER",
            "title": "Developer settings",
            "description": "A private playground for previewing upcoming UI treatments.",
            "event_label": "Seasonal event",
            "preview_title": "Preview",
            "preview_hint": "Choose an event to inspect its colors and message.",
            "preview_button": "Preview notification",
            "notice": "Preview only. This does not save a preference, change the system date, or announce an event.",
        },
        "fa": {
            "back": "بازگشت به تنظیمات",
            "eyebrow": "TORPROXY · توسعه‌دهنده",
            "title": "تنظیمات توسعه‌دهنده",
            "description": "محیطی برای آزمایش ظاهر مناسبت‌ها و تغییرات رابط کاربری.",
            "event_label": "مناسبت",
            "preview_title": "پیش‌نمایش",
            "preview_hint": "برای بررسی رنگ‌ها و پیام، یک مناسبت انتخاب کنید.",
            "preview_button": "نمایش اعلان",
            "notice": "فقط پیش‌نمایش است؛ ترجیحی ذخیره نمی‌شود، تاریخ سیستم تغییر نمی‌کند و مناسبت واقعی اعلام نخواهد شد.",
        },
    }

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_back: Callable[[], None] | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("developerSettingsPage")
        self._on_back = on_back
        self._language = "en"
        self._mode = str(CONFIG.get("mode", "dark") or "dark")
        self._banner: CelebrationBanner | None = None
        self._current_event: CelebrationEvent = EVENTS[0]

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(13)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(12)
        header_copy = QVBoxLayout()
        header_copy.setContentsMargins(0, 0, 0, 0)
        header_copy.setSpacing(3)

        self.eyebrow_label = QLabel(self)
        self.eyebrow_label.setObjectName("developerSettingsEyebrow")
        self.title_label = QLabel(self)
        self.title_label.setObjectName("developerSettingsTitle")
        self.description_label = QLabel(self)
        self.description_label.setObjectName("developerSettingsDescription")
        self.description_label.setWordWrap(True)
        header_copy.addWidget(self.eyebrow_label)
        header_copy.addWidget(self.title_label)
        header_copy.addWidget(self.description_label)
        header.addLayout(header_copy, 1)

        self.back_button = QPushButton(self)
        self.back_button.setObjectName("developerSettingsBack")
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.setMinimumHeight(34)
        self.back_button.clicked.connect(self._go_back)
        header.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        selector_row = QHBoxLayout()
        selector_row.setContentsMargins(0, 2, 0, 0)
        selector_row.setSpacing(10)
        self.event_label = QLabel(self)
        self.event_label.setObjectName("developerSettingsFieldLabel")
        selector_row.addWidget(self.event_label, 0)

        self.event_selector = QComboBox(self)
        self.event_selector.setObjectName("developerEventSelector")
        self.event_selector.setMinimumWidth(220)
        self.event_selector.setMaximumWidth(360)
        selector_row.addWidget(self.event_selector, 0)
        selector_row.addStretch(1)
        root.addLayout(selector_row)

        self.preview_heading = QLabel(self)
        self.preview_heading.setObjectName("developerSettingsSectionTitle")
        root.addWidget(self.preview_heading)

        self.preview_card = QFrame(self)
        self.preview_card.setObjectName("developerPreviewCard")
        self.preview_card.setMinimumHeight(150)
        preview_layout = QVBoxLayout(self.preview_card)
        preview_layout.setContentsMargins(18, 0, 18, 17)
        preview_layout.setSpacing(12)

        self.preview_stripe = QFrame(self.preview_card)
        self.preview_stripe.setObjectName("developerPreviewStripe")
        self.preview_stripe.setFixedHeight(5)
        preview_layout.addWidget(self.preview_stripe)

        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(15)
        self.preview_emoji = QLabel(self.preview_card)
        self.preview_emoji.setObjectName("developerPreviewEmoji")
        self.preview_emoji.setFixedWidth(54)
        self.preview_emoji.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content_row.addWidget(self.preview_emoji, 0)

        preview_copy = QVBoxLayout()
        preview_copy.setContentsMargins(0, 0, 0, 0)
        preview_copy.setSpacing(7)
        self.preview_event_title = QLabel(self.preview_card)
        self.preview_event_title.setObjectName("developerPreviewTitle")
        self.preview_event_title.setWordWrap(True)
        self.preview_event_message = QLabel(self.preview_card)
        self.preview_event_message.setObjectName("developerPreviewMessage")
        self.preview_event_message.setWordWrap(True)
        preview_copy.addWidget(self.preview_event_title)
        preview_copy.addWidget(self.preview_event_message)
        content_row.addLayout(preview_copy, 1)
        preview_layout.addLayout(content_row, 1)
        root.addWidget(self.preview_card)

        self.preview_hint_label = QLabel(self)
        self.preview_hint_label.setObjectName("developerSettingsHint")
        self.preview_hint_label.setWordWrap(True)
        root.addWidget(self.preview_hint_label)

        action_row = QHBoxLayout()
        action_row.setContentsMargins(0, 4, 0, 0)
        action_row.setSpacing(8)
        self.preview_button = QPushButton(self)
        self.preview_button.setObjectName("developerPreviewButton")
        self.preview_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_button.setMinimumHeight(36)
        self.preview_button.clicked.connect(self.preview_notification)
        action_row.addWidget(self.preview_button, 0)
        action_row.addStretch(1)
        root.addLayout(action_row)

        self.notice_label = QLabel(self)
        self.notice_label.setObjectName("developerSettingsNotice")
        self.notice_label.setWordWrap(True)
        root.addWidget(self.notice_label)
        root.addStretch(1)

        for event in EVENTS:
            title, _message = event.localized_copy("en")
            self.event_selector.addItem(f"{event.emoji}  {title}", event.key)
        self.event_selector.currentIndexChanged.connect(self._on_event_changed)
        self.refresh_language(str(CONFIG.get("language", "en") or "en"))
        self.apply_theme(self._mode)

    @property
    def current_event(self) -> CelebrationEvent:
        return self._current_event

    def _event_by_key(self, key: str) -> CelebrationEvent:
        return next((event for event in EVENTS if event.key == key), EVENTS[0])

    def _on_event_changed(self, _index: int) -> None:
        key = str(self.event_selector.currentData() or EVENTS[0].key)
        self._current_event = self._event_by_key(key)
        self._refresh_preview_card()

    def _refresh_preview_card(self) -> None:
        title, message = self._current_event.localized_copy(self._language)
        self.preview_emoji.setText(self._current_event.emoji)
        self.preview_event_title.setText(title)
        self.preview_event_message.setText(message)
        colors = self._current_event.colors
        if len(colors) == 1:
            stops = f"stop:0 {colors[0]}, stop:1 {colors[0]}"
        else:
            denominator = max(1, len(colors) - 1)
            stops = ", ".join(
                f"stop:{index / denominator:.3f} {color}"
                for index, color in enumerate(colors)
            )
        self.preview_stripe.setStyleSheet(
            "QFrame#developerPreviewStripe { "
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, {stops}); "
            "border: none; border-top-left-radius: 12px; border-top-right-radius: 12px; }"
        )
        palette = desktop_palette(self._mode)
        self.preview_card.setStyleSheet(
            "QFrame#developerPreviewCard { "
            f"background: {palette.surface}; border: 1px solid {colors[0]}; "
            "border-radius: 12px; }"
        )

    def refresh_language(self, language: str = "en") -> None:
        self._language = "fa" if str(language).lower() == "fa" else "en"
        copy = self._COPY[self._language]
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft
            if self._language == "fa"
            else Qt.LayoutDirection.LeftToRight
        )
        self.back_button.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.eyebrow_label.setText(copy["eyebrow"])
        self.title_label.setText(copy["title"])
        self.description_label.setText(copy["description"])
        self.event_label.setText(copy["event_label"])
        self.preview_heading.setText(copy["preview_title"])
        self.preview_hint_label.setText(copy["preview_hint"])
        self.preview_button.setText(copy["preview_button"])
        self.notice_label.setText(copy["notice"])
        self.back_button.setText(copy["back"])

        current_key = str(self.event_selector.currentData() or self._current_event.key)
        self.event_selector.blockSignals(True)
        self.event_selector.clear()
        for event in EVENTS:
            title, _message = event.localized_copy(self._language)
            self.event_selector.addItem(f"{event.emoji}  {title}", event.key)
        selected = self.event_selector.findData(current_key)
        self.event_selector.setCurrentIndex(max(0, selected))
        self.event_selector.blockSignals(False)
        self._current_event = self._event_by_key(current_key)
        self._refresh_preview_card()

    def apply_theme(self, mode: str) -> None:
        self._mode = "light" if str(mode).lower() == "light" else "dark"
        palette = desktop_palette(self._mode)
        self.setStyleSheet(
            "QWidget#developerSettingsPage { "
            f"background: {palette.canvas}; color: {palette.text}; }}"
            "QLabel#developerSettingsEyebrow { "
            f"color: {palette.accent}; font-size: 9px; font-weight: 800; }}"
            "QLabel#developerSettingsTitle { "
            f"color: {palette.text}; font-size: 18px; font-weight: 800; }}"
            "QLabel#developerSettingsDescription, "
            "QLabel#developerSettingsHint, "
            "QLabel#developerSettingsNotice { "
            f"color: {palette.muted}; font-size: 10px; }}"
            "QLabel#developerSettingsFieldLabel, "
            "QLabel#developerSettingsSectionTitle { "
            f"color: {palette.text}; font-weight: 700; }}"
            "QLabel#developerPreviewEmoji { "
            "font-size: 34px; background: transparent; }"
            "QLabel#developerPreviewTitle { "
            f"color: {palette.text}; font-size: 15px; font-weight: 750; }}"
            "QLabel#developerPreviewMessage { "
            f"color: {palette.muted}; font-size: 11px; }}"
            "QPushButton#developerSettingsBack, "
            "QPushButton#developerPreviewButton { "
            f"color: {palette.text}; background: {palette.field}; "
            f"border: 1px solid {palette.border}; border-radius: 8px; "
            "padding: 0 12px; font-weight: 650; }"
            "QPushButton#developerSettingsBack:hover, "
            "QPushButton#developerPreviewButton:hover { "
            f"background: {palette.hover}; border-color: {palette.accent}; }}"
            "QPushButton#developerPreviewButton { "
            f"color: #ffffff; background: {palette.primary}; border-color: {palette.primary}; }}"
            "QPushButton#developerPreviewButton:hover { "
            f"background: {palette.primary_hover}; border-color: {palette.primary_hover}; }}"
            "QComboBox#developerEventSelector { "
            f"color: {palette.text}; background: {palette.field}; "
            f"border: 1px solid {palette.border}; border-radius: 7px; "
            "padding: 5px 9px; min-height: 28px; }"
            "QComboBox#developerEventSelector::drop-down { "
            f"border: none; width: 23px; }}"
            "QComboBox#developerEventSelector QAbstractItemView { "
            f"color: {palette.text}; background: {palette.surface}; "
            f"selection-background-color: {palette.selected}; }}"
        )
        self._refresh_preview_card()

    def preview_notification(self) -> None:
        """Show the real animated banner without claiming the annual event notice."""
        if self._banner is None:
            self._banner = CelebrationBanner(
                self,
                self._current_event,
                language=self._language,
            )
        self._banner.show_for_event(
            self._current_event,
            language=self._language,
            animate=system_animations_enabled(),
        )

    def dismiss_preview(self) -> None:
        if self._banner is not None:
            self._banner.dismiss()

    def _go_back(self) -> None:
        self.dismiss_preview()
        if callable(self._on_back):
            self._on_back()
