"""Hidden developer controls for app-wide seasonal appearance settings."""
from __future__ import annotations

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
from ui_.window.celebrations import (
    CelebrationBanner,
    CelebrationEvent,
    EVENTS,
    celebration_for_date,
)
from ui_.window.developer_unlock import DeveloperUnlockSequence
from ui_.window.design import desktop_palette
from ui_.window.theme import system_animations_enabled


__all__ = ["DeveloperSettingsPage", "DeveloperUnlockSequence"]


class DeveloperSettingsPage(QWidget):
    """Hidden controls for persistent seasonal appearance across the application."""

    _COPY = {
        "en": {
            "back": "Back to Settings",
            "eyebrow": "TORPROXY · DEVELOPER",
            "title": "Developer settings",
            "description": "Choose one seasonal style and apply it across the entire application.",
            "event_label": "App-wide celebration",
            "preview_title": "Appearance preview",
            "preview_hint": "Apply the selected celebration to every page. Automatic follows the real calendar and changes on event dates.",
            "apply_button": "Apply across the app",
            "preview_button": "Preview notification",
            "effects_on": "Background effects: On",
            "effects_off": "Background effects: Off",
            "automatic": "Automatic calendar",
            "auto_title": "Automatic calendar",
            "auto_message": "TorProxy will show the matching seasonal treatment on the dates defined for each celebration.",
            "applied": "Saved. This appearance is now active across all pages and will remain selected after restart.",
            "failed": "The app-wide appearance could not be saved.",
            "notice": "Your selection is saved in the app settings. Choose Automatic calendar to return to date-based celebrations.",
        },
        "fa": {
            "back": "بازگشت به تنظیمات",
            "eyebrow": "TORPROXY · توسعه‌دهنده",
            "title": "تنظیمات توسعه‌دهنده",
            "description": "یک سبک مناسبتی انتخاب کن و آن را روی تمام بخش‌های برنامه اعمال کن.",
            "event_label": "مناسبت سراسری برنامه",
            "preview_title": "پیش‌نمایش ظاهر",
            "preview_hint": "مناسبت انتخاب‌شده روی تمام صفحه‌ها اعمال می‌شود. حالت خودکار از تقویم واقعی پیروی می‌کند.",
            "apply_button": "اعمال روی کل برنامه",
            "preview_button": "پیش‌نمایش اعلان",
            "effects_on": "جلوه‌های پس‌زمینه: روشن",
            "effects_off": "جلوه‌های پس‌زمینه: خاموش",
            "automatic": "تقویم خودکار",
            "auto_title": "تقویم خودکار",
            "auto_message": "TorProxy در تاریخ هر مناسبت، جلوهٔ مناسب همان روز را به‌صورت خودکار نمایش می‌دهد.",
            "applied": "ذخیره شد؛ این ظاهر در تمام صفحه‌ها فعال می‌ماند و پس از راه‌اندازی دوباره هم حفظ می‌شود.",
            "failed": "ذخیرهٔ ظاهر سراسری برنامه ناموفق بود.",
            "notice": "انتخاب تو در تنظیمات برنامه ذخیره می‌شود. برای بازگشت به مناسبت‌های تقویمی، «تقویم خودکار» را انتخاب کن.",
        },
    }

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_back: Callable[[], None] | None = None,
        on_apply_settings: Callable[[str, bool], bool] | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("developerSettingsPage")
        self._on_back = on_back
        self._on_apply_settings = on_apply_settings
        self._language = "en"
        self._mode = str(CONFIG.get("mode", "dark") or "dark")
        self._banner: CelebrationBanner | None = None
        self._selected_event_key = str(CONFIG.get("seasonal_effect_event", "auto") or "auto")
        valid_keys = {"auto", *(event.key for event in EVENTS)}
        if self._selected_event_key not in valid_keys:
            self._selected_event_key = "auto"
        self._current_event = celebration_for_date() or EVENTS[0]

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
        self.apply_button = QPushButton(self)
        self.apply_button.setObjectName("developerApplyButton")
        self.apply_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_button.setMinimumHeight(36)
        self.apply_button.clicked.connect(self.apply_to_app)
        action_row.addWidget(self.apply_button, 0)

        self.preview_button = QPushButton(self)
        self.preview_button.setObjectName("developerPreviewButton")
        self.preview_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preview_button.setMinimumHeight(36)
        self.preview_button.clicked.connect(self.preview_notification)
        action_row.addWidget(self.preview_button, 0)

        self.effects_toggle = QPushButton(self)
        self.effects_toggle.setObjectName("developerEffectsToggle")
        self.effects_toggle.setCheckable(True)
        self.effects_toggle.setChecked(
            bool(CONFIG.get("seasonal_effects_enabled", True))
        )
        self.effects_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.effects_toggle.setMinimumHeight(36)
        self.effects_toggle.toggled.connect(self._on_effects_toggled)
        action_row.addWidget(self.effects_toggle, 0)
        action_row.addStretch(1)
        root.addLayout(action_row)

        self.notice_label = QLabel(self)
        self.notice_label.setObjectName("developerSettingsNotice")
        self.notice_label.setWordWrap(True)
        root.addWidget(self.notice_label)
        root.addStretch(1)

        self.event_selector.addItem("🗓️  Automatic calendar", "auto")
        for event in EVENTS:
            title, _message = event.localized_copy("en")
            self.event_selector.addItem(f"{event.emoji}  {title}", event.key)
        self.event_selector.setCurrentIndex(
            max(0, self.event_selector.findData(self._selected_event_key))
        )
        self.event_selector.currentIndexChanged.connect(self._on_event_changed)

        self.refresh_language(str(CONFIG.get("language", "en") or "en"))
        self.apply_theme(self._mode)
        self.effects_toggle.setText(self._effects_button_text())

    @property
    def current_event(self) -> CelebrationEvent:
        return self._current_event

    @property
    def effects_enabled(self) -> bool:
        return self.effects_toggle.isChecked()

    def _event_by_key(self, key: str) -> CelebrationEvent:
        return next((event for event in EVENTS if event.key == key), EVENTS[0])

    def _on_event_changed(self, _index: int) -> None:
        self._selected_event_key = str(self.event_selector.currentData() or "auto")
        if self._selected_event_key == "auto":
            self._current_event = celebration_for_date() or EVENTS[0]
        else:
            self._current_event = self._event_by_key(self._selected_event_key)
        self._refresh_preview_card()

    def _refresh_preview_card(self) -> None:
        copy = self._COPY[self._language]
        if self._selected_event_key == "auto" and celebration_for_date() is None:
            title = copy["auto_title"]
            message = copy["auto_message"]
            emoji = "🗓️"
            colors = ("#64748b",)
        else:
            title, message = self._current_event.localized_copy(self._language)
            emoji = self._current_event.emoji
            colors = self._current_event.colors
        self.preview_emoji.setText(emoji)
        self.preview_event_title.setText(title)
        self.preview_event_message.setText(message)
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
        self.preview_button.setEnabled(
            self._selected_event_key != "auto" or celebration_for_date() is not None
        )
        palette = desktop_palette(self._mode)
        self.preview_card.setStyleSheet(
            "QFrame#developerPreviewCard { "
            f"background: {palette.surface}; border: 1px solid {colors[0]}; "
            "border-radius: 12px; }"
        )

    def _effects_button_text(self) -> str:
        copy = self._COPY[self._language]
        return copy["effects_on"] if self.effects_toggle.isChecked() else copy["effects_off"]

    def _on_effects_toggled(self, _checked: bool) -> None:
        self.effects_toggle.setText(self._effects_button_text())

    def apply_to_app(self) -> bool:
        if not callable(self._on_apply_settings):
            self.notice_label.setText(self._COPY[self._language]["failed"])
            return False
        try:
            applied = self._on_apply_settings(
                self._selected_event_key, self.effects_toggle.isChecked()
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            applied = False
        copy = self._COPY[self._language]
        self.notice_label.setText(copy["applied"] if applied else copy["failed"])
        return bool(applied)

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
        self.apply_button.setText(copy["apply_button"])
        self.preview_button.setText(copy["preview_button"])
        self.notice_label.setText(copy["notice"])
        self.back_button.setText(copy["back"])
        self.effects_toggle.setText(self._effects_button_text())

        current_key = self._selected_event_key
        self.event_selector.blockSignals(True)
        self.event_selector.clear()
        self.event_selector.addItem(f"🗓️  {copy['automatic']}", "auto")
        for event in EVENTS:
            title, _message = event.localized_copy(self._language)
            self.event_selector.addItem(f"{event.emoji}  {title}", event.key)
        selected = self.event_selector.findData(current_key)
        self.event_selector.setCurrentIndex(max(0, selected))
        self.event_selector.blockSignals(False)
        if current_key == "auto":
            self._current_event = celebration_for_date() or EVENTS[0]
        else:
            self._current_event = self._event_by_key(current_key)
        self._refresh_preview_card()

    def apply_theme(self, mode: str) -> None:
        self._mode = "light" if str(mode).lower() == "light" else "dark"
        palette = desktop_palette(self._mode)
        self.setStyleSheet(
            f"""
            QWidget#developerSettingsPage {{
                background: {palette.canvas}; color: {palette.text};
            }}
            QLabel#developerSettingsEyebrow {{
                color: {palette.accent}; font-size: 9px; font-weight: 800;
            }}
            QLabel#developerSettingsTitle {{
                color: {palette.text}; font-size: 18px; font-weight: 800;
            }}
            QLabel#developerSettingsDescription,
            QLabel#developerSettingsHint,
            QLabel#developerSettingsNotice {{
                color: {palette.muted}; font-size: 10px;
            }}
            QLabel#developerSettingsFieldLabel,
            QLabel#developerSettingsSectionTitle {{
                color: {palette.text}; font-weight: 700;
            }}
            QLabel#developerPreviewEmoji {{
                font-size: 34px; background: transparent;
            }}
            QLabel#developerPreviewTitle {{
                color: {palette.text}; font-size: 15px; font-weight: 750;
            }}
            QLabel#developerPreviewMessage {{
                color: {palette.muted}; font-size: 11px;
            }}
            QPushButton#developerSettingsBack,
            QPushButton#developerEffectsToggle {{
                color: {palette.text}; background: {palette.field};
                border: 1px solid {palette.border}; border-radius: 8px;
                padding: 0 12px; font-weight: 650;
            }}
            QPushButton#developerSettingsBack:hover,
            QPushButton#developerEffectsToggle:hover {{
                background: {palette.hover}; border-color: {palette.accent};
            }}
            QPushButton#developerEffectsToggle:checked {{
                color: {palette.accent}; background: {palette.selected};
                border-color: {palette.accent};
            }}
            QPushButton#developerApplyButton {{
                color: #ffffff; background: {palette.primary};
                border: 1px solid {palette.primary}; border-radius: 8px;
                padding: 0 12px; font-weight: 750;
            }}
            QPushButton#developerApplyButton:hover {{
                background: {palette.primary_hover};
                border-color: {palette.primary_hover};
            }}
            QPushButton#developerPreviewButton {{
                color: {palette.text}; background: {palette.field};
                border: 1px solid {palette.primary}; border-radius: 8px;
                padding: 0 12px; font-weight: 700;
            }}
            QPushButton#developerPreviewButton:hover {{
                background: {palette.hover};
                border-color: {palette.accent};
            }}
            QComboBox#developerEventSelector {{
                color: {palette.text}; background: {palette.field};
                border: 1px solid {palette.border}; border-radius: 7px;
                padding: 5px 9px; min-height: 28px;
            }}
            QComboBox#developerEventSelector::drop-down {{
                border: none; width: 23px;
            }}
            QComboBox#developerEventSelector QAbstractItemView {{
                color: {palette.text}; background: {palette.surface};
                selection-background-color: {palette.selected};
            }}
            """
        )
        self._refresh_preview_card()

    def preview_notification(self) -> None:
        if self._selected_event_key == "auto" and celebration_for_date() is None:
            return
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
