"""A consistent, rounded tooltip bubble for all TorProxy widgets."""

from __future__ import annotations

import logging
import weakref

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QTimer, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QToolTip, QWidget

from ui_.window.design import desktop_palette

logger = logging.getLogger(__name__)


class StatusTooltipBubble(QWidget):
    """Paint a rounded tooltip surface instead of relying on the native QTipLabel."""

    def __init__(self, parent: QWidget | None = None):
        # This is an in-window overlay, not a native Qt.ToolTip top-level
        # window. Wayland compositors control the placement of unparented
        # tooltip windows, which can leave a second misplaced text surface.
        super().__init__(parent)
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
        """Show the tooltip as a child overlay in the anchor's top-level window."""
        value = str(text or "").strip()
        if not value:
            self.hide()
            return

        # Menus are separate top-level popup widgets. Prefer their owning
        # window when available so the tooltip is not clipped to the menu's
        # small rectangle; ordinary controls use their own top-level window.
        parent = anchor_widget.window()
        if isinstance(anchor_widget, QMenu):
            owner = anchor_widget.parentWidget()
            if owner is not None:
                parent = owner.window()

        if self.parentWidget() is not parent:
            self.hide()
            self.setParent(parent)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setAutoFillBackground(False)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        parent_rect = parent.contentsRect()
        anchor_top_left = anchor_widget.mapTo(parent, QPoint(0, 0))
        anchor_rect = QRect(anchor_top_left, anchor_widget.size())

        # The overlay is clipped to its owning window, so keep its full
        # geometry within that window rather than relying on unsupported
        # global placement of a parentless Qt.ToolTip on Wayland.
        margin = 8
        max_width = max(1, parent_rect.width() - margin * 2)
        max_height = max(1, min(320, parent_rect.height() - margin * 2))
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
            1, min(1200, visible_lines * characters_per_line)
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
        content_width = max(1, min(content_width_limit, content_rect.width()))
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

        x = anchor_rect.center().x() - width // 2
        min_x = parent_rect.left() + min(
            margin, max(0, (parent_rect.width() - width) // 2)
        )
        max_x = max(min_x, parent_rect.right() - margin - width + 1)
        x = min(max(x, min_x), max_x)

        gap = 8
        below_y = anchor_rect.bottom() + 1 + gap
        above_y = anchor_rect.top() - height - gap
        space_below = max(0, parent_rect.bottom() + 1 - margin - below_y)
        space_above = max(0, anchor_rect.top() - margin - gap - parent_rect.top())
        max_y = max(parent_rect.top() + margin, parent_rect.bottom() - margin - height + 1)

        if height <= space_below:
            y = below_y
        elif height <= space_above:
            y = above_y
        elif space_below >= space_above:
            y = min(max(below_y, parent_rect.top() + margin), max_y)
        else:
            y = min(max(above_y, parent_rect.top() + margin), max_y)

        self.setGeometry(x, y, width, height)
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
        self._active_tooltip_restore = None
        self._bubble = StatusTooltipBubble()
        app.installEventFilter(self)

    @property
    def bubble(self) -> StatusTooltipBubble:
        return self._bubble

    def set_theme_mode(self, mode: str, visual_theme: str | None = None) -> None:
        self._bubble.set_theme_mode(mode, visual_theme)

    def _tooltip_text(self, watched: QWidget, event: QEvent) -> str:
        text = str(watched.toolTip() or "").strip()
        if not text and self._active_widget is not None:
            active = self._active_widget()
            if active is watched:
                text = str(
                    getattr(watched, "_torproxy_i18n_rendered_toolTip", "")
                    or self._active_tooltip_restore
                    or ""
                ).strip()
        if isinstance(watched, QMenu):
            action = watched.actionAt(event.pos())
            if action is not None:
                text = str(action.toolTip() or action.statusTip() or text).strip()
        return text

    def _restore_native_tooltip(self) -> None:
        """Restore the widget tooltip after the pointer leaves its custom bubble."""
        active = self._active_widget() if self._active_widget is not None else None
        original = self._active_tooltip_restore
        self._active_widget = None
        self._active_tooltip_restore = None
        if active is not None and original:
            try:
                # LanguageManager may have updated the localized tooltip while
                # it was suspended. Prefer its latest rendered value.
                latest = str(
                    getattr(active, "_torproxy_i18n_rendered_toolTip", "") or original
                )
                setattr(active, "_torproxy_tooltip_suspended", False)
                if not str(active.toolTip() or "").strip():
                    active.setToolTip(latest)
            except RuntimeError:
                # The hovered widget may already have been deleted.
                pass

    def eventFilter(self, watched, event) -> bool:
        event_type = event.type()
        if event_type == QEvent.Type.ToolTip:
            # One source of truth while hovering: the custom bubble. Temporarily
            # clear the native tooltip property on the hovered widget as well
            # as dismiss QTipLabel. This prevents Qt/platform code from opening
            # a second native tooltip after the custom event has been handled.
            QToolTip.hideText()
            previous = self._active_widget() if self._active_widget is not None else None
            if previous is not watched:
                self._restore_native_tooltip()

            if not isinstance(watched, QWidget):
                self._bubble.hide()
                event.accept()
                return True

            text = self._tooltip_text(watched, event)
            if not text:
                self._bubble.hide()
                self._restore_native_tooltip()
                event.accept()
                return True

            native_text = str(watched.toolTip() or "").strip()
            if not native_text and previous is watched:
                native_text = str(
                    getattr(watched, "_torproxy_i18n_rendered_toolTip", "")
                    or self._active_tooltip_restore
                    or ""
                ).strip()
            self._active_widget = weakref.ref(watched)
            self._active_tooltip_restore = native_text
            if native_text:
                setattr(watched, "_torproxy_tooltip_suspended", True)
                watched.setToolTip("")

            logger.info(
                "Custom tooltip shown: target=%s (%s), text=%r, owner=%s",
                type(watched).__name__,
                watched.objectName() or "<unnamed>",
                text[:180],
                type(watched.window()).__name__,
            )
            self._bubble.show_for(watched, text)
            logger.info(
                "Custom tooltip overlay geometry: %s (%s) -> %s in %s",
                type(watched).__name__,
                watched.objectName() or "<unnamed>",
                self._bubble.geometry().getRect(),
                type(self._bubble.parentWidget()).__name__
                if self._bubble.parentWidget() is not None else "<no parent>",
            )
            event.accept()

            # A few platform styles schedule their native QTipLabel after the
            # help event. Hide it once more on the next event-loop turn.
            QTimer.singleShot(0, QToolTip.hideText)
            return True

        active = self._active_widget() if self._active_widget is not None else None
        if watched is active and event_type in (
            QEvent.Type.Leave,
            QEvent.Type.Hide,
            QEvent.Type.Close,
            QEvent.Type.Destroy,
        ):
            self._bubble.hide()
            self._restore_native_tooltip()
        elif event_type in (
            QEvent.Type.ApplicationDeactivate,
            QEvent.Type.WindowDeactivate,
        ):
            self._bubble.hide()
            self._restore_native_tooltip()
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
