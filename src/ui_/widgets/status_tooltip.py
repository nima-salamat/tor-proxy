"""A consistent, rounded tooltip bubble for all TorProxy widgets."""

from __future__ import annotations

import weakref

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPainter, QPen, QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QWidget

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
        self.setObjectName("torproxyTooltipBubble")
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
        self._label.setObjectName("torproxyTooltipText")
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

    @property
    def text(self) -> str:
        return self._label.text()

    def set_theme_mode(self, mode: str, visual_theme: str | None = None) -> None:
        """Synchronize both painted surface and text with the selected app theme."""
        palette = desktop_palette(mode, visual_theme)
        self._background = QColor(palette.surface)
        self._border = QColor(palette.border)
        self._foreground = QColor(palette.text)
        self._label.setStyleSheet(
            "QLabel#torproxyTooltipText {"
            f" color: {palette.text};"
            " background: transparent;"
            " border: none;"
            " padding: 0;"
            "}"
        )
        self.update()

    def show_for(self, anchor_widget: QWidget, text: str) -> None:
        """Display a tooltip below its owner, or above it when the screen is short."""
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
            painter.drawRoundedRect(rect, self._corner_radius, self._corner_radius)
        painter.end()


class StatusTooltipController(QObject):
    """Replace native widget/menu-action tooltips with one consistent bubble."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._application = weakref.ref(app)
        self._active_widget = None
        self._bubble = StatusTooltipBubble()
        app.installEventFilter(self)

    @property
    def bubble(self) -> StatusTooltipBubble:
        return self._bubble

    def set_theme_mode(self, mode: str, visual_theme: str | None = None) -> None:
        self._bubble.set_theme_mode(mode, visual_theme)

    @staticmethod
    def _tooltip_text(watched: QWidget, event: QEvent) -> str:
        text = str(watched.toolTip() or "").strip()
        if isinstance(watched, QMenu):
            action = watched.actionAt(event.pos())
            if action is not None:
                text = str(action.toolTip() or action.statusTip() or text).strip()
        return text

    def eventFilter(self, watched, event) -> bool:
        event_type = event.type()
        if event_type == QEvent.Type.ToolTip and isinstance(watched, QWidget):
            text = self._tooltip_text(watched, event)
            if not text:
                self._bubble.hide()
                self._active_widget = None
                return True
            self._active_widget = weakref.ref(watched)
            self._bubble.show_for(watched, text)
            event.accept()
            return True

        active = self._active_widget() if self._active_widget is not None else None
        if watched is active and event_type in (
            QEvent.Type.Leave,
            QEvent.Type.Hide,
            QEvent.Type.Close,
            QEvent.Type.Destroy,
        ):
            self._bubble.hide()
            self._active_widget = None
        elif event_type in (
            QEvent.Type.ApplicationDeactivate,
            QEvent.Type.WindowDeactivate,
        ):
            self._bubble.hide()
            self._active_widget = None
        return False


def install_status_tooltip_controller(
    app: QApplication,
    mode: str = "dark",
    visual_theme: str | None = None,
) -> StatusTooltipController:
    """Install exactly one tooltip controller for the entire application."""
    controller = getattr(app, "_torproxy_tooltip_controller", None)
    if controller is None:
        controller = StatusTooltipController(app)
        setattr(app, "_torproxy_tooltip_controller", controller)
    controller.set_theme_mode(mode, visual_theme)
    return controller
