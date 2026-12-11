"""A small, fully themed tooltip bubble for the Home connection capsule."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPainter, QPen, QGuiApplication
from PySide6.QtWidgets import QLabel, QWidget

from ui_.window.design import desktop_palette


class StatusTooltipBubble(QWidget):
    """Paint a rounded tooltip surface instead of relying on the native QTipLabel."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setObjectName("statusTooltipBubble")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._background = QColor("#2a272f")
        self._border = QColor("#443e4d")
        self._foreground = QColor("#f4f0f8")
        self._corner_radius = 9.0
        self._horizontal_padding = 14
        self._vertical_padding = 9
        self._maximum_content_width = 500

        self._label = QLabel(self)
        self._label.setObjectName("statusTooltipText")
        self._label.setWordWrap(True)
        self._label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.set_theme_mode("dark")
        self.hide()

    @property
    def background_color(self) -> QColor:
        return QColor(self._background)

    @property
    def foreground_color(self) -> QColor:
        return QColor(self._foreground)

    @property
    def corner_radius(self) -> float:
        return self._corner_radius

    def set_theme_mode(self, mode: str, visual_theme: str | None = None) -> None:
        """Synchronize both painted surface and text with the selected app theme."""
        palette = desktop_palette(mode, visual_theme)
        self._background = QColor(palette.surface)
        self._border = QColor(palette.border)
        self._foreground = QColor(palette.text)
        self._label.setStyleSheet(
            "QLabel#statusTooltipText {"
            f" color: {palette.text};"
            " background: transparent;"
            " border: none;"
            " padding: 0;"
            "}"
        )
        self.update()

    def show_for(self, anchor_widget: QWidget, text: str) -> None:
        """Display text below the capsule, or above it when the screen is short."""
        value = str(text or "").strip()
        if not value:
            self.hide()
            return

        self._label.setText(value)
        metrics = QFontMetrics(self._label.font())
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft)
        content_rect = metrics.boundingRect(
            QRect(0, 0, self._maximum_content_width, 2000),
            flags,
            value,
        )
        content_width = max(1, min(self._maximum_content_width, content_rect.width()))
        content_height = max(metrics.height(), content_rect.height())
        width = content_width + self._horizontal_padding * 2
        height = content_height + self._vertical_padding * 2
        self.setFixedSize(width, height)
        self._label.setGeometry(
            self._horizontal_padding,
            self._vertical_padding,
            width - self._horizontal_padding * 2,
            height - self._vertical_padding * 2,
        )

        below = anchor_widget.mapToGlobal(
            QPoint(anchor_widget.width() // 2, anchor_widget.height())
        )
        above = anchor_widget.mapToGlobal(QPoint(anchor_widget.width() // 2, 0))
        screen = (
            QGuiApplication.screenAt(below)
            or QGuiApplication.screenAt(QCursor.pos())
            or QGuiApplication.primaryScreen()
        )
        if screen is None:
            x = below.x() - width // 2
            y = below.y() + 8
        else:
            area = screen.availableGeometry()
            gap = 8
            below_y = below.y() + gap
            above_y = above.y() - height - gap
            max_y = max(area.top(), area.bottom() - height + 1)
            if below_y + height <= area.bottom() + 1:
                y = below_y
            elif above_y >= area.top():
                y = above_y
            else:
                y = min(max(below_y, area.top()), max_y)
            max_x = max(area.left(), area.right() - width + 1)
            x = min(max(below.x() - width // 2, area.left()), max_x)

        self.move(x, y)
        self.show()
        self.raise_()

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() > 0 and rect.height() > 0:
            painter.setPen(QPen(self._border, 1.0))
            painter.setBrush(self._background)
            painter.drawRoundedRect(
                rect,
                self._corner_radius,
                self._corner_radius,
            )
        painter.end()
