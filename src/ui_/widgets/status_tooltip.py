"""A consistent, rounded tooltip bubble for all TorProxy widgets."""

from __future__ import annotations

import weakref

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPainter, QPen, QGuiApplication
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QToolTip, QWidget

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
        """Show a compact tooltip that always fits within its screen's work area."""
        value = str(text or "").strip()
        if not value:
            self.hide()
            return

        below = anchor_widget.mapToGlobal(
            QPoint(anchor_widget.width() // 2, anchor_widget.height())
        )
        above = anchor_widget.mapToGlobal(QPoint(anchor_widget.width() // 2, 0))
        anchor_center = anchor_widget.mapToGlobal(anchor_widget.rect().center())
        screen = (
            QGuiApplication.screenAt(anchor_center)
            or QGuiApplication.screenAt(below)
            or QGuiApplication.screenAt(QCursor.pos())
            or QGuiApplication.primaryScreen()
        )

        # A tooltip is transient help, not a diagnostic viewer. Bound both its
        # geometry and its text before measuring so a traceback or long blocker
        # can never create a giant off-screen window with only an edge visible.
        horizontal_margin = 16
        maximum_height = 320
        if screen is not None:
            area = screen.availableGeometry()
            max_width = max(1, area.width() - horizontal_margin * 2)
            max_height = max(1, min(maximum_height, area.height() - 32))
        else:
            area = None
            max_width = self._maximum_content_width + self._horizontal_padding * 2
            max_height = maximum_height

        content_width_limit = max(
            1,
            min(
                self._maximum_content_width,
                max_width - self._horizontal_padding * 2,
            ),
        )
        max_content_height = max(1, max_height - self._vertical_padding * 2)
        metrics = QFontMetrics(self._label.font())
        line_height = max(1, metrics.lineSpacing())
        average_character_width = max(1, metrics.averageCharWidth())
        visible_lines = max(1, max_content_height // line_height)
        characters_per_line = max(
            1, content_width_limit // average_character_width
        )
        character_limit = max(
            80, min(1200, visible_lines * characters_per_line)
        )
        if len(value) > character_limit:
            value = value[: character_limit - 1].rstrip() + "…"

        self._label.setText(value)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft)
        content_rect = metrics.boundingRect(
            QRect(0, 0, content_width_limit, max_content_height),
            flags,
            value,
        )
        content_width = max(
            1, min(content_width_limit, content_rect.width())
        )
        content_height = max(
            1, min(max_content_height, max(metrics.height(), content_rect.height()))
        )
        width = max(
            1,
            min(max_width, content_width + self._horizontal_padding * 2),
        )
        height = max(
            1,
            min(max_height, content_height + self._vertical_padding * 2),
        )
        self.setFixedSize(width, height)
        self._label.setGeometry(
            self._horizontal_padding,
            self._vertical_padding,
            max(1, width - self._horizontal_padding * 2),
            max(1, height - self._vertical_padding * 2),
        )

        if area is None:
            x = below.x() - width // 2
            y = below.y() + 8
        else:
            gap = 8
            min_x = area.left() + min(horizontal_margin, max(0, (area.width() - width) // 2))
            max_x = max(min_x, area.right() - horizontal_margin - width + 1)
            x = min(max(below.x() - width // 2, min_x), max_x)

            below_y = below.y() + gap
            above_y = above.y() - height - gap
            space_below = max(0, area.bottom() + 1 - below_y)
            space_above = max(0, above.y() - gap - area.top())
            max_y = max(area.top(), area.bottom() - height + 1)

            if height <= space_below:
                y = below_y
            elif height <= space_above:
                y = above_y
            elif space_below >= space_above:
                y = min(max(below_y, area.top()), max_y)
            else:
                y = min(max(above_y, area.top()), max_y)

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
            # The custom bubble replaces Qt's native QTipLabel. Explicitly
            # dismiss any native tooltip that may already be visible (including
            # one opened by a direct QToolTip.showText() call) before showing
            # the custom surface. Returning True below prevents this event
            # from asking QWidget to create another native tooltip.
            QToolTip.hideText()
            text = self._tooltip_text(watched, event)
            if not text:
                self._bubble.hide()
                self._active_widget = None
                event.accept()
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
