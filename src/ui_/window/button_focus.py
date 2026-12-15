"""Keep button focus, pointer feedback and checked state independent."""

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QWidget

from config import CONFIG
from ui_.window.design import desktop_palette, visual_theme_key


class _ButtonFocusRing(QWidget):
    """A single keyboard cue around the whole control, never its icon or text."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(desktop_palette(CONFIG.get("mode", "dark"), visual_theme_key()).accent), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        painter.end()


def has_keyboard_focus(button):
    return button.hasFocus() and bool(button.property("keyboardFocusVisible"))


class ButtonFocusPolicy(QObject):
    """Leave editors alone and let checkable controls keep their actual state."""

    @staticmethod
    def _show_ring(button, visible):
        if button.property("buttonOwnsFocusRing"):
            button.update()
            return
        ring = getattr(button, "_keyboard_focus_ring", None)
        if visible:
            if ring is None:
                ring = button._keyboard_focus_ring = _ButtonFocusRing(button)
            ring.setGeometry(button.rect())
            ring.raise_()
            ring.show()
        elif ring is not None:
            ring.hide()

    def _set_keyboard_focus(self, button, visible):
        button.setProperty("keyboardFocusVisible", visible)
        self._show_ring(button, visible)

    def eventFilter(self, button, event):
        if not isinstance(button, QAbstractButton):
            return False
        kind = event.type()
        if kind == QEvent.Type.FocusIn:
            reason = event.reason()
            if reason in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
                self._show_ring(button, bool(button.property("keyboardFocusVisible")))
            else:
                self._set_keyboard_focus(button, reason != Qt.FocusReason.MouseFocusReason)
        elif kind == QEvent.Type.FocusOut:
            self._show_ring(button, False)
        elif kind == QEvent.Type.KeyPress and button.hasFocus():
            # Modifier-only presses (especially Ctrl) do not mean the user
            # has started keyboard navigation. Showing a focus ring here
            # adds a second, rectangular outline around custom glass buttons.
            if event.key() in (
                Qt.Key.Key_Control,
                Qt.Key.Key_Shift,
                Qt.Key.Key_Alt,
                Qt.Key.Key_Meta,
            ):
                return False
            if not has_keyboard_focus(button):
                self._set_keyboard_focus(button, True)
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if event.button() == Qt.MouseButton.LeftButton:
                # Leave Qt's actual focus alone so activation and tab order
                # still work. Pointer feedback never sets the keyboard cue.
                self._set_keyboard_focus(button, False)
        elif kind == QEvent.Type.Resize and has_keyboard_focus(button):
            self._show_ring(button, True)
        return False


def install_button_focus_policy(app):
    if getattr(app, "_button_focus_policy", None) is not None:
        return app._button_focus_policy
    policy = ButtonFocusPolicy(app)
    app._button_focus_policy = policy
    app.installEventFilter(policy)
    return policy
