"""Date-aware, low-noise seasonal celebrations for the desktop shell.

The calendar logic is intentionally independent from Tor and proxy lifecycle code.
New occasions can be added to EVENTS without changing the app's networking stack.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QRectF,
    QSettings,
    QTimer,
    Qt,
)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
)
from torproxy.paths import resource_path


@dataclass(frozen=True)
class CelebrationEvent:
    """One calendar event and its small, self-contained visual identity."""

    key: str
    emoji: str
    title_en: str
    title_fa: str
    message_en: str
    message_fa: str
    colors: tuple[str, ...]
    month: int | None = None
    start_day: int | None = None
    end_day: int | None = None
    ordinal_day: int | None = None
    artwork: str | None = None

    def matches(self, day: date) -> bool:
        if self.ordinal_day is not None:
            return day.timetuple().tm_yday == self.ordinal_day
        if self.month is None or self.start_day is None or self.end_day is None:
            return False
        return day.month == self.month and self.start_day <= day.day <= self.end_day

    def localized_copy(self, language: str) -> tuple[str, str]:
        if language == "fa":
            return self.title_fa, self.message_fa
        return self.title_en, self.message_en


# Yalda and Nowruz use short Gregorian windows because their Solar Hijri dates
# can land on either side of a Gregorian date boundary in different years.
EVENTS: tuple[CelebrationEvent, ...] = (
    CelebrationEvent(
        key="yalda-night",
        emoji="🍉",
        title_en="Happy Yalda Night",
        title_fa="شب یلدا مبارک",
        message_en="May the longest night bring warmth, good stories, and brighter days.",
        message_fa="امیدواریم بلندترین شب سال پر از گرما، قصه‌های خوب و روزهای روشن‌تر باشد.",
        colors=("#e64b68", "#863f92"),
        month=12,
        start_day=20,
        end_day=21,
        artwork="yalda-card.svg",
    ),
    CelebrationEvent(
        key="christmas",
        emoji="🎄",
        title_en="Merry Christmas",
        title_fa="کریسمس مبارک",
        message_en="Wishing you a peaceful holiday season and a little extra joy.",
        message_fa="برای شما تعطیلاتی آرام و شادیِ بیشتر آرزو می‌کنیم.",
        colors=("#c94d5b", "#28734e"),
        month=12,
        start_day=24,
        end_day=26,
        artwork="christmas-card.jpg",
    ),
    CelebrationEvent(
        key="nowruz",
        emoji="🌱",
        title_en="Happy Nowruz",
        title_fa="نوروز مبارک",
        message_en="A fresh beginning, new ideas, and a year full of good connections.",
        message_fa="آغاز تازه، ایده‌های نو و سالی سرشار از ارتباط‌های خوب.",
        colors=("#159b84", "#78a94b"),
        month=3,
        start_day=20,
        end_day=23,
        artwork="nowruz-card.png",
    ),
    CelebrationEvent(
        key="pride-month",
        emoji="🏳️‍🌈",
        title_en="Happy Pride Month",
        title_fa="ماه افتخار مبارک",
        message_en="Celebrating dignity, inclusion, and the freedom to be yourself.",
        message_fa="به افتخار کرامت انسانی، فراگیری و آزادیِ خود بودن.",
        colors=("#e84d68", "#e89a43", "#d7c34b", "#4caa78", "#438bd1", "#895bc2"),
        month=6,
        start_day=1,
        end_day=30,
    ),
    CelebrationEvent(
        key="programmers-day",
        emoji="⌨️",
        title_en="Happy Programmer's Day",
        title_fa="روز برنامه‌نویس مبارک",
        message_en="Day 256: here's to the people who turn ideas into working software.",
        message_fa="روز ۲۵۶ سال؛ به افتخار کسانی که ایده‌ها را به نرم‌افزارهای واقعی تبدیل می‌کنند.",
        colors=("#3b82d6", "#845ec2"),
        ordinal_day=256,
    ),
)


def celebration_for_date(day: date | None = None) -> CelebrationEvent | None:
    """Return the active event for a local calendar date, if any."""
    current = day or date.today()
    return next((event for event in EVENTS if event.matches(current)), None)


def claim_celebration_announcement(event_key: str, year: int) -> bool:
    """Persist a once-per-event-per-year announcement claim.

    QSettings uses the platform's normal per-user settings location. A failed
    settings write is treated as non-fatal so a read-only profile can still
    enjoy the event during the current process lifetime.
    """
    settings = QSettings("TorProxy", "TorProxy")
    key = f"celebrations/seen/{int(year)}/{event_key}"
    try:
        if settings.value(key, False, type=bool):
            return False
        settings.setValue(key, True)
        settings.sync()
        return True
    except (OSError, RuntimeError, TypeError, ValueError):
        return True


class CelebrationBanner(QFrame):
    """A brief, dismissible, theme-aware event card over the Home surface."""
    _ARTWORK_CACHE: dict[str, QPixmap] = {}

    def __init__(self, parent, event: CelebrationEvent, language: str = "en"):
        super().__init__(parent)
        self._event = event
        self._language = language
        self._animate = True
        self._closing = False
        self.setObjectName("celebrationBanner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFixedHeight(104 if event.artwork else 88)
        self.setMinimumWidth(300)
        self.setMaximumWidth(560)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 10, 10, 10)
        layout.setSpacing(11)

        self.icon_label = QLabel(self)
        self.icon_label.setObjectName("celebrationIcon")
        self.icon_label.setFixedSize(112, 76)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setStyleSheet("font-size: 27px; background: transparent;")
        layout.addWidget(self.icon_label, 0)

        copy_layout = QVBoxLayout()
        copy_layout.setContentsMargins(0, 0, 0, 0)
        copy_layout.setSpacing(3)
        self.title_label = QLabel(self)
        self.title_label.setObjectName("celebrationTitle")
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 700; background: transparent;")
        self.message_label = QLabel(self)
        self.message_label.setObjectName("celebrationMessage")
        self.message_label.setWordWrap(True)
        self.message_label.setStyleSheet("font-size: 11px; background: transparent;")
        copy_layout.addWidget(self.title_label)
        copy_layout.addWidget(self.message_label)
        layout.addLayout(copy_layout, 1)

        self.dismiss_button = QToolButton(self)
        self.dismiss_button.setObjectName("celebrationDismiss")
        self.dismiss_button.setText("×")
        self.dismiss_button.setToolTip("Dismiss celebration")
        self.dismiss_button.setAutoRaise(True)
        self.dismiss_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dismiss_button.setFixedSize(26, 26)
        self.dismiss_button.setStyleSheet(
            "QToolButton { font-size: 20px; font-weight: 400; border: none; "
            "border-radius: 13px; background: transparent; } "
            "QToolButton:hover { background: rgba(127, 127, 127, 45); }"
        )
        self.dismiss_button.clicked.connect(self.dismiss)
        layout.addWidget(self.dismiss_button, 0, Qt.AlignmentFlag.AlignTop)

        self._opacity = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity)
        self._opacity.setOpacity(1.0)

        self._entry_position = QPropertyAnimation(self, b"pos", self)
        self._entry_position.setDuration(300)
        self._entry_position.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._entry_opacity = QPropertyAnimation(self._opacity, b"opacity", self)
        self._entry_opacity.setDuration(260)
        self._entry_opacity.setStartValue(0.0)
        self._entry_opacity.setEndValue(1.0)
        self._entry_opacity.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._exit_opacity = QPropertyAnimation(self._opacity, b"opacity", self)
        self._exit_opacity.setDuration(220)
        self._exit_opacity.setEndValue(0.0)
        self._exit_opacity.finished.connect(self.hide)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.setInterval(11000)
        self._dismiss_timer.timeout.connect(self.dismiss)

        if parent is not None:
            parent.installEventFilter(self)
        self.set_language(language)
        self.hide()

    def set_language(self, language: str) -> None:
        self._language = "fa" if language == "fa" else "en"
        title, message = self._event.localized_copy(self._language)
        self.title_label.setText(title)
        self.message_label.setText(message)
        self._set_artwork()
        self.title_label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.message_label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

    @classmethod
    def _load_artwork(cls, filename: str) -> QPixmap | None:
        cached = cls._ARTWORK_CACHE.get(filename)
        if cached is not None:
            return cached

        path = resource_path(f"assets/seasonal/{filename}")
        if filename.lower().endswith(".svg"):
            renderer = QSvgRenderer(path)
            if not renderer.isValid():
                return None
            source = QPixmap(224, 152)
            source.fill(Qt.GlobalColor.transparent)
            painter = QPainter(source)
            renderer.render(painter, QRectF(0.0, 0.0, 224.0, 152.0))
            painter.end()
        else:
            source = QPixmap(path)

        if source.isNull():
            return None

        width, height = 224, 152
        scaled = source.scaled(
            width,
            height,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        if scaled.isNull():
            return None

        artwork = QPixmap(width, height)
        artwork.fill(Qt.GlobalColor.transparent)
        painter = QPainter(artwork)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0.0, 0.0, float(width), float(height)), 16.0, 16.0)
        painter.setClipPath(clip)
        source_rect = QRectF(
            (scaled.width() - width) / 2.0,
            (scaled.height() - height) / 2.0,
            float(width),
            float(height),
        )
        painter.drawPixmap(QRectF(0.0, 0.0, float(width), float(height)), scaled, source_rect)
        painter.end()
        artwork.setDevicePixelRatio(2.0)
        cls._ARTWORK_CACHE[filename] = artwork
        return artwork

    def _set_artwork(self) -> None:
        pixmap = self._load_artwork(self._event.artwork) if self._event.artwork else None
        if pixmap is not None:
            self.setFixedHeight(104)
            self.icon_label.setFixedSize(112, 76)
            self.icon_label.setPixmap(pixmap)
            self.icon_label.setText("")
            self.icon_label.setToolTip(self._event.title_en)
            self.icon_label.setStyleSheet("background: transparent;")
            return

        self.setFixedHeight(88)
        self.icon_label.setFixedSize(44, 44)
        self.icon_label.setPixmap(QPixmap())
        self.icon_label.setText(self._event.emoji)
        self.icon_label.setToolTip("")
        self.icon_label.setStyleSheet("font-size: 27px; background: transparent;")

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(watched, event)

    def _place(self) -> None:
        host = self.parentWidget()
        if host is None:
            return
        target_width = max(300, min(560, host.width() - 32))
        self.setFixedWidth(target_width)
        top = 14
        window = host.window()
        title_bar = getattr(window, "title_bar", None)
        if title_bar is not None and title_bar.isVisible():
            top = title_bar.height() + 8
        self.move(max(12, (host.width() - self.width()) // 2), top)

    def show_for_event(self, event: CelebrationEvent, language: str, animate: bool = True) -> None:
        self._event = event
        self._animate = bool(animate)
        self._closing = False
        self._exit_opacity.stop()
        self._entry_position.stop()
        self._entry_opacity.stop()
        self.set_language(language)
        self._place()
        self.raise_()
        self.show()
        target = self.pos()
        if self._animate:
            self._opacity.setOpacity(0.0)
            self.move(target.x(), target.y() - 16)
            self._entry_position.setStartValue(self.pos())
            self._entry_position.setEndValue(target)
            self._entry_position.start()
            self._entry_opacity.start()
        else:
            self._opacity.setOpacity(1.0)
        self._dismiss_timer.start()

    def dismiss(self) -> None:
        if self._closing or not self.isVisible():
            return
        self._closing = True
        self._dismiss_timer.stop()
        self._entry_position.stop()
        self._entry_opacity.stop()
        if self._animate:
            self._exit_opacity.setStartValue(self._opacity.opacity())
            self._exit_opacity.start()
        else:
            self.hide()

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 14.0, 14.0)

        base = QColor(self.palette().color(self.backgroundRole()))
        if not base.isValid():
            base = QColor("#292630")
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        for index, value in enumerate(self._event.colors[:2]):
            color = QColor(value)
            color.setAlpha(38 + index * 10)
            gradient.setColorAt(float(index), color)
        if len(self._event.colors) == 1:
            gradient.setColorAt(1.0, QColor(base))
        painter.fillPath(path, gradient)

        border = QColor(self._event.colors[0])
        border.setAlpha(170)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(border, 1.15))
        painter.drawPath(path)

        if self._event.key == "pride-month":
            stripe = QLinearGradient(0.0, 0.0, float(self.width()), 0.0)
            colors = self._event.colors
            for index, value in enumerate(colors):
                stripe.setColorAt(index / max(1, len(colors) - 1), QColor(value))
            painter.save()
            painter.setClipPath(path)
            painter.fillRect(0, 0, self.width(), 4, stripe)
            painter.restore()
        else:
            painter.setPen(QPen(QColor(self._event.colors[-1]), 1.6))
            painter.drawPoint(self.width() - 28, 19)
            painter.drawPoint(self.width() - 39, 29)
            painter.drawPoint(self.width() - 20, 36)
        painter.end()
