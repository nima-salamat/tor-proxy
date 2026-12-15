"""Route application tooltips through one native Qt tooltip surface."""

from __future__ import annotations

import logging
import weakref

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QMenu, QToolTip, QWidget

logger = logging.getLogger(__name__)


class StatusTooltipController(QObject):
    """Keep one tooltip path and let Qt own its native tooltip surface."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self._application = weakref.ref(app)
        self._active_widget = None
        self._mode = "dark"
        self._visual_theme = None
        app.installEventFilter(self)

    @property
    def bubble(self):
        # Compatibility shim for older callers/tests. No child overlay is
        # created: Qt owns and paints the one native tooltip surface.
        return None

    def set_theme_mode(self, mode: str, visual_theme: str | None = None) -> None:
        self._mode = str(mode or "dark")
        self._visual_theme = visual_theme

    @staticmethod
    def _tooltip_text(watched: QWidget, event: QEvent) -> str:
        text = str(watched.toolTip() or "").strip()
        if isinstance(watched, QMenu):
            action = watched.actionAt(event.pos())
            if action is not None:
                action_tooltip = str(action.toolTip() or "").strip()
                action_status_tip = str(action.statusTip() or "").strip()
                action_label = str(action.text() or "").strip()
                if action_tooltip and action_tooltip != action_label:
                    text = action_tooltip
                else:
                    text = action_status_tip or action_tooltip or text
        return text

    def eventFilter(self, watched, event) -> bool:
        event_type = event.type()
        if event_type == QEvent.Type.ToolTip:
            if not isinstance(watched, QWidget):
                QToolTip.hideText()
                event.accept()
                return True

            text = self._tooltip_text(watched, event)
            if text:
                # Do not create a second in-window QLabel/QWidget overlay.
                # A native Qt tooltip has its own correctly managed surface,
                # geometry and clipping on X11, Wayland and Windows.
                QToolTip.showText(event.globalPos(), text, watched)
                self._active_widget = weakref.ref(watched)
            else:
                QToolTip.hideText()
                self._active_widget = None
            event.accept()
            return True

        active = self._active_widget() if self._active_widget is not None else None
        if watched is active and event_type in (
            QEvent.Type.Leave,
            QEvent.Type.Hide,
            QEvent.Type.Close,
            QEvent.Type.Destroy,
        ):
            QToolTip.hideText()
            self._active_widget = None
        elif event_type in (
            QEvent.Type.ApplicationDeactivate,
            QEvent.Type.WindowDeactivate,
        ):
            QToolTip.hideText()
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
