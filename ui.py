from collections import deque
import importlib
import json
from contextlib import contextmanager, nullcontext
import ctypes
import math
import time
from ctypes import wintypes

from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QWidget,
    QLabel,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QToolButton,
    QButtonGroup,
    QFrame,
    QSystemTrayIcon,
    QWidgetAction,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QLinearGradient,
    QPen,
    QPalette,
    QMouseEvent,
    QPixmap,
)
from ui_.window.design import (
    VISUAL_THEMES, desktop_palette, desktop_stylesheet, desktop_theme_overrides,
    visual_theme_key,
)
from PySide6.QtCore import QEvent, QThread, QThreadPool, QTimer, Qt, Signal, QObject, QSize, QPoint, QPointF, QRect, QRectF
import qtawesome as qta
from ui_.window.theme_transition import ThemeCrossfade
from ui_.window.theme import (
    prefetch_system_animations_enabled,
    resolve_system_theme,
    system_animations_enabled,
)
from ui_.window.i18n import (
    get_language_manager,
    set_application_language,
    set_localized_text,
    set_localized_tooltip,
    translate_text,
)
from utils import resource_path
import logging
from config import CONFIG, IS_WINDOWS
from torproxy.windows_performance import temporary_interactive_thread_priority
from ui_.worker.worker import Worker
from ui_.window.proxy_window import ProxyWindow
from ui_.window.custom_titlebar import CustomTitleBar
from ui_.window.dialogs import QMessageBox, ExitConfirmDialog
logger = logging.getLogger(__name__)

_THEME_STYLESHEET_CACHE = {}


# Native hit-test values used by custom Windows title bars and resize borders.
_HTCLIENT = 1
_HTCAPTION = 2
_HTMAXBUTTON = 9
_HTLEFT = 10
_HTRIGHT = 11
_HTTOP = 12
_HTTOPLEFT = 13
_HTTOPRIGHT = 14
_HTBOTTOM = 15
_HTBOTTOMLEFT = 16
_HTBOTTOMRIGHT = 17
_WM_NCCALCSIZE = 0x0083
_WM_NCHITTEST = 0x0084
_WM_SYSKEYDOWN = 0x0104
_WM_SYSCOMMAND = 0x0112
_WM_NCRBUTTONUP = 0x00A5
_SC_KEYMENU = 0xF100
_SC_MOVE = 0xF010
_SC_SIZE = 0xF000
_SC_CLOSE = 0xF060
_VK_SPACE = 0x20
_WM_DPICHANGED = 0x02E0
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_EXTENDED_FRAME_BOUNDS = 9
_DWMWA_BORDER_COLOR = 34
_DWMWA_COLOR_NONE = 0xFFFFFFFE
_WM_NCMOUSEMOVE = 0x00A0
_WM_NCMOUSEMOVE = 0x00A0
_WM_NCLBUTTONDOWN = 0x00A1
_WM_NCLBUTTONUP = 0x00A2
_WM_NCLBUTTONDBLCLK = 0x00A3
_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONUP = 0x0202
_WM_CAPTURECHANGED = 0x0215
_WM_NCMOUSELEAVE = 0x02A2
_WM_MOVING = 0x0216
_WM_ENTERSIZEMOVE = 0x0231
_WM_EXITSIZEMOVE = 0x0232

# A custom Qt title bar still needs an overlapped top-level HWND on Windows.
# These styles let the shell perform native minimize/restore and taskbar effects.
_WS_POPUP = 0x80000000
_WS_CAPTION = 0x00C00000
_WS_SYSMENU = 0x00080000
_WS_THICKFRAME = 0x00040000
_WS_MINIMIZEBOX = 0x00020000
_WS_MAXIMIZEBOX = 0x00010000
_WS_OVERLAPPEDWINDOW = (
    _WS_CAPTION | _WS_SYSMENU | _WS_THICKFRAME
    | _WS_MINIMIZEBOX | _WS_MAXIMIZEBOX
)



class _MONITORINFO(ctypes.Structure):
    _fields_ = (
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    )


def _native_point_to_logical(point, dpi_scale=1.0):
    """Convert physical screen pixels to Qt logical coordinates for one monitor."""
    try:
        ratio = max(0.1, float(dpi_scale))
    except (TypeError, ValueError):
        ratio = 1.0
    return QPoint(round(point.x() / ratio), round(point.y() / ratio))


def _native_resize_hit_test(point, window_rect, border=8):
    """Return the Win32 resize hit-test code for an edge or corner."""
    if border <= 0 or not window_rect.contains(point):
        return None

    on_left = point.x() < window_rect.left() + border
    on_right = point.x() > window_rect.right() - border
    on_top = point.y() < window_rect.top() + border
    on_bottom = point.y() > window_rect.bottom() - border

    if on_top and on_left:
        return _HTTOPLEFT
    if on_top and on_right:
        return _HTTOPRIGHT
    if on_bottom and on_left:
        return _HTBOTTOMLEFT
    if on_bottom and on_right:
        return _HTBOTTOMRIGHT
    if on_left:
        return _HTLEFT
    if on_right:
        return _HTRIGHT
    if on_top:
        return _HTTOP
    if on_bottom:
        return _HTBOTTOM
    return None


def _native_resize_border(dpi_scale: float, logical_border: int = 8) -> int:
    """Scale the logical resize grab band into the active window DPI space."""
    try:
        scale = max(1.0, float(dpi_scale))
    except (TypeError, ValueError, OverflowError):
        scale = 1.0
    try:
        logical = max(1, int(logical_border))
    except (TypeError, ValueError, OverflowError):
        logical = 8
    return max(1, round(logical * scale))


def _native_titlebar_hit_test(point, titlebar_rect, maximize_rect, other_button_rects):
    """Use Windows' native maximize hit target while keeping other Qt controls client-side."""
    if maximize_rect.contains(point):
        # This Win32 hit code enables the operating system's own Snap Layouts flyout.
        return _HTMAXBUTTON
    if any(rect.contains(point) for rect in other_button_rects):
        return _HTCLIENT
    if titlebar_rect.contains(point):
        # Blank caption space supports native dragging and the Alt+Space system menu.
        return _HTCAPTION
    return None


def _clamp_window_rect_to_work_area(
    window_rect, work_area, visible_width=88, visible_titlebar=28
):
    """Keep a useful grab area visible without issuing another window move."""
    width = max(1, int(window_rect.width()))
    height = max(1, int(window_rect.height()))
    visible_width = min(max(1, int(visible_width)), width, max(1, work_area.width()))
    visible_titlebar = min(
        max(1, int(visible_titlebar)), height, max(1, work_area.height())
    )

    min_x = work_area.left() - width + visible_width
    max_x = work_area.right() - visible_width + 1
    min_y = work_area.top()
    max_y = work_area.bottom() - visible_titlebar + 1

    left = min(max(window_rect.left(), min_x), max_x)
    top = min(max(window_rect.top(), min_y), max_y)
    return QRect(left, top, width, height)


def _native_main_window_style(style):
    """Keep a Qt custom frame while exposing normal Windows main-window semantics."""
    current_style = int(style) & 0xFFFFFFFF
    return (current_style & ~_WS_POPUP) | _WS_OVERLAPPEDWINDOW


def _theme_stylesheet(mode):
    """Build each QDarkStyle stylesheet once, outside the first theme interaction."""
    cache_key = (mode, visual_theme_key())
    cached = _THEME_STYLESHEET_CACHE.get(cache_key)
    if cached is None:
        cached = desktop_stylesheet(mode)
        _THEME_STYLESHEET_CACHE[cache_key] = cached
    return cached


class GlassIsland(QFrame):
    """Antialiased glass capsule with one continuous, uniform perimeter."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("menuBarCorner")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self._top_color = QColor("#ffffff")
        self._bottom_color = QColor("#e8edf4")
        self._outline_color = QColor("#78869a")

    def set_palette(self, top: str, bottom: str, outline: str) -> None:
        colors = (QColor(top), QColor(bottom), QColor(outline))
        if not all(color.isValid() for color in colors):
            return
        if colors != (self._top_color, self._bottom_color, self._outline_color):
            self._top_color, self._bottom_color, self._outline_color = colors
            self.update()

    def paintEvent(self, event) -> None:
        del event
        outer = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        if outer.width() <= 2 or outer.height() <= 2:
            return

        top = QColor(self._top_color)
        top.setAlpha(247)
        bottom = QColor(self._bottom_color)
        bottom.setAlpha(242)
        outline = QColor(self._outline_color)
        outline.setAlpha(170)

        gradient = QLinearGradient(outer.topLeft(), outer.bottomLeft())
        gradient.setColorAt(0.0, top)
        gradient.setColorAt(1.0, bottom)
        capsule = QPainterPath()
        radius = outer.height() / 2.0
        capsule.addRoundedRect(outer, radius, radius)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(outline, 1.0))
        painter.setBrush(gradient)
        painter.drawPath(capsule)
        painter.end()


class _ReleaseSafeButton(QPushButton):
    """Shared mouse-safe button with keyboard-only focus coloring."""

    _RESET_PRESS_EVENTS = frozenset({
        QEvent.Type.Hide,
        QEvent.Type.EnabledChange,
    })

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._keyboard_focus = False
        self.setProperty("keyboardFocus", False)

    def _set_keyboard_focus(self, focused):
        focused = bool(focused)
        if focused == self._keyboard_focus:
            return
        self._keyboard_focus = focused
        self.setProperty("keyboardFocus", focused)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def focusInEvent(self, event):
        self._set_keyboard_focus(
            event.reason() in (
                Qt.FocusReason.TabFocusReason,
                Qt.FocusReason.BacktabFocusReason,
                Qt.FocusReason.ShortcutFocusReason,
            )
        )
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self._set_keyboard_focus(False)
        super().focusOutEvent(event)

    def event(self, event):
        result = super().event(event)
        kind = event.type()
        released_left = (
            kind == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
        )
        if (kind in self._RESET_PRESS_EVENTS or released_left) and self.isDown():
            # setDown(False) only clears transient press feedback; it does not
            # clear a checkable button's independent checked/toggled state.
            self.setDown(False)
            self.update()
        return result


class _HomeIslandMouseReleaseGuard(QObject):
    """Recover a stuck Home button if Windows delivers no Qt release event.

    Qt's ordinary press/release path is left alone. On Windows only, a small
    poll watches the physical left-button state while a Home control is held.
    If the pointer has left the glass island and the physical button is up,
    the original control is reset even when the release happened outside the
    application and Qt never received a MouseButtonRelease event.
    """

    _WINDOW_LOSS_EVENTS = frozenset({
        QEvent.Type.WindowDeactivate,
        QEvent.Type.ApplicationDeactivate,
        QEvent.Type.WindowStateChange,
        QEvent.Type.Close,
    })
    _NATIVE_RELEASE_GRACE_MS = 45

    def __init__(self, parent=None):
        super().__init__(parent)
        self._buttons = ()
        self._panel = None
        self._pressed_button = None
        self._pending_release_button = None
        self._native_release_candidate = False
        self._pending_clear_panel_hover = False
        self._user32 = None
        self._get_async_key_state = None

        self._release_timer = QTimer(self)
        self._release_timer.setSingleShot(True)
        self._release_timer.timeout.connect(self._finish_pending_release)

        self._native_poll_timer = QTimer(self)
        self._native_poll_timer.setInterval(16)
        self._native_poll_timer.timeout.connect(self._poll_native_release_state)

    def set_buttons(self, buttons):
        self._buttons = tuple(button for button in buttons if button is not None)

    def set_panel(self, panel):
        self._panel = panel

    @staticmethod
    def _reset_button(button):
        if button is None:
            return
        try:
            if button.isDown():
                button.setDown(False)
                button.update()
        except RuntimeError:
            # The window may have destroyed the button during shutdown.
            return

    def _left_button_is_down(self):
        if not IS_WINDOWS:
            return True
        try:
            if self._get_async_key_state is None:
                self._user32 = self._user32 or ctypes.WinDLL(
                    "user32", use_last_error=True
                )
                get_state = self._user32.GetAsyncKeyState
                get_state.argtypes = (ctypes.c_int,)
                get_state.restype = ctypes.c_short
                self._get_async_key_state = get_state
            return bool(self._get_async_key_state(0x01) & 0x8000)  # VK_LBUTTON
        except (AttributeError, OSError, TypeError, ValueError):
            # Do not guess that the user released the button if OS polling failed.
            logger.debug("Could not query the physical left mouse button state.", exc_info=True)
            return True

    def _cursor_position(self):
        return QCursor.pos()

    def _cursor_outside_button(self, button):
        try:
            if button is None or not button.isVisible():
                return True
            return not button.rect().contains(
                button.mapFromGlobal(self._cursor_position())
            )
        except RuntimeError:
            return True

    def _clear_button_hover(self, button):
        """Clear Qt's stale mouse-over state and custom hover painting."""
        if button is None:
            return
        try:
            button.setAttribute(Qt.WidgetAttribute.WA_UnderMouse, False)
            set_hovered = getattr(button, "_set_hovered", None)
            if callable(set_hovered):
                set_hovered(False)
            # Some native capture-loss sequences omit Leave entirely. Deliver
            # the equivalent event only after the pointer is known to be out.
            QApplication.sendEvent(button, QEvent(QEvent.Type.Leave))
            button.update()
        except RuntimeError:
            return

    def _clear_panel_hover_state(self):
        """The cursor is outside the complete glass island; none of its controls hover."""
        for button in self._buttons:
            self._clear_button_hover(button)

    def _cursor_outside_panel(self):
        panel = self._panel
        if panel is None:
            return False
        try:
            if not panel.isVisible():
                return True

            local_position = panel.mapFromGlobal(self._cursor_position())
            outer = QRectF(panel.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
            if not outer.contains(QPointF(local_position)):
                return True

            # GlassIsland is painted as a capsule, not as a rectangular box.
            # Treat its transparent rounded corners as outside the clickable panel.
            radius = min(outer.width() / 2.0, outer.height() / 2.0)
            center_y = outer.center().y()
            left_center_x = outer.left() + radius
            right_center_x = outer.right() - radius

            if local_position.x() < left_center_x:
                dx = left_center_x - local_position.x()
                dy = center_y - local_position.y()
                return dx * dx + dy * dy > radius * radius
            if local_position.x() > right_center_x:
                dx = local_position.x() - right_center_x
                dy = center_y - local_position.y()
                return dx * dx + dy * dy > radius * radius
            return False
        except RuntimeError:
            return True

    def _cancel_pending_release(self, button=None):
        pending = self._pending_release_button
        if pending is None or (button is not None and pending is not button):
            return
        self._pending_release_button = None
        self._native_release_candidate = False
        self._pending_clear_panel_hover = False
        self._release_timer.stop()

    def _schedule_release(
        self,
        button,
        *,
        delay_ms=0,
        native_candidate=False,
        clear_panel_hover=False,
    ):
        if button is None:
            return
        self._pending_release_button = button
        self._native_release_candidate = bool(native_candidate)
        self._pending_clear_panel_hover = (
            self._pending_clear_panel_hover or bool(clear_panel_hover)
        )
        if not self._release_timer.isActive():
            self._release_timer.start(max(0, int(delay_ms)))

    def _finish_pending_release(self):
        button = self._pending_release_button
        native_candidate = self._native_release_candidate
        clear_panel_hover = self._pending_clear_panel_hover
        self._pending_release_button = None
        self._native_release_candidate = False
        self._pending_clear_panel_hover = False

        if button is None:
            return

        if button is self._pressed_button:
            # This path is only reached when OS polling observed both an
            # outside-panel pointer and a physical left-button release.
            if not native_candidate or self._left_button_is_down():
                return
            self._pressed_button = None
            self._native_poll_timer.stop()

        self._reset_button(button)
        if clear_panel_hover:
            self._clear_panel_hover_state()
        else:
            self._clear_button_hover(button)

    def _poll_native_release_state(self):
        button = self._pressed_button
        if button is None:
            self._native_poll_timer.stop()
            return
        if not IS_WINDOWS:
            self._native_poll_timer.stop()
            return

        if self._cursor_outside_panel() and not self._left_button_is_down():
            if not self._native_release_candidate:
                # A short grace lets any already-queued Qt release event run
                # first, preserving normal QPushButton click processing.
                self._schedule_release(
                    button,
                    delay_ms=self._NATIVE_RELEASE_GRACE_MS,
                    native_candidate=True,
                    clear_panel_hover=True,
                )
        elif self._native_release_candidate and self._left_button_is_down():
            # The user resumed holding the same press; cancel the candidate.
            self._cancel_pending_release(button)

    def native_capture_lost(self):
        """Keep tracking a held press after capture loss; release only on real button-up."""
        if self._pressed_button is not None and IS_WINDOWS:
            # WM_CAPTURECHANGED does not mean the user released the physical
            # mouse button. Continue polling instead of cancelling a live click.
            self._native_poll_timer.start()
            self._poll_native_release_state()
            return

        buttons = (self._pressed_button, self._pending_release_button)
        self._pressed_button = None
        self._pending_release_button = None
        self._native_release_candidate = False
        self._pending_clear_panel_hover = False
        self._native_poll_timer.stop()
        self._release_timer.stop()
        for button in buttons:
            self._reset_button(button)

    def eventFilter(self, watched, event):
        kind = event.type()

        if (
            kind == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and any(watched is button for button in self._buttons)
        ):
            previous = self._pressed_button
            if previous is not None and previous is not watched:
                self._schedule_release(previous)
            self._pressed_button = watched
            self._cancel_pending_release(watched)
            if IS_WINDOWS:
                self._native_poll_timer.start()

        elif (
            kind == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
        ):
            pressed = self._pressed_button
            if pressed is not None:
                self._pressed_button = None
                self._native_poll_timer.stop()
                if watched is pressed:
                    # Normal path: QPushButton receives and completes its own
                    # release. Never clear down-state before clicked() runs.
                    self._cancel_pending_release(pressed)
                    if self._cursor_outside_panel():
                        # Qt may route the release to the pressed widget while
                        # omitting Leave. Restore all four visual hover states
                        # after QPushButton has finished processing the click.
                        self._schedule_release(
                            pressed, clear_panel_hover=True
                        )
                    elif self._cursor_outside_button(pressed):
                        self._schedule_release(pressed)
                else:
                    # Release reached another widget inside this application.
                    self._schedule_release(
                        pressed,
                        clear_panel_hover=self._cursor_outside_panel(),
                    )

        elif kind == QEvent.Type.UngrabMouse:
            if watched is self._pressed_button and IS_WINDOWS:
                # The grab can be lost while the physical left button is still
                # held. Keep ownership until MouseButtonRelease or OS polling
                # confirms an actual release outside the panel.
                self._native_poll_timer.start()

        elif kind in self._WINDOW_LOSS_EVENTS:
            pressed = self._pressed_button
            if pressed is not None and (
                kind == QEvent.Type.ApplicationDeactivate
                or watched is pressed.window()
            ):
                if IS_WINDOWS:
                    # Do not infer button-up from focus loss. The cursor and
                    # physical button state are checked independently.
                    self._native_poll_timer.start()
                else:
                    self._pressed_button = None
                    self._native_poll_timer.stop()
                    self._schedule_release(pressed)

        elif kind in (QEvent.Type.Hide, QEvent.Type.EnabledChange):
            if watched is self._pressed_button:
                self._pressed_button = None
                self._native_poll_timer.stop()

        return super().eventFilter(watched, event)


class TopNotificationButton(_ReleaseSafeButton):
    """Notification control which can surrender its count caption at narrow widths."""

    _FULL_WIDTH = 46
    _COMPACT_SIZE = 34
    _HEIGHT = 34

    def __init__(self, parent=None):
        super().__init__(parent)
        self._compact = False
        self._count_text = "0"
        self.setFixedSize(self._FULL_WIDTH, self._HEIGHT)

    def setCount(self, count) -> None:
        self._count_text = str(count)
        self.setText("" if self._compact else self._count_text)

    def fullWidthHint(self) -> int:
        return self._FULL_WIDTH

    def setCompact(self, compact: bool) -> None:
        compact = bool(compact)
        if compact == self._compact:
            return
        self._compact = compact
        size = self._COMPACT_SIZE if compact else self._FULL_WIDTH
        self.setFixedSize(size, self._HEIGHT)
        self.setText("" if compact else self._count_text)
        self.updateGeometry()
        self.update()


class TopMenuBar(QWidget):
    """Keep the navigation and right-hand island responsive during live resizing."""

    _NORMAL_GAP = 3
    _HYSTERESIS = 18
    _FULL_MARGINS = (8, 5, 8, 5)
    _CORNER_SPACING = 7

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("topMenuBar")
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(10, 5, 10, 5)
        self._row.setSpacing(8)

        self.navigation = QWidget(self)
        self.navigation.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.navigation_layout = QHBoxLayout(self.navigation)
        self.navigation_layout.setContentsMargins(0, 0, 0, 0)
        self.navigation_layout.setSpacing(self._NORMAL_GAP)
        self.navigation_layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._row.addWidget(self.navigation, 1)

        self._corner = None
        self._exit_button = None
        self._status_button = None
        self._notification_button = None
        self._compact_stage = 0
        self._syncing_layout = False
        self._layout_update_pending = False
        self._live_resize_active = False
        self._responsive_resize_timer = QTimer(self)
        self._responsive_resize_timer.setSingleShot(True)
        self._responsive_resize_timer.setInterval(180)
        self._responsive_resize_timer.timeout.connect(
            self._run_scheduled_layout_update
        )

    def set_corner(
        self,
        corner,
        *,
        exit_button=None,
        status_button=None,
        notification_button=None,
    ):
        self._corner = corner
        self._exit_button = exit_button
        self._status_button = status_button
        self._notification_button = notification_button

        layout = corner.layout()
        if layout is not None:
            layout.setContentsMargins(*self._FULL_MARGINS)
            layout.setSpacing(self._CORNER_SPACING)

        corner.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._row.addWidget(
            corner,
            0,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        self._schedule_responsive_layout()

    def _navigation_widgets(self):
        for index in range(self.navigation_layout.count()):
            widget = self.navigation_layout.itemAt(index).widget()
            if widget is not None:
                yield widget

    def _navigation_content_width(self):
        return sum(
            max(
                widget.sizeHint().width(),
                widget.minimumSizeHint().width(),
                widget.minimumWidth(),
            )
            for widget in self._navigation_widgets()
        )

    def _navigation_gap_count(self):
        return max(0, sum(1 for _ in self._navigation_widgets()) - 1)

    def _corner_width(self, stage):
        corner = self._corner
        if corner is None or corner.layout() is None:
            return 0

        left, _, right, _ = self._FULL_MARGINS
        widths = []
        for index in range(corner.layout().count()):
            widget = corner.layout().itemAt(index).widget()
            if widget is None:
                continue
            if widget is self._status_button:
                width = 34 if stage >= 1 else widget.fullWidthHint()
            elif widget is self._exit_button:
                width = 34 if stage >= 2 else widget.fullWidthHint()
            elif widget is self._notification_button:
                width = 34 if stage >= 3 else widget.fullWidthHint()
            else:
                width = max(
                    widget.sizeHint().width(),
                    widget.minimumSizeHint().width(),
                    widget.minimumWidth(),
                )
            widths.append(width)

        return (
            left + right + sum(widths)
            + self._CORNER_SPACING * max(0, len(widths) - 1)
        )

    def _required_content_width(self, stage):
        return (
            self._navigation_content_width()
            + self._NORMAL_GAP * self._navigation_gap_count()
            + self._row.spacing()
            + self._corner_width(stage)
        )

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        if self._corner is not None:
            margins = self._row.contentsMargins()
            compact_required = (
                margins.left()
                + margins.right()
                + self._required_content_width(3)
            )
            hint.setWidth(compact_required)
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._live_resize_active:
            self._apply_responsive_layout()
        else:
            self._responsive_resize_timer.start()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
            QEvent.Type.LanguageChange,
        ):
            self._schedule_responsive_layout()

    def _schedule_responsive_layout(self):
        if self._corner is None:
            return
        self._layout_update_pending = True
        if not self._live_resize_active:
            self._responsive_resize_timer.start(0)

    def _run_scheduled_layout_update(self):
        if self._live_resize_active:
            self._layout_update_pending = True
            return
        self._layout_update_pending = False
        self._apply_responsive_layout()

    def set_live_resize_active(self, active: bool) -> None:
        """Keep the right-hand island adaptive for the entire native resize loop."""
        active = bool(active)
        if active == self._live_resize_active:
            return
        self._live_resize_active = active
        if active:
            self._responsive_resize_timer.stop()
            self._layout_update_pending = True
            self._apply_responsive_layout()
            return
        if self._corner is not None:
            self._layout_update_pending = True
            self._responsive_resize_timer.start(0)

    def _set_compact_stage(self, stage):
        stage = max(0, min(3, int(stage)))
        if stage == self._compact_stage:
            return

        self._compact_stage = stage
        corner = self._corner
        if corner is None:
            return

        layout = corner.layout()
        corner.setUpdatesEnabled(False)
        if layout is not None:
            layout.setEnabled(False)
        try:
            if self._status_button is not None:
                self._status_button.setCompact(stage >= 1)
            if self._exit_button is not None:
                self._exit_button.setCompact(stage >= 2)
            if self._notification_button is not None:
                self._notification_button.setCompact(stage >= 3)
        finally:
            if layout is not None:
                layout.setEnabled(True)
            corner.setUpdatesEnabled(True)

        corner.updateGeometry()
        if layout is not None:
            layout.invalidate()
            layout.activate()
        self._row.invalidate()
        self._row.activate()
        corner.update()

    def _apply_responsive_layout(self):
        if self._corner is None or self._syncing_layout:
            return

        self._syncing_layout = True
        try:
            margins = self._row.contentsMargins()
            available = max(
                0, self.width() - margins.left() - margins.right()
            )
            full_required = self._required_content_width(0)
            status_compact_required = self._required_content_width(1)
            exit_compact_required = self._required_content_width(2)
            notification_compact_required = self._required_content_width(3)
            stage = self._compact_stage

            # 0 = full captions, 1 = compact status, 2 = compact status + Exit,
            # 3 = compact status + Exit + notification count.
            for _ in range(5):
                if stage == 0 and available < full_required:
                    stage = 1
                    continue
                if stage == 1:
                    if available < status_compact_required:
                        stage = 2
                        continue
                    if available >= full_required + self._HYSTERESIS:
                        stage = 0
                        continue
                if stage == 2:
                    if available < exit_compact_required:
                        stage = 3
                        continue
                    if available >= status_compact_required + self._HYSTERESIS:
                        stage = 1
                        continue
                if stage == 3 and available >= notification_compact_required + self._HYSTERESIS:
                    stage = 2
                    continue
                break

            self._set_compact_stage(stage)
        finally:
            self._syncing_layout = False

    def refresh_responsive_layout(self):
        """Refresh translated intrinsic sizes outside the interactive resize loop."""
        if self._status_button is not None:
            self._status_button.refresh_full_width()
        if self._exit_button is not None:
            self._exit_button.refresh_full_width()
        self._schedule_responsive_layout()


class TopStatusButton(_ReleaseSafeButton):
    """Localized Tor status chip with an animated lifecycle spinner icon."""

    _MIN_WIDTH = 32
    _HEIGHT = 28
    _ICON_SIZE = 12
    _ICON_GAP = 6
    _INSET = 7  # Horizontal padding plus border in the shell stylesheet.
    _TEXT_ROOM = 22  # Extra room for Persian shaping and native style insets.
    _COMPACT_SIZE = 34
    _SPINNER_STATES = frozenset({"starting", "bootstrapping"})
    _SPINNER_INTERVAL_MS = 40
    _SPINNER_STEP_DEGREES = 18
    _SPINNER_ARC_DEGREES = 238
    CAPTIONS = {
        "initializing": "Initializing",
        "stopped": "Stopped",
        "starting": "Starting",
        "bootstrapping": "Bootstrapping",
        "ready": "Ready",
        "stopping": "Stopping",
        "failed": "Failed",
    }
    _GLYPHS = {
        "initializing": "fa6s.clock",
        "stopped": "fa6s.circle-minus",
        "starting": "fa6s.circle-notch",
        "bootstrapping": "fa6s.circle-notch",
        "ready": "fa6s.circle-check",
        "stopping": "fa6s.circle-pause",
        "failed": "fa6s.circle-xmark",
    }

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("globalState")
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._status_language = "en"
        self._status_state = str(self.property("torState") or "initializing")
        self._compact = False
        self._spinner_angle = 0
        self._spinner_timer = QTimer(self)
        self._spinner_timer.setInterval(self._SPINNER_INTERVAL_MS)
        self._spinner_timer.timeout.connect(self._advance_spinner)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(self.fullWidthHint(), self._HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Tor connection status")

    def set_status_language(self, language):
        if language != self._status_language:
            self._status_language = language
            self.refresh_full_width()

    def set_status_state(self, state_key: str) -> None:
        """Switch between the normal state glyph and the lifecycle spinner."""
        state_key = str(state_key or "initializing")
        if state_key == self._status_state:
            return
        self._status_state = state_key
        self._sync_spinner_animation()
        self.update()

    def _sync_spinner_animation(self) -> None:
        should_animate = (
            self._status_state in self._SPINNER_STATES
            and self.isVisible()
            and system_animations_enabled()
        )
        if should_animate:
            if not self._spinner_timer.isActive():
                self._spinner_timer.start()
        elif self._spinner_timer.isActive():
            self._spinner_timer.stop()

    def _advance_spinner(self) -> None:
        self._spinner_angle = (
            self._spinner_angle + self._SPINNER_STEP_DEGREES
        ) % 360
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_spinner_animation()

    def hideEvent(self, event):
        self._spinner_timer.stop()
        super().hideEvent(event)

    def refresh_full_width(self):
        if not self._compact:
            self.setFixedSize(self.fullWidthHint(), self._HEIGHT)

    def setCompact(self, compact):
        compact = bool(compact)
        if compact == self._compact:
            return
        self._compact = compact
        self.setProperty("compact", compact)
        if compact:
            self.setFixedSize(self._COMPACT_SIZE, self._COMPACT_SIZE)
        else:
            self.setFixedSize(self.fullWidthHint(), self._HEIGHT)
        self.style().unpolish(self)
        self.style().polish(self)
        self.updateGeometry()
        self.update()

    def fullWidthHint(self):
        metrics = self.fontMetrics()
        longest = max(
            metrics.horizontalAdvance(translate_text(caption, self._status_language))
            for caption in self.CAPTIONS.values()
        )
        return longest + self._ICON_SIZE + self._ICON_GAP + 2 * self._INSET + self._TEXT_ROOM

    def minimumSizeHint(self):
        if self._compact:
            return QSize(self._COMPACT_SIZE, self._COMPACT_SIZE)
        return QSize(self._MIN_WIDTH, self._HEIGHT)

    def sizeHint(self):
        if self._compact:
            return QSize(self._COMPACT_SIZE, self._COMPACT_SIZE)
        return QSize(max(self._MIN_WIDTH, self.fullWidthHint()), self._HEIGHT)

    def _current_icon_size(self) -> int:
        return self._COMPACT_SIZE // 2 if self._compact else self._ICON_SIZE

    def _display_text(self, option):
        if self._compact:
            return ""
        contents = self.style().subElementRect(
            QStyle.SubElement.SE_PushButtonContents, option, self
        )
        available = contents.width() - self._ICON_SIZE - self._ICON_GAP
        if available < self.fontMetrics().horizontalAdvance("…") + 4:
            return ""
        return self.fontMetrics().elidedText(
            option.text, Qt.TextElideMode.ElideRight, available
        )

    def _make_spinner_icon(self, icon_size: int, foreground: QColor) -> QIcon:
        """Render the tiny spinner into a pixmap, never into the widget backing store."""
        icon_size = max(8, int(icon_size))
        scale = max(1.0, float(self.devicePixelRatioF()))
        physical_size = max(1, int(round(icon_size * scale)))
        pixmap = QPixmap(physical_size, physical_size)
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        if not painter.isActive():
            return QIcon()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            inset = max(1.0, icon_size * 0.14)
            spinner_rect = QRectF(
                inset,
                inset,
                icon_size - inset * 2.0,
                icon_size - inset * 2.0,
            )
            track = QColor(foreground)
            track.setAlpha(max(28, min(72, foreground.alpha() // 3)))

            track_pen = QPen(track)
            track_pen.setWidthF(1.35 if icon_size <= self._ICON_SIZE else 1.7)
            track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            track_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(track_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(spinner_rect)

            arc_pen = QPen(foreground)
            arc_pen.setWidthF(1.55 if icon_size <= self._ICON_SIZE else 1.9)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            arc_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(arc_pen)
            painter.drawArc(
                spinner_rect,
                int(self._spinner_angle * 16),
                int(self._SPINNER_ARC_DEGREES * 16),
            )
        finally:
            painter.end()

        return QIcon(pixmap)

    def paintEvent(self, event):
        del event
        option = QStyleOptionButton()
        self.initStyleOption(option)
        if not self.property("keyboardFocus"):
            option.state &= ~(
                QStyle.StateFlag.State_HasFocus
                | QStyle.StateFlag.State_KeyboardFocusChange
            )
        state_key = self._status_state or self.property("torState")
        icon_size = self._current_icon_size()
        foreground = option.palette.buttonText().color()

        if state_key in self._SPINNER_STATES:
            option.icon = self._make_spinner_icon(icon_size, foreground)
        else:
            glyph = self._GLYPHS.get(state_key, self._GLYPHS["initializing"])
            option.icon = qta.icon(glyph, color=foreground)

        # Keep the actual button text in QStyleOptionButton: the style renders
        # icon and caption together, including bidi layout and text elision.
        option.iconSize = QSize(icon_size, icon_size)
        option.text = self._display_text(option)

        painter = QStylePainter(self)
        try:
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        finally:
            painter.end()




class GlassButtonSurface:
    """Shared high-quality glass capsule renderer for navigation buttons."""

    def _init_glass_surface(self):
        self._glass_normal_top = QColor(67, 78, 96, 158)
        self._glass_normal_bottom = QColor(38, 48, 63, 122)
        self._glass_hover = QColor(105, 127, 154, 87)
        self._glass_selected = QColor(124, 151, 181, 107)
        self._glass_pressed = QColor(105, 127, 154, 125)
        self._glass_border = QColor(190, 204, 222, 77)
        self._glass_accent = QColor(180, 203, 231, 220)
        # Glass buttons paint their own capsule-shaped focus state. Prevent
        # the application-wide policy from adding a second rectangular ring.
        self.setProperty("buttonOwnsFocusRing", True)
        self._keyboard_focus = False

    def setGlassPalette(
        self, normal_top, normal_bottom, hover, selected, pressed, border, accent
    ):
        self._glass_normal_top = QColor(normal_top)
        self._glass_normal_bottom = QColor(normal_bottom)
        self._glass_hover = QColor(hover)
        self._glass_selected = QColor(selected)
        self._glass_pressed = QColor(pressed)
        self._glass_border = QColor(border)
        self._glass_accent = QColor(accent)
        self.update()

    @staticmethod
    def _is_keyboard_focus_reason(reason) -> bool:
        return reason in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )

    def focusInEvent(self, event):
        self._keyboard_focus = self._is_keyboard_focus_reason(event.reason())
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        self._keyboard_focus = False
        super().focusOutEvent(event)
        self.update()

    def _paint_glass_surface(self):
        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if outer.width() <= 2 or outer.height() <= 2:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if not self.isEnabled():
            top = QColor(self._glass_normal_top)
            bottom = QColor(self._glass_normal_bottom)
            top.setAlpha(70)
            bottom.setAlpha(55)
            border = QColor(self._glass_border)
            border.setAlpha(45)
        elif self.isDown():
            top = self._glass_pressed
            bottom = self._glass_pressed
            border = self._glass_accent
        elif self.isChecked():
            top = self._glass_selected
            bottom = self._glass_selected
            border = self._glass_accent
        elif self.underMouse():
            top = self._glass_hover
            bottom = self._glass_hover
            border = self._glass_accent
        elif self._keyboard_focus:
            top = self._glass_normal_top
            bottom = self._glass_normal_bottom
            border = self._glass_accent
        else:
            top = self._glass_normal_top
            bottom = self._glass_normal_bottom
            border = self._glass_border

        # Use a filled border ring instead of QSS border + border-top. Both
        # curves and straight edges are rasterized from the same rounded path.
        outer_path = QPainterPath()
        outer_radius = outer.height() / 2.0
        outer_path.addRoundedRect(outer, outer_radius, outer_radius)
        painter.fillPath(outer_path, border)

        ring_width = 1.45 if self.isChecked() else 1.0
        inner = outer.adjusted(
            ring_width, ring_width, -ring_width, -ring_width
        )
        if inner.width() > 0 and inner.height() > 0:
            gradient = QLinearGradient(inner.topLeft(), inner.bottomLeft())
            gradient.setColorAt(0.0, top)
            gradient.setColorAt(1.0, bottom)
            inner_path = QPainterPath()
            inner_radius = inner.height() / 2.0
            inner_path.addRoundedRect(inner, inner_radius, inner_radius)
            painter.fillPath(inner_path, gradient)

        painter.end()


class GlassNavigationButton(GlassButtonSurface, QPushButton):
    """QPushButton rendered with the shared antialiased glass capsule."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._init_glass_surface()

    def _menu_indicator_path(self):
        """Return the custom chevron geometry in widget coordinates."""
        center_x = self.rect().right() - 13
        center_y = self.rect().bottom() - 8
        path = QPainterPath()
        if self._menu_indicator_open:
            path.moveTo(center_x - 3, center_y + 1)
            path.lineTo(center_x, center_y - 2)
            path.lineTo(center_x + 3, center_y + 1)
        else:
            path.moveTo(center_x - 3, center_y - 1)
            path.lineTo(center_x, center_y + 2)
            path.lineTo(center_x + 3, center_y - 1)
        return path

    def paintEvent(self, event):
        del event
        self._paint_glass_surface()
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.state &= ~(
            QStyle.StateFlag.State_HasFocus
            | QStyle.StateFlag.State_KeyboardFocusChange
        )
        painter = QStylePainter(self)
        try:
            painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        finally:
            painter.end()


class UpdatesMenuButton(GlassButtonSurface, QToolButton):
    """QToolButton with centered icon/text and a reserved dropdown chevron lane."""

    _LABEL_LEFT_INSET = 16
    _LABEL_RIGHT_INSET = 30
    _ICON_TEXT_SPACING = 7

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_glass_surface()
        self._menu_indicator_color = QColor("#202832")
        self._label_color = QColor("#202832")
        self._menu_indicator_open = False

    def setMenuIndicatorOpen(self, opened):
        """Point the chevron upward only while its popup is open."""
        opened = bool(opened)
        if opened != self._menu_indicator_open:
            self._menu_indicator_open = opened
            self.update()

    def setMenuIndicatorColor(self, color):
        """Set the dropdown chevron to the exact foreground used by the label."""
        resolved = QColor(color)
        if not resolved.isValid():
            return
        if resolved != self._menu_indicator_color:
            self._menu_indicator_color = resolved
            self.update()

    def setLabelColor(self, color):
        """Set the manually painted label to the active theme foreground."""
        resolved = QColor(color)
        if not resolved.isValid():
            return
        if resolved != self._label_color:
            self._label_color = resolved
            self.update()

    def _label_geometry(self):
        """Center the icon/text pair in the area left of the chevron lane."""
        label_area = self.rect().adjusted(
            self._LABEL_LEFT_INSET,
            0,
            -self._LABEL_RIGHT_INSET,
            0,
        )
        icon = self.icon()
        has_icon = not icon.isNull()
        has_text = bool(self.text())
        icon_size = self.iconSize() if has_icon else QSize(0, 0)
        spacing = (
            self._ICON_TEXT_SPACING
            if has_icon and has_text
            else 0
        )
        max_text_width = max(
            0,
            label_area.width() - icon_size.width() - spacing,
        )
        shown_text = (
            self.fontMetrics().elidedText(
                self.text(),
                Qt.TextElideMode.ElideRight,
                max_text_width,
            )
            if has_text
            else ""
        )
        text_width = (
            self.fontMetrics().horizontalAdvance(shown_text)
            if shown_text
            else 0
        )
        group_width = icon_size.width() + spacing + text_width
        start_x = label_area.left() + max(
            0,
            (label_area.width() - group_width) // 2,
        )
        icon_rect = QRect(
            start_x,
            (self.height() - icon_size.height()) // 2,
            icon_size.width(),
            icon_size.height(),
        )
        text_rect = QRect(
            start_x + icon_size.width() + spacing,
            0,
            text_width,
            self.height(),
        )
        return label_area, icon_rect, text_rect, shown_text

    def _menu_indicator_path(self):
        """Return the custom chevron geometry in widget coordinates."""
        center_x = self.rect().right() - 13
        center_y = self.rect().bottom() - 8
        path = QPainterPath()
        if self._menu_indicator_open:
            path.moveTo(center_x - 3, center_y + 1)
            path.lineTo(center_x, center_y - 2)
            path.lineTo(center_x + 3, center_y + 1)
        else:
            path.moveTo(center_x - 3, center_y - 1)
            path.lineTo(center_x, center_y + 2)
            path.lineTo(center_x + 3, center_y - 1)
        return path

    def paintEvent(self, event):
        del event
        self._paint_glass_surface()
        _label_area, icon_rect, text_rect, shown_text = self._label_geometry()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setFont(self.font())

        text_color = (
            self.palette().color(
                QPalette.ColorGroup.Disabled,
                QPalette.ColorRole.ButtonText,
            )
            if not self.isEnabled()
            else self._label_color
        )
        painter.setPen(text_color)

        icon = self.icon()
        if not icon.isNull() and not icon_rect.isEmpty():
            icon_mode = (
                QIcon.Mode.Disabled
                if not self.isEnabled()
                else QIcon.Mode.Active
                if self.underMouse()
                else QIcon.Mode.Normal
            )
            icon_state = (
                QIcon.State.On
                if self.isChecked()
                else QIcon.State.Off
            )
            icon.paint(
                painter,
                icon_rect,
                Qt.AlignmentFlag.AlignCenter,
                icon_mode,
                icon_state,
            )

        if shown_text and not text_rect.isEmpty():
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                shown_text,
            )

        if self.menu() is not None:
            pen = QPen(self._menu_indicator_color)
            pen.setWidthF(1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(self._menu_indicator_path())

        painter.end()


class HoverIconButton(_ReleaseSafeButton):
    """Push button whose icon follows its normal and hover foreground colors."""

    def __init__(self, text, icon_name, icon_color, parent=None):
        super().__init__(text, parent)
        self._full_text = str(text)
        self._compact = False
        self._icon_name = icon_name
        self._normal_icon_color = str(icon_color)
        self._hover_icon_color = "#ffffff"
        self._hovered = False
        self._sync_icon()
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(self.fullWidthHint(), 32)

    def _sync_icon(self):
        color = self._hover_icon_color if self._hovered else self._normal_icon_color
        self.setIcon(qta.icon(self._icon_name, color=color))

    def setNormalIconColor(self, color):
        self._normal_icon_color = str(color)
        self._sync_icon()

    def setHoverIconColor(self, color):
        self._hover_icon_color = str(color)
        self._sync_icon()

    def setThemeColors(
        self,
        *,
        normal_foreground: str,
        normal_background: str,
        danger_color: str,
        focus_background: str,
    ) -> None:
        """Apply a borderless Exit capsule with an unmistakably red hover state."""
        self._normal_icon_color = str(normal_foreground)
        self._hover_icon_color = "#ffffff"
        self._sync_icon()
        self.setStyleSheet(f"""
            QPushButton#topNavExitButton {{
                color: {normal_foreground};
                background: {normal_background};
                border: none;
                border-radius: 16px;
                padding: 0 11px;
                min-height: 32px;
                max-height: 32px;
                font-size: 9pt;
                font-weight: 700;
            }}
            QPushButton#topNavExitButton[compact="true"] {{
                min-width: 34px;
                max-width: 34px;
                min-height: 34px;
                max-height: 34px;
                border-radius: 17px;
                padding: 0;
            }}
            QPushButton#topNavExitButton[keyboardFocus="true"] {{
                background: {focus_background};
                border: none;
            }}
            QPushButton#topNavExitButton:hover,
            QPushButton#topNavExitButton:pressed {{
                color: #ffffff;
                background: {danger_color};
                border: none;
            }}
        """)

    def setCompact(self, compact):
        compact = bool(compact)
        if compact == self._compact:
            return

        self._compact = compact
        self.setProperty("compact", compact)
        set_localized_text(self, "" if compact else self._full_text)
        self.setAccessibleName("Exit TorProxy")

        if compact:
            self.setFixedSize(34, 34)
            self.setIconSize(QSize(16, 16))
        else:
            self.setIconSize(QSize(17, 17))
            self.setFixedSize(self.fullWidthHint(), 32)

        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def refresh_full_width(self):
        if not self._compact:
            self.setFixedSize(self.fullWidthHint(), 32)

    def sizeHint(self):
        if self._compact:
            return QSize(34, 34)
        return QSize(self.fullWidthHint(), 32)

    def minimumSizeHint(self):
        return self.sizeHint()

    def fullWidthHint(self):
        """Return the translated caption width plus the icon and capsule padding."""
        caption = translate_text(
            self._full_text, str(CONFIG.get("language", "en"))
        )
        return self.fontMetrics().horizontalAdvance(caption) + 17 + 28

    def _set_hovered(self, hovered):
        hovered = bool(hovered)
        if hovered != self._hovered:
            self._hovered = hovered
            self._sync_icon()

    def enterEvent(self, event):
        self._set_hovered(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._set_hovered(False)
        super().leaveEvent(event)


class PageSpinner(QWidget):
    """Small, theme-aware circular activity indicator for deferred page loading."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._phase = 0
        self._accent = QColor("#47a3f2")
        self.setFixedSize(38, 38)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self._timer = QTimer(self)
        self._timer.setInterval(85)
        self._timer.timeout.connect(self._advance)
        self.hide()

    def set_accent(self, color: str) -> None:
        selected = QColor(str(color))
        if selected.isValid() and selected != self._accent:
            self._accent = selected
            self.update()

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()
        self.show()

    def stop(self) -> None:
        self._timer.stop()

    def _advance(self) -> None:
        self._phase = (self._phase + 1) % 12
        self.update()

    def paintEvent(self, event) -> None:
        if not self.isVisible():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        center_x = self.width() / 2.0
        center_y = self.height() / 2.0
        inner_radius = 7.0
        outer_radius = 14.0
        for index in range(12):
            distance = (self._phase - index) % 12
            alpha = max(28, int(255 * (1.0 - distance / 12.0) ** 1.7))
            color = QColor(self._accent)
            color.setAlpha(alpha)
            angle = (index * math.tau / 12.0) - math.pi / 2.0
            start = QPointF(
                center_x + math.cos(angle) * inner_radius,
                center_y + math.sin(angle) * inner_radius,
            )
            finish = QPointF(
                center_x + math.cos(angle) * outer_radius,
                center_y + math.sin(angle) * outer_radius,
            )
            painter.setPen(
                QPen(
                    color,
                    2.2,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                )
            )
            painter.drawLine(start, finish)
        painter.end()


class DeferredPagePlaceholder(QWidget):
    """Visible, retryable loading surface for a page that is not ready yet."""

    retry_requested = Signal()

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self._page_title = str(title)
        self.setObjectName("deferredPagePlaceholder")
        self.setMinimumSize(0, 0)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addStretch(1)

        self.content = QWidget(self)
        self.content.setObjectName("deferredPageLoadingContent")
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.title_label = QLabel(self.content)
        self.title_label.setObjectName("deferredPageLoadingTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.detail_label = QLabel(self.content)
        self.detail_label.setObjectName("deferredPageLoadingDetail")
        self.detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_label.setWordWrap(True)
        self.detail_label.setMaximumWidth(440)

        self.spinner = PageSpinner(self.content)

        self.retry_button = QPushButton("Try again", self.content)
        self.retry_button.setObjectName("deferredPageRetry")
        self.retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.retry_button.setFixedHeight(36)
        self.retry_button.clicked.connect(self.retry_requested.emit)

        content_layout.addWidget(self.title_label)
        content_layout.addWidget(self.detail_label)
        content_layout.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        content_layout.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(self.content, 0, Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)

        self.apply_theme(CONFIG.get("mode", "dark"))
        self.set_queued()

    def apply_theme(self, mode: str) -> None:
        p = desktop_palette(mode)
        title, detail, track, accent = p.text, p.muted, p.surface, p.accent
        self.content.setStyleSheet("background: transparent;")
        self.title_label.setStyleSheet(
            f"background: transparent; color: {title}; font-size: 16px; font-weight: 700;"
        )
        self.detail_label.setStyleSheet(
            f"background: transparent; color: {detail}; font-size: 12px;"
        )
        self.spinner.set_accent(accent)
        self.retry_button.setStyleSheet(
            f"QPushButton#deferredPageRetry {{ color: {title}; background: {track}; "
            f"border: 1px solid {accent}; border-radius: 8px; padding: 0 16px; }}"
            f"QPushButton#deferredPageRetry:hover {{ background: {p.hover}; }}"
        )
        self._torproxy_theme_signature = (mode, visual_theme_key())

    def set_queued(self) -> None:
        self.title_label.hide()
        self.detail_label.hide()
        self.spinner.stop()
        self.spinner.hide()
        self.retry_button.hide()

    def set_loading(self) -> None:
        # Keep the transient loading surface intentionally silent: the spinner
        # is the only visible element while a deferred page is being created.
        self.title_label.hide()
        self.detail_label.hide()
        self.retry_button.hide()
        self.spinner.start()

    def set_error(self, error: Exception | str) -> None:
        detail = " ".join(str(error or "Unknown error").split())
        if len(detail) > 260:
            detail = detail[:257] + "..."
        set_localized_text(self.title_label, f"{self._page_title} could not be loaded")
        set_localized_text(self.detail_label, f"{detail}\nYou can retry without restarting TorProxy.")
        self.title_label.show()
        self.detail_label.show()
        self.spinner.stop()
        self.spinner.hide()
        self.retry_button.show()


class TrayPopupFrame(QFrame):
    """Opaque rounded tray surface with only its outside corners transparent."""

    def __init__(self, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self._surface_color = QColor("#171e29")
        self._border_color = QColor("#303b4c")
        self.setObjectName("trayContextMenu")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWidth(0)

    def set_surface_colors(self, surface: str, border: str) -> None:
        self._surface_color = QColor(surface)
        self._border_color = QColor(border)
        self.update()

    def paintEvent(self, event):
        """Paint the solid menu surface explicitly instead of relying on QSS."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(self._border_color, 1.0))
        painter.setBrush(self._surface_color)
        rounded_rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rounded_rect, 14.0, 14.0)
        painter.drawPath(path)
        painter.end()


class WindowFrameOverlay(QWidget):
    """Transparent, non-interactive surface that paints one continuous window outline."""

    def __init__(self, parent):
        super().__init__(parent)
        self._border_width = 0
        self._border_color = QColor("#66768b")
        self._corner_radius = 8.0
        self._square_edges = frozenset()
        self._last_frame_style = None
        self.setObjectName("windowFrameOverlay")
        self.setStyleSheet("background: transparent; border: none;")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)
        self.hide()

    @staticmethod
    def _normalize_square_edges(square_edges):
        """Preserve the exact monitor edges; do not turn one hard edge into four."""
        valid_edges = {"left", "right", "top", "bottom"}
        return frozenset(edge for edge in (square_edges or ()) if edge in valid_edges)

    @staticmethod
    def _corner_radii_for_edges(square_edges, radius):
        """Only square the two corners that actually touch a hard monitor edge."""
        edges = WindowFrameOverlay._normalize_square_edges(square_edges)
        radius = max(0.0, float(radius))
        corner_radius = 0.0 if edges else radius
        return {
            "top_left": corner_radius,
            "top_right": corner_radius,
            "bottom_right": corner_radius,
            "bottom_left": corner_radius,
        }

    @staticmethod
    def _rounded_rectangle_path(rect: QRectF, radii: dict[str, float]) -> QPainterPath:
        """Create a closed path with an independently controlled radius at each corner."""
        left, top = rect.left(), rect.top()
        right, bottom = rect.right(), rect.bottom()
        half_limit = min(rect.width(), rect.height()) / 2.0
        tl = max(0.0, min(float(radii.get("top_left", 0.0)), half_limit))
        tr = max(0.0, min(float(radii.get("top_right", 0.0)), half_limit))
        br = max(0.0, min(float(radii.get("bottom_right", 0.0)), half_limit))
        bl = max(0.0, min(float(radii.get("bottom_left", 0.0)), half_limit))
        kappa = 0.5522847498307936
        path = QPainterPath()

        path.moveTo(left + tl, top)
        path.lineTo(right - tr, top)
        if tr:
            path.cubicTo(right - tr + tr * kappa, top,
                         right, top + tr - tr * kappa,
                         right, top + tr)
        path.lineTo(right, bottom - br)
        if br:
            path.cubicTo(right, bottom - br + br * kappa,
                         right - br + br * kappa, bottom,
                         right - br, bottom)
        path.lineTo(left + bl, bottom)
        if bl:
            path.cubicTo(left + bl - bl * kappa, bottom,
                         left, bottom - bl + bl * kappa,
                         left, bottom - bl)
        path.lineTo(left, top + tl)
        if tl:
            path.cubicTo(left, top + tl - tl * kappa,
                         left + tl - tl * kappa, top,
                         left + tl, top)
        path.closeSubpath()
        return path

    def _sync_parent_geometry(self):
        parent = self.parentWidget()
        if parent is None:
            return
        target = parent.rect()
        if self.geometry() != target:
            self.setGeometry(target)
        self.update()

    def set_border(self, width: int, mode: str, *, square_edges=()) -> bool:
        """Update frame appearance without masking or covering the page surface."""
        width = max(0, min(8, int(width)))
        dark = str(mode).strip().lower() == "dark"
        color = QColor("#66768b" if dark else "#78869a")
        edges = self._normalize_square_edges(square_edges)
        style = (width, color.rgba(), edges, self._corner_radius)
        changed = style != self._last_frame_style
        self._border_width = width
        self._border_color = color
        self._square_edges = edges
        self._last_frame_style = style
        self._sync_parent_geometry()

        if width > 0:
            if self.isHidden():
                self.show()
                self.raise_()
        elif not self.isHidden():
            self.hide()
        if changed:
            self.update()
        return changed

    def paintEvent(self, event):
        del event
        width = float(self._border_width)
        if width <= 0.0 or self.width() <= 0 or self.height() <= 0:
            return

        outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        inner = outer.adjusted(width, width, -width, -width)
        if outer.width() <= 0.0 or outer.height() <= 0.0:
            return

        radius = min(
            self._corner_radius,
            outer.width() / 2.0,
            outer.height() / 2.0,
        )
        outer_radii = self._corner_radii_for_edges(self._square_edges, radius)
        inner_radii = {
            corner: max(0.0, corner_radius - width)
            for corner, corner_radius in outer_radii.items()
        }

        ring = self._rounded_rectangle_path(outer, outer_radii)
        if inner.width() > 0.0 and inner.height() > 0.0:
            ring.setFillRule(Qt.FillRule.OddEvenFill)
            ring.addPath(self._rounded_rectangle_path(inner, inner_radii))

        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.fillPath(ring, self._border_color)
        painter.end()

    def eventFilter(self, watched, event):
        if watched is self.parentWidget() and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
        ):
            self._sync_parent_geometry()
        return super().eventFilter(watched, event)


class _DeferredPageActivityFilter(QObject):
    """Record real user input so optional page warm-up runs only while idle."""

    _USER_ACTIVITY_EVENTS = frozenset({
        QEvent.Type.MouseButtonPress,
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.MouseButtonRelease,
        QEvent.Type.MouseMove,
        QEvent.Type.Wheel,
        QEvent.Type.KeyPress,
        QEvent.Type.KeyRelease,
        QEvent.Type.InputMethod,
        QEvent.Type.TouchBegin,
        QEvent.Type.TouchUpdate,
        QEvent.Type.TouchEnd,
        QEvent.Type.TabletPress,
        QEvent.Type.TabletMove,
        QEvent.Type.TabletRelease,
    })

    def eventFilter(self, watched, event):
        del watched
        if event.type() in self._USER_ACTIVITY_EVENTS:
            window = self.parent()
            if window is not None:
                window._last_user_activity_at = time.monotonic()
        return False


class Window(QMainWindow):
    PAGE_HOME = 0
    PAGE_SETTINGS = 1
    PAGE_BUNDLES = 2
    PAGE_SYSTEM_TUNNEL = 3
    PAGE_HELP = 4
    PAGE_STATISTICS = 5
    PAGE_CUSTOM_TOR = 6
    PAGE_DEVELOPER_TOR = 7

    _PAGE_PRELOAD_START_DELAY_MS = 5000
    _PAGE_PRELOAD_IDLE_GRACE_SECONDS = 3.5
    _PAGE_PRELOAD_RETRY_MS = 850
    _PAGE_PRELOAD_GAP_MS = 1800

    toggle_visibility_signal = Signal()
    hotkey_error_signal = Signal(str)
    def __init__(self):
        super().__init__()
        # Read Reduce Motion outside the GUI thread before the first theme change.
        prefetch_system_animations_enabled()
        if IS_WINDOWS:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.main_widget = QWidget(self)
        self.setCentralWidget(self.main_widget)
        self.main_layout = QVBoxLayout(self.main_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        self.setWindowTitle("TorProxy")
        self._activity_statuses = {}
        self._activity_status_sequence = 0
        self.resize(1080, 720)
        self.setMinimumSize(780, 560)

        self._window_frame_refresh_timer = QTimer(self)
        self._window_frame_refresh_timer.setSingleShot(True)
        self._window_frame_refresh_timer.setInterval(90)
        self._window_frame_refresh_timer.timeout.connect(
            self._apply_window_frame_border
        )

        # Home is the only feature page required for the first frame. Lightweight
        # placeholders reserve stable indices while page imports and heavyweight
        # widget/service work are deferred until the user first opens each page.
        self.stack = QStackedWidget()
        self.stack.setObjectName("pageStack")
        self.stack.setFrameShape(QFrame.Shape.NoFrame)
        self.stack.setLineWidth(0)
        self._constraining_move = False
        self._native_snap_hwnd = 0
        self._native_user32 = None
        self._native_dwmapi = None
        self._native_dwm_get_window_attribute = None
        self._native_map_window_points = None
        self._native_get_window_rect = None
        self._native_dpi_scale = 1.0
        self._native_move_loop_active = False
        self._native_max_button_pressed = False
        self._native_max_button_hovered = False
        self._native_window_corner_mode = None
        self.proxyWidget = ProxyWindow(self)
        self.stack.addWidget(self.proxyWidget)
        self._page_titles = {
            self.PAGE_SETTINGS: "Settings",
            self.PAGE_BUNDLES: "Updates",
            self.PAGE_SYSTEM_TUNNEL: "System Tunnel",
            self.PAGE_HELP: "Keyboard Shortcuts",
            self.PAGE_STATISTICS: "Statistics",
            self.PAGE_CUSTOM_TOR: "Custom Tor",
            self.PAGE_DEVELOPER_TOR: "Developer Tor",
        }
        self._page_placeholders = {}
        self._page_states = {}
        # Keep user-requested loads and quiet page warm-up in separate queues.
        # Demand always wins; automatic warm-up is paced and allowed only after
        # a sustained idle interval. Module imports use a separate low-priority worker.
        self._page_load_queue = deque()
        self._page_preload_queue = deque()
        self._page_loading_index = None
        self._page_loading_is_preload = False
        self._page_preload_next_allowed_at = 0.0
        self._deferred_page_preloading_started = False
        self._page_preloading_paused = False
        self._last_user_activity_at = time.monotonic()
        self._page_activity_filter = _DeferredPageActivityFilter(self)
        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self._page_activity_filter)
        self._pending_settings_navigation = None
        self._page_load_timer = QTimer(self)
        self._page_load_timer.setSingleShot(True)
        self._page_load_timer.timeout.connect(self._load_next_deferred_page)
        self._page_build_timer = QTimer(self)
        self._page_build_timer.setSingleShot(True)
        self._page_build_timer.timeout.connect(self._prepare_active_deferred_page_module)
        self._page_construct_timer = QTimer(self)
        self._page_construct_timer.setSingleShot(True)
        self._page_construct_timer.timeout.connect(self._construct_active_deferred_page)
        self._page_preload_start_timer = QTimer(self)
        self._page_preload_start_timer.setSingleShot(True)
        self._page_preload_start_timer.timeout.connect(
            self._start_deferred_page_preloading
        )
        self._page_import_pool = QThreadPool(self)
        self._page_import_pool.setMaxThreadCount(1)
        self._page_import_pool.setExpiryTimeout(10000)
        # Import page modules on a dedicated low-priority worker. It does not
        # borrow capacity from Tor/network workers or occupy the Qt GUI thread.
        try:
            self._page_import_pool.setThreadPriority(QThread.Priority.LowPriority)
        except (AttributeError, RuntimeError, TypeError):
            logger.debug(
                "Could not lower deferred page import thread priority.",
                exc_info=True,
            )
        self._page_import_worker = None
        self._page_importing_index = None
        self._page_imported_indices = set()
        self._page_import_errors = {}
        for page_index in range(self.PAGE_SETTINGS, self.PAGE_DEVELOPER_TOR + 1):
            placeholder = DeferredPagePlaceholder(
                self._page_titles[page_index], self.stack
            )
            placeholder.retry_requested.connect(
                lambda selected=page_index: self._retry_deferred_page(selected)
            )
            self.stack.addWidget(placeholder)
            self._page_placeholders[page_index] = placeholder
            self._page_states[page_index] = "unloaded"

        self.settingWidget = None
        self.block_host_window = None
        self.exclude_host_window = None
        self.updater_window = None
        self.tunnel_window = None
        self.shortcutsWidget = None
        self.statisticsWidget = None
        self.customTorWidget = None
        self.developerTorWidget = None
        self._traffic_session_state = self._create_traffic_session_state()

        if IS_WINDOWS:
            self.title_bar = CustomTitleBar(self)
            self.main_layout.addWidget(self.title_bar)
        self.set_activity_status("startup", "Preparing TorProxy…", priority=5)
        self._createMenuBar()
        self._create_window_system_menu()

        # Pages fill the central surface directly; no extra card/frame around Home,
        # Settings, or the other stacked pages.
        self.main_layout.addWidget(self.stack, 1)
        # The overlay sits above the title bar and every stacked page without
        # consuming layout space or intercepting mouse/resize input.
        self.window_frame_overlay = WindowFrameOverlay(self.main_widget)
        self._apply_window_frame_border()
        # Select the first page after the stack has real geometry in the root layout.
        self._show_page(self.PAGE_HOME)

        self._state_timer = QTimer(self)
        self._state_timer.setInterval(1000)
        self._state_timer.timeout.connect(self._update_global_state)
        self._state_timer.start()
        self._update_global_state()
        self._set_theme(CONFIG["mode"])
        # Qt 6.5+ forwards native desktop appearance changes through QStyleHints.
        # Only follow these changes while the user preference remains System.
        try:
            self._system_theme_hints = QGuiApplication.styleHints()
            self._system_theme_hints.colorSchemeChanged.connect(
                self._on_system_color_scheme_changed
            )
        except (AttributeError, RuntimeError):
            self._system_theme_hints = None
            logger.debug("Live system theme notifications are unavailable.", exc_info=True)
        # Cache stylesheet strings only. Reapplying alternate QSS to the hidden
        # widget tree would repolish every descendant before the first frame.

        self._exit_authorized = False
        self._exit_request_pending = False
        self._exit_request_in_progress = False
        self._shutdown_in_progress = False
        self._shutdown_complete = False
        self._deferred_startup_started = False
        self._hotkey_start_worker = None
        self.tray_icon = QSystemTrayIcon(self)
        self.tray_icon.setIcon(QIcon(resource_path("assets/icon.png")))
        self.tray_icon.setToolTip("TorProxy")
        # The tray UI is a single frameless popup surface, not a native QMenu.
        # This avoids combining the platform's rounded menu frame with our own
        # stylesheet border, which produced two mismatched outlines.
        self.tray_menu = TrayPopupFrame(self)
        self.tray_menu.setMinimumWidth(286)

        self.tray_menu_layout = QVBoxLayout(self.tray_menu)
        self.tray_menu_layout.setContentsMargins(8, 8, 8, 8)
        self.tray_menu_layout.setSpacing(2)

        def add_tray_separator():
            separator = QFrame(self.tray_menu)
            separator.setObjectName("trayMenuSeparator")
            separator.setFrameShape(QFrame.Shape.HLine)
            separator.setFixedHeight(1)
            self.tray_menu_layout.addWidget(separator)

        self.tray_toggle_action = QAction("Hide window", self)
        self.tray_toggle_action.triggered.connect(self._toggle_visibility)
        self.tray_toggle_button = QPushButton("Hide window", self.tray_menu)
        self.tray_toggle_button.setObjectName("trayPopupAction")
        self.tray_toggle_button.setIconSize(QSize(16, 16))
        self.tray_toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tray_toggle_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tray_toggle_button.clicked.connect(self.tray_toggle_action.trigger)
        self.tray_toggle_button.clicked.connect(self.tray_menu.hide)
        self.tray_menu_layout.addWidget(self.tray_toggle_button)
        add_tray_separator()

        # Keep the three tray choices wired to the same policy combo and
        # handler used by Home; never change OS proxy settings through a second path.
        self.tray_proxy_section = QWidget(self.tray_menu)
        self.tray_proxy_section.setObjectName("trayMenuSection")
        self.tray_proxy_section.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.tray_proxy_section.setAutoFillBackground(False)
        proxy_section_layout = QHBoxLayout(self.tray_proxy_section)
        proxy_section_layout.setContentsMargins(14, 3, 12, 0)
        self.tray_proxy_section_label = QLabel("SYSTEM PROXY", self.tray_proxy_section)
        self.tray_proxy_section_label.setObjectName("trayMenuSectionLabel")
        self.tray_proxy_section_label.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, False
        )
        self.tray_proxy_section_label.setAutoFillBackground(False)
        proxy_section_layout.addWidget(self.tray_proxy_section_label)
        self.tray_menu_layout.addWidget(self.tray_proxy_section)

        self.tray_system_proxy_mode_actions = {}
        self.tray_system_proxy_mode_rows = {}
        tray_proxy_modes = (
            ("set", "Set system proxy"),
            ("unchanged", "Do not change system proxy"),
            ("clear", "Clear system proxy"),
        )
        for mode, label in tray_proxy_modes:
            action = QAction(label, self)
            action.triggered.connect(
                lambda _checked=False, selected_mode=mode:
                    self._set_tray_system_proxy_mode(selected_mode)
            )
            row = QWidget(self.tray_menu)
            row.setObjectName("trayPolicyRow")
            row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            row.setAutoFillBackground(False)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(2, 1, 2, 1)
            row_layout.setSpacing(4)

            button = QPushButton(label, row)
            button.setObjectName("trayPolicyButton")
            button.setIconSize(QSize(16, 16))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            button.setMinimumHeight(32)
            button.clicked.connect(action.trigger)
            button.clicked.connect(self.tray_menu.hide)
            row_layout.addWidget(button, 1)

            check_label = QLabel("", row)
            check_label.setObjectName("trayPolicyCheck")
            check_label.setFixedWidth(22)
            check_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            check_label.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            check_label.setAutoFillBackground(False)
            row_layout.addWidget(check_label, 0)

            self.tray_menu_layout.addWidget(row)
            self.tray_system_proxy_mode_actions[mode] = action
            self.tray_system_proxy_mode_rows[mode] = {
                "widget": row,
                "button": button,
                "check": check_label,
            }

        add_tray_separator()
        self.tray_exit_action = QAction("Exit", self)
        self.tray_exit_action.triggered.connect(self.ask_close)
        self.tray_exit_button = QPushButton("Exit", self.tray_menu)
        self.tray_exit_button.setObjectName("trayPopupAction")
        self.tray_exit_button.setIconSize(QSize(16, 16))
        self.tray_exit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tray_exit_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tray_exit_button.clicked.connect(self.tray_exit_action.trigger)
        self.tray_exit_button.clicked.connect(self.tray_menu.hide)
        self.tray_menu_layout.addWidget(self.tray_exit_button)

        proxy_mode_combo = getattr(self.proxyWidget, "system_proxy_mode", None)
        if proxy_mode_combo is not None:
            proxy_mode_combo.currentIndexChanged.connect(self._sync_tray_system_proxy_actions)
        self._sync_tray_system_proxy_actions()
        self._sync_tray_menu_theme()

        # Do not give the menu to the shell: Windows chooses its own anchor and
        # may open it downward over the tray icon. Position our menu explicitly.
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

        self.toggle_visibility_signal.connect(self._toggle_visibility)
        self.hotkey_error_signal.connect(self._on_hotkey_error)
        # The hotkey backend is imported and constructed after the first Home frame.
        self.hotkey_manager = None
        # Global hotkeys are started asynchronously after the first Home frame.
        # Create the HWND while hidden and advertise the native sizing/maximize
        # capabilities before the first frame is shown to Windows.
        self._enable_native_snap_support()

    def set_activity_status(self, key: str, message: str, *, priority: int = 0) -> None:
        """Publish one named activity without erasing other concurrent work."""
        normalized_key = str(key or "").strip()
        normalized_message = str(message or "").strip()
        if not normalized_key:
            return
        if not normalized_message:
            self.clear_activity_status(normalized_key)
            return
        self._activity_status_sequence += 1
        self._activity_statuses[normalized_key] = (
            int(priority),
            self._activity_status_sequence,
            normalized_message,
        )
        self._refresh_activity_status()

    def clear_activity_status(self, key: str) -> None:
        """Remove only the activity owned by the completing operation."""
        normalized_key = str(key or "").strip()
        if normalized_key and normalized_key in self._activity_statuses:
            self._activity_statuses.pop(normalized_key, None)
            self._refresh_activity_status()

    def _refresh_activity_status(self) -> None:
        """Render the highest-priority live task in the native/custom title bar."""
        current = max(
            self._activity_statuses.values(),
            key=lambda entry: (entry[0], entry[1]),
            default=None,
        )
        source = current[2] if current is not None else ""
        language = str(CONFIG.get("language", "en") or "en")
        rendered = translate_text(source, language) if source else ""
        if IS_WINDOWS and hasattr(self, "title_bar"):
            self.title_bar.set_activity_text(rendered)
        self.setWindowTitle(f"TorProxy — {rendered}" if rendered else "TorProxy")

    def start_deferred_startup(self) -> None:
        """Start optional desktop services after the first Home frame is painted."""
        if self._deferred_startup_started:
            return
        self._deferred_startup_started = True
        start_proxy_deferred = getattr(self.proxyWidget, "start_deferred_startup", None)
        if callable(start_proxy_deferred):
            try:
                start_proxy_deferred()
            except Exception:
                logger.exception("Could not schedule the deferred system-tunnel status check.")
        # Secondary pages are warmed only after Home core preparation and the
        # optional startup workers finish. The preload queue remains idle-aware
        # and deliberately does not publish progress into the title bar.

    def _ensure_hotkey_manager(self):
        """Import and configure the optional global-hotkey backend on demand."""
        if self.hotkey_manager is None:
            from torproxy.hotkeys import HotkeyManager

            self.hotkey_manager = HotkeyManager(on_error=self.hotkey_error_signal.emit)
            self.hotkey_manager.register(
                "window_visibility",
                str(CONFIG["global_shortcut"]),
                lambda: self.toggle_visibility_signal.emit(),
            )
        return self.hotkey_manager

    def _start_hotkey_manager_async(self) -> None:
        """Initialize the global-hotkey backend away from the GUI thread."""
        if self._hotkey_start_worker is not None or getattr(self, "_closing", False):
            return
        self.set_activity_status(
            "startup.hotkeys", "Initializing keyboard shortcuts…", priority=10
        )
        manager = self._ensure_hotkey_manager()
        worker = Worker(manager.start)
        worker.signals.finished.connect(self._on_hotkey_manager_started)
        worker.signals.error.connect(self._on_hotkey_manager_start_failed)
        self._hotkey_start_worker = worker
        QThreadPool.globalInstance().start(worker)

    def _on_hotkey_manager_started(self, _result: str) -> None:
        self._hotkey_start_worker = None
        self.clear_activity_status("startup.hotkeys")
        # A close can race with the queued startup task. Stop again after the
        # backend confirms startup so no global shortcut survives application exit.
        manager = getattr(self, "hotkey_manager", None)
        if getattr(self, "_closing", False) and self.hotkey_manager is not None:
            self.hotkey_manager.stop()

    def _on_hotkey_manager_start_failed(self, error: str) -> None:
        self._hotkey_start_worker = None
        self.clear_activity_status("startup.hotkeys")
        logger.warning("Global hotkey initialization failed: %s", error)
        if not getattr(self, "_closing", False):
            self.hotkey_error_signal.emit(str(error))

    def _create_traffic_session_state(self):
        """Capture the initial traffic-counter baseline for this application run."""
        started_at = time.monotonic()
        try:
            directions = self.proxyWidget.traffic_direction_snapshot()
        except Exception:
            directions = {"upload": 0, "download": 0}
            logger.debug("Could not read initial traffic counters.", exc_info=True)
        return {
            "started_at": started_at,
            "last_sample_at": started_at,
            "last_directions": dict(directions),
            "session_upload": 0,
            "session_download": 0,
            "current_rate": 0.0,
            "peak_rate": 0.0,
            "samples": deque([(started_at, 0, 0, 0, 0.0)], maxlen=3600),
        }

    def _sample_traffic_session(self):
        """Sample cumulative counters even while Statistics is not open."""
        state = getattr(self, "_traffic_session_state", None)
        proxy_widget = getattr(self, "proxyWidget", None)
        if state is None or proxy_widget is None:
            return
        timestamp = time.monotonic()
        elapsed = timestamp - float(state["last_sample_at"])
        if elapsed < 0.75:
            return
        try:
            directions = proxy_widget.traffic_direction_snapshot()
        except Exception:
            logger.debug("Could not sample traffic counters.", exc_info=True)
            return
        previous = state["last_directions"]
        upload_delta = max(0, int(directions.get("upload", 0)) - int(previous.get("upload", 0)))
        download_delta = max(0, int(directions.get("download", 0)) - int(previous.get("download", 0)))
        transfer_delta = upload_delta + download_delta
        rate = transfer_delta / max(0.001, elapsed)
        state["session_upload"] += upload_delta
        state["session_download"] += download_delta
        state["current_rate"] = rate
        state["peak_rate"] = max(float(state["peak_rate"]), rate)
        state["samples"].append((timestamp, transfer_delta, upload_delta, download_delta, rate))
        state["last_sample_at"] = timestamp
        state["last_directions"] = dict(directions)

    def _build_deferred_page(self, index):
        """Construct one QWidget on the GUI thread after its loading surface paints."""
        if index == self.PAGE_SETTINGS:
            from ui_.window.setting_window import SettingWindow
            page = SettingWindow(self)
            self.settingWidget = page
            self.block_host_window = page.block_hosts_page
            self.exclude_host_window = page.exclude_hosts_page
        elif index == self.PAGE_BUNDLES:
            from ui_.window.updater_window import UpdaterWindow
            page = UpdaterWindow(self)
            self.updater_window = page
        elif index == self.PAGE_SYSTEM_TUNNEL:
            from ui_.window.tunnel_window import TunnelManagerWindow
            page = TunnelManagerWindow(self)
            self.tunnel_window = page
        elif index == self.PAGE_HELP:
            from ui_.window.shortcuts_window import ShortcutsWindow
            page = ShortcutsWindow(self)
            self.shortcutsWidget = page
        elif index == self.PAGE_STATISTICS:
            from ui_.window.statistics_window import StatisticsWindow
            page = StatisticsWindow(self.proxyWidget, self)
            self.statisticsWidget = page
        elif index == self.PAGE_CUSTOM_TOR:
            from ui_.window.tor_services_page import TorServicesPage
            page = TorServicesPage(self, app_window=self, management_only=True)
            self.customTorWidget = page
        elif index == self.PAGE_DEVELOPER_TOR:
            from ui_.window.onion_hosting_page import OnionHostingPage
            page = OnionHostingPage(self.proxyWidget, self)
            self.developerTorWidget = page
        else:
            raise ValueError(f"Unsupported deferred page index: {index}")
        return page

    def _ensure_page_created(self, index):
        """Return a ready page or its loading surface and queue one safe creation."""
        if not 0 <= index < self.stack.count():
            return None
        placeholder = self._page_placeholders.get(index)
        if placeholder is None:
            return self.stack.widget(index)

        self._request_deferred_page(index, prioritize=True)
        return placeholder

    def _request_deferred_page(self, index, *, prioritize=False):
        if index not in self._page_placeholders:
            return
        state = self._page_states.get(index)
        if state == "ready" or state == "failed":
            return
        if state == "loading":
            # A user can navigate to a page while its quiet warm-up constructor
            # is waiting for its turn. Promote that exact job to a visible load.
            if index == self._page_loading_index and self._page_loading_is_preload:
                self._page_loading_is_preload = False
                placeholder = self._page_placeholders.get(index)
                if placeholder is not None:
                    placeholder.set_loading()
                self.set_activity_status(
                    "page.load",
                    f"Loading {self._page_titles.get(index, 'page')}…",
                    priority=100,
                )
            return

        placeholder = self._page_placeholders.get(index)
        if placeholder is not None:
            placeholder.set_loading()
        self._page_states[index] = "queued"
        try:
            self._page_preload_queue.remove(index)
        except ValueError:
            pass
        if prioritize:
            try:
                self._page_load_queue.remove(index)
            except ValueError:
                pass
            self._page_load_queue.appendleft(index)
            self.set_activity_status(
                "page.load",
                f"Loading {self._page_titles.get(index, 'page')}…",
                priority=100,
            )
            # A quiet preload timer must not delay an explicit navigation.
            if self._page_load_timer.isActive():
                self._page_load_timer.stop()
        elif index not in self._page_load_queue:
            self._page_load_queue.append(index)
        self._schedule_deferred_page_load(90)

    def _schedule_deferred_page_load(self, delay_ms=180):
        """Schedule demand immediately, or warm one page only during idle time."""
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_page_preloading_paused", False)
            or self._page_loading_index is not None
            or self._page_load_timer.isActive()
            or self._page_build_timer.isActive()
        ):
            return
        if self._page_load_queue:
            self._page_load_timer.start(max(0, int(delay_ms)))
        elif self._deferred_page_preloading_started and self._page_preload_queue:
            self._page_load_timer.start(max(500, int(delay_ms)))

    def _resume_deferred_page_loading(self):
        """Resume queued navigation and arm quiet warm-up after Home is ready."""
        if getattr(self, "_closing", False):
            return
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        self._schedule_deferred_page_load(0)
        self._schedule_deferred_page_preloading(
            self._PAGE_PRELOAD_START_DELAY_MS
        )

    def _schedule_deferred_page_preloading(self, delay_ms=None):
        """Arm automatic page warm-up once core startup has completed."""
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_page_preloading_paused", False)
            or self._deferred_page_preloading_started
            or self._page_preload_start_timer.isActive()
        ):
            return
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        delay = (
            self._PAGE_PRELOAD_START_DELAY_MS
            if delay_ms is None
            else max(0, int(delay_ms))
        )
        self._page_preload_start_timer.start(delay)

    def _start_deferred_page_preloading(self):
        """Queue untouched pages without changing their visible placeholder state."""
        if getattr(self, "_closing", False):
            return
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        self._deferred_page_preloading_started = True
        queued = set(self._page_preload_queue)
        demanded = set(self._page_load_queue)
        for index in range(self.PAGE_SETTINGS, self.PAGE_DEVELOPER_TOR + 1):
            if (
                index in self._page_placeholders
                and self._page_states.get(index) == "unloaded"
                and index not in queued
                and index not in demanded
            ):
                self._page_preload_queue.append(index)
        self._schedule_deferred_page_load(0)

    def _can_preload_deferred_page(self):
        """Return true only when startup is settled and the user has been idle."""
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_page_preloading_paused", False)
            or not self._deferred_page_preloading_started
            or not self.isVisible()
            or self.isMinimized()
            or time.monotonic() - self._last_user_activity_at
            < self._PAGE_PRELOAD_IDLE_GRACE_SECONDS
        ):
            return False

        application = QApplication.instance()
        if application is None:
            return False
        try:
            if application.applicationState() != Qt.ApplicationState.ApplicationActive:
                return False
            if application.activeModalWidget() is not None:
                return False
            if application.activePopupWidget() is not None:
                return False
            if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
                return False
            if (
                QApplication.keyboardModifiers()
                != Qt.KeyboardModifier.NoModifier
            ):
                return False
        except RuntimeError:
            return False

        if getattr(self, "_native_move_loop_active", False):
            return False
        menu_bar = getattr(self, "menu_bar", None)
        if getattr(menu_bar, "_live_resize_active", False):
            return False

        proxy_widget = getattr(self, "proxyWidget", None)
        if proxy_widget is None:
            return False
        if (
            not getattr(proxy_widget, "_core_preparation_complete", True)
            or getattr(proxy_widget, "_core_preparation_busy", False)
            or getattr(proxy_widget, "_runtime_import_worker", None) is not None
            or getattr(proxy_widget, "_home_info_worker", None) is not None
            or getattr(proxy_widget, "_system_tunnel_status_worker", None) is not None
            or getattr(self, "_hotkey_start_worker", None) is not None
            or getattr(proxy_widget, "_connect_operation_busy", False)
            or getattr(proxy_widget, "_stopping", False)
            or getattr(proxy_widget, "_disconnect_worker", None) is not None
            or getattr(proxy_widget, "_system_tunnel_busy", False)
        ):
            return False

        # Do not compete with the CPU-heavy Tor bootstrap transition. A stable,
        # already-connected session remains eligible after the normal idle gate.
        if getattr(proxy_widget, "running", False) and not getattr(
            proxy_widget, "connected", False
        ):
            return False

        return True

    def _retry_deferred_page(self, index):
        if index not in self._page_placeholders:
            return
        if self._page_states.get(index) != "failed":
            return
        placeholder = self._page_placeholders[index]
        placeholder.set_loading()
        self._page_states[index] = "queued"
        try:
            self._page_preload_queue.remove(index)
        except ValueError:
            pass
        try:
            self._page_load_queue.remove(index)
        except ValueError:
            pass
        self._page_load_queue.appendleft(index)
        self.set_activity_status(
            "page.load",
            f"Loading {self._page_titles.get(index, 'page')}…",
            priority=100,
        )
        if self._page_load_timer.isActive():
            self._page_load_timer.stop()
        self._schedule_deferred_page_load(90)

    def _load_next_deferred_page(self):
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        if getattr(self, "_closing", False) or self._page_loading_index is not None:
            return

        is_preload = False
        index = None
        while self._page_load_queue:
            candidate = self._page_load_queue.popleft()
            if (
                candidate in self._page_placeholders
                and self._page_states.get(candidate) == "queued"
            ):
                index = candidate
                break

        if index is None and self._deferred_page_preloading_started:
            if not self._page_preload_queue:
                return
            if not self._can_preload_deferred_page():
                self._page_load_timer.start(self._PAGE_PRELOAD_RETRY_MS)
                return
            remaining = self._page_preload_next_allowed_at - time.monotonic()
            if remaining > 0:
                self._page_load_timer.start(max(200, int(remaining * 1000)))
                return
            while self._page_preload_queue:
                candidate = self._page_preload_queue.popleft()
                if (
                    candidate in self._page_placeholders
                    and self._page_states.get(candidate) == "unloaded"
                ):
                    index = candidate
                    is_preload = True
                    break

        if index is None:
            return

        self._page_loading_index = index
        self._page_loading_is_preload = is_preload
        self._page_states[index] = "loading"
        if not is_preload:
            self._page_placeholders[index].set_loading()
            self.set_activity_status(
                "page.load",
                f"Loading {self._page_titles.get(index, 'page')}…",
                priority=100,
            )

        # Importing page modules is ordinary Python work, so it runs on the
        # dedicated low-priority pool. QWidget constructors stay on the GUI
        # thread and are scheduled only after the module is ready.
        self._page_build_timer.start(90 if not is_preload else 35)

    def _deferred_page_module_spec(self, index):
        """Return the import target for a deferred page without constructing UI."""
        specs = {
            self.PAGE_SETTINGS: ("ui_.window.setting_window", "SettingWindow"),
            self.PAGE_BUNDLES: ("ui_.window.updater_window", "UpdaterWindow"),
            self.PAGE_SYSTEM_TUNNEL: ("ui_.window.tunnel_window", "TunnelManagerWindow"),
            self.PAGE_HELP: ("ui_.window.shortcuts_window", "ShortcutsWindow"),
            self.PAGE_STATISTICS: ("ui_.window.statistics_window", "StatisticsWindow"),
            self.PAGE_CUSTOM_TOR: ("ui_.window.tor_services_page", "TorServicesPage"),
            self.PAGE_DEVELOPER_TOR: ("ui_.window.onion_hosting_page", "OnionHostingPage"),
        }
        try:
            return specs[index]
        except KeyError as exc:
            raise ValueError(f"Unsupported deferred page index: {index}") from exc

    def _import_deferred_page_module(self, index):
        """Import one page module off the GUI thread; never instantiate a QWidget."""
        module_name, class_name = self._deferred_page_module_spec(index)
        try:
            module = importlib.import_module(module_name)
            page_type = getattr(module, class_name, None)
            if not isinstance(page_type, type):
                raise ImportError(
                    f"Deferred page module {module_name!r} has no {class_name} widget class."
                )
            return json.dumps({"index": int(index), "ok": True})
        except Exception as exc:
            # Expected preload failures remain quiet until that page is actually
            # opened. The placeholder will expose a retry action on navigation.
            logger.debug(
                "Could not import deferred page %s in the background: %s",
                self._page_titles.get(index, index),
                exc,
            )
            return json.dumps({
                "index": int(index),
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            })

    def _prepare_active_deferred_page_module(self):
        """Start or reuse one low-priority page-module import."""
        index = self._page_loading_index
        if index is None or getattr(self, "_closing", False):
            return
        if self._page_import_worker is not None:
            return

        if index in self._page_import_errors:
            self._page_construct_timer.start(0)
            return

        if index in self._page_imported_indices:
            if self._page_loading_is_preload and not self._can_preload_deferred_page():
                self._requeue_active_deferred_preload()
                return
            self._page_construct_timer.start(
                35 if self._page_loading_is_preload else 0
            )
            return

        worker = Worker(self._import_deferred_page_module, index)
        worker.signals.finished.connect(self._on_deferred_page_module_imported)
        worker.signals.error.connect(self._on_deferred_page_module_import_failed)
        self._page_import_worker = worker
        self._page_importing_index = index
        self._page_import_pool.start(worker, int(QThread.Priority.LowPriority.value))

    def _on_deferred_page_module_imported(self, result):
        self._page_import_worker = None
        importing_index = self._page_importing_index
        self._page_importing_index = None
        try:
            payload = json.loads(str(result))
            if not isinstance(payload, dict):
                raise ValueError("Malformed deferred page import result.")
            completed_index = int(payload.get("index", importing_index))
        except (TypeError, ValueError, json.JSONDecodeError):
            completed_index = importing_index
            payload = {
                "ok": False,
                "error": "The background page import returned an invalid result.",
            }
        if completed_index is None:
            return
        if payload.get("ok"):
            self._page_imported_indices.add(completed_index)
            self._page_import_errors.pop(completed_index, None)
        else:
            self._page_import_errors[completed_index] = str(
                payload.get("error") or "Page module import failed."
            )

        if getattr(self, "_closing", False):
            return
        if self._page_loading_index != completed_index:
            if self._page_loading_index is not None:
                # A demand page may have taken the active slot while an older
                # import worker was finishing after a startup retry.
                self._page_build_timer.start(0)
            else:
                self._schedule_deferred_page_load(0)
            return
        if (
            self._page_loading_is_preload
            and not self._can_preload_deferred_page()
        ):
            self._requeue_active_deferred_preload()
            return
        self._page_construct_timer.start(
            35 if self._page_loading_is_preload else 0
        )

    def _on_deferred_page_module_import_failed(self, error):
        self._page_import_worker = None
        failed_index = self._page_importing_index
        self._page_importing_index = None
        if failed_index is None:
            return
        self._page_import_errors[failed_index] = str(
            error or "Page module import failed."
        )
        if getattr(self, "_closing", False):
            return
        if self._page_loading_index != failed_index:
            if self._page_loading_index is not None:
                self._page_build_timer.start(0)
            else:
                self._schedule_deferred_page_load(0)
            return
        self._page_construct_timer.start(0)

    def _requeue_active_deferred_preload(self):
        """Return a warm-up page to its quiet queue when user activity resumes."""
        index = self._page_loading_index
        if index is None:
            return
        self._page_states[index] = "unloaded"
        self._page_preload_queue.appendleft(index)
        self._page_loading_index = None
        self._page_loading_is_preload = False
        if self._page_load_queue:
            self._schedule_deferred_page_load(0)
        elif not self._page_load_timer.isActive():
            self._page_load_timer.start(self._PAGE_PRELOAD_RETRY_MS)

    def _construct_active_deferred_page(self):
        index = self._page_loading_index
        is_preload = bool(self._page_loading_is_preload)
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            if index is not None:
                if is_preload:
                    self._page_states[index] = "unloaded"
                    self._page_preload_queue.appendleft(index)
                else:
                    self._page_states[index] = "queued"
                    self._page_load_queue.appendleft(index)
                self._page_loading_index = None
                self._page_loading_is_preload = False
            return
        if index is None:
            self._schedule_deferred_page_load(0)
            return
        if getattr(self, "_closing", False):
            self._page_loading_index = None
            self._page_loading_is_preload = False
            return

        # Re-check immediately before a synchronous QWidget constructor. User
        # activity during the background import cancels this warm-up attempt and
        # returns it to the quiet queue before any GUI-thread work begins.
        if is_preload and not self._can_preload_deferred_page():
            self._page_states[index] = "unloaded"
            self._page_preload_queue.appendleft(index)
            self._page_loading_index = None
            self._page_loading_is_preload = False
            if self._page_load_queue:
                self._schedule_deferred_page_load(0)
            else:
                self._page_load_timer.start(self._PAGE_PRELOAD_RETRY_MS)
            return

        placeholder = self._page_placeholders.get(index)
        if placeholder is None:
            self._page_loading_index = None
            self._page_loading_is_preload = False
            self._schedule_deferred_page_load(0)
            return

        if not is_preload:
            self.set_activity_status(
                "page.load",
                f"Loading {self._page_titles.get(index, 'page')}…",
                priority=100,
            )
        was_current = self.stack.currentWidget() is placeholder
        page = None
        page_load_started = time.perf_counter()
        try:
            module_error = self._page_import_errors.pop(index, None)
            if module_error:
                raise ImportError(module_error)

            # Imports are now cached by the worker. Only QWidget construction,
            # styling and stack insertion run synchronously on the GUI thread.
            priority_scope = (
                temporary_interactive_thread_priority("deferred-page-load")
                if not is_preload
                else nullcontext()
            )
            with priority_scope:
                page = self._build_deferred_page(index)
                if not isinstance(page, QWidget):
                    raise TypeError(
                        f"{self._page_titles.get(index, 'Page')} did not create a QWidget."
                    )
                # Style before inserting so a theme error cannot leave a partially
                # replaced stack entry or a stale page reference behind.
                self._ensure_page_theme(page)
                self.stack.removeWidget(placeholder)
                self.stack.insertWidget(index, page)
                # Reapply page-specific geometry after QStackedWidget reparents it.
                refresh_localized_geometry = getattr(
                    page, "refresh_localized_geometry", None
                )
                if callable(refresh_localized_geometry):
                    refresh_localized_geometry()
                    QTimer.singleShot(0, refresh_localized_geometry)
                self._page_placeholders.pop(index, None)
                self._page_states[index] = "ready"
                placeholder.deleteLater()
                if was_current:
                    self.stack.setCurrentWidget(page)
                if index == self.PAGE_SETTINGS:
                    self._apply_pending_settings_navigation()
            elapsed_ms = (time.perf_counter() - page_load_started) * 1000.0
            if is_preload:
                logger.debug(
                    "Deferred page %s quietly preloaded in %.1f ms.",
                    self._page_titles.get(index, index),
                    elapsed_ms,
                )
                cooldown_ms = (
                    5000 if elapsed_ms >= 180.0
                    else 3000 if elapsed_ms >= 80.0
                    else self._PAGE_PRELOAD_GAP_MS
                )
                self._page_preload_next_allowed_at = (
                    time.monotonic() + cooldown_ms / 1000.0
                )
            else:
                logger.info(
                    "Deferred page %s loaded on demand in %.1f ms.",
                    self._page_titles.get(index, index),
                    elapsed_ms,
                )
        except Exception as exc:
            # Constructors and theme hooks may fail after allocating a QWidget.
            # Dispose of any unattached instance and clear its public references
            # so Retry always creates a fresh, internally consistent page.
            if isinstance(page, QWidget) and self.stack.indexOf(page) >= 0:
                self._page_placeholders.pop(index, None)
                self._page_states[index] = "ready"
                placeholder.deleteLater()
                if was_current:
                    self.stack.setCurrentWidget(page)
            else:
                if isinstance(page, QWidget):
                    page.deleteLater()
                if self.stack.indexOf(placeholder) < 0:
                    self.stack.insertWidget(index, placeholder)
                if was_current:
                    self.stack.setCurrentWidget(placeholder)
                if index == self.PAGE_SETTINGS:
                    self.settingWidget = None
                    self.block_host_window = None
                    self.exclude_host_window = None
                elif index == self.PAGE_BUNDLES:
                    self.updater_window = None
                elif index == self.PAGE_SYSTEM_TUNNEL:
                    self.tunnel_window = None
                elif index == self.PAGE_HELP:
                    self.shortcutsWidget = None
                elif index == self.PAGE_STATISTICS:
                    self.statisticsWidget = None
                elif index == self.PAGE_CUSTOM_TOR:
                    self.customTorWidget = None
                elif index == self.PAGE_DEVELOPER_TOR:
                    self.developerTorWidget = None
                self._page_states[index] = "failed"
                placeholder.set_error(f"{type(exc).__name__}: {exc}")
                if is_preload:
                    self._page_preload_next_allowed_at = time.monotonic() + 5.0
                    logger.debug(
                        "Could not quietly preload deferred page %s.",
                        self._page_titles.get(index, index),
                        exc_info=True,
                    )
                else:
                    logger.exception(
                        "Could not load deferred page %s.",
                        self._page_titles.get(index, index),
                    )
        finally:
            self._page_loading_index = None
            self._page_loading_is_preload = False
            next_queued_page = next(
                (
                    queued_index
                    for queued_index in self._page_load_queue
                    if queued_index in self._page_placeholders
                    and self._page_states.get(queued_index) == "queued"
                ),
                None,
            )
            if next_queued_page is None:
                self.clear_activity_status("page.load")
            else:
                self.set_activity_status(
                    "page.load",
                    f"Loading {self._page_titles.get(next_queued_page, 'page')}…",
                    priority=100,
                )
            self._update_global_state()
            self._schedule_deferred_page_load(220 if self._page_load_queue else 500)


    def _create_window_system_menu(self):
        """Create the app-themed equivalent of the Windows caption system menu."""
        self.window_system_menu = QMenu(self)
        self.window_system_menu.setObjectName("windowSystemMenu")
        self.window_system_menu.setMinimumWidth(208)
        self.window_system_menu.setSeparatorsCollapsible(False)
        self.window_system_actions = {}

        action_specs = (
            ("restore", "Restore"),
            ("move", "Move"),
            ("size", "Size"),
        )
        for key, label in action_specs:
            self.window_system_actions[key] = self.window_system_menu.addAction(label)

        self.window_system_menu.addSeparator()
        self.window_system_actions["minimize"] = self.window_system_menu.addAction("Minimize")
        self.window_system_actions["maximize"] = self.window_system_menu.addAction("Maximize")
        self.window_system_menu.addSeparator()
        close_action = QAction("Close", self)
        close_action.setShortcut(QKeySequence("Alt+F4"))
        close_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.addAction(close_action)
        self.window_system_menu.addAction(close_action)
        self.window_system_actions["close"] = close_action

        self.window_system_actions["restore"].triggered.connect(self.showNormal)
        self.window_system_actions["move"].triggered.connect(
            lambda _checked=False: self._post_native_system_command(_SC_MOVE)
        )
        self.window_system_actions["size"].triggered.connect(
            lambda _checked=False: self._post_native_system_command(_SC_SIZE)
        )
        self.window_system_actions["minimize"].triggered.connect(self.showMinimized)
        self.window_system_actions["maximize"].triggered.connect(self.showMaximized)
        # Windows system-menu Close dismisses the window to the tray. Full
        # application shutdown is deliberately reserved for the Tray Exit action.
        close_action.triggered.connect(self.hide_to_tray)
        self.window_system_menu.aboutToShow.connect(self._sync_window_system_menu_actions)
        self._window_system_menu_pending = False

    def _sync_window_system_menu_actions(self):
        """Enable only the window commands that make sense in its current state."""
        actions = getattr(self, "window_system_actions", {})
        maximized = self.isMaximized()
        minimized = self.isMinimized()
        enabled = {
            "restore": maximized or minimized,
            "move": not maximized and not minimized,
            "size": not maximized and not minimized,
            "minimize": not minimized,
            "maximize": not maximized and not minimized,
            "close": True,
        }
        for key, state in enabled.items():
            action = actions.get(key)
            if action is not None:
                action.setEnabled(state)

    def _sync_window_system_menu_theme(self, mode=None):
        """Match the caption menu's surface, separators, hover and icons to the app theme."""
        menu = getattr(self, "window_system_menu", None)
        if menu is None:
            return

        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        surface, border, text, muted = p.surface, p.border, p.text, p.disabled
        hover, divider, danger, icon_color = p.selected, p.border, p.danger, p.text

        menu.setStyleSheet(f"""
            QMenu#windowSystemMenu {{
                background-color: {surface};
                color: {text};
                border: 1px solid {border};
                border-radius: 12px;
                padding: 6px;
            }}
            QMenu#windowSystemMenu::item {{
                color: {text};
                background: transparent;
                padding: 7px 18px 7px 10px;
                margin: 1px 3px;
                min-height: 19px;
                border-radius: 7px;
            }}
            QMenu#windowSystemMenu::item:selected {{
                color: {text};
                background-color: {hover};
            }}
            QMenu#windowSystemMenu::item:disabled {{
                color: {muted};
            }}
            QMenu#windowSystemMenu::separator {{
                height: 1px;
                background-color: {divider};
                margin: 4px 10px;
            }}
        """)

        icon_names = {
            "restore": "fa6s.window-restore",
            "move": "fa6s.arrows-up-down-left-right",
            "size": "fa6s.expand",
            "minimize": "fa6s.window-minimize",
            "maximize": "fa6s.window-maximize",
            "close": "fa6s.xmark",
        }
        for key, icon_name in icon_names.items():
            action = self.window_system_actions.get(key)
            if action is not None:
                color = danger if key == "close" else icon_color
                action.setIcon(qta.icon(icon_name, color=color))

    def _post_native_system_command(self, command):
        """Let Windows perform its native Move/Size interaction."""
        if not IS_WINDOWS:
            return
        hwnd = int(getattr(self, "_native_snap_hwnd", 0) or self.winId())
        user32 = getattr(self, "_native_user32", None)
        if not hwnd or user32 is None:
            return
        try:
            if command == _SC_MOVE:
                # SC_MOVE starts its drag from the current pointer position.
                # Place that pointer at the title bar's center first, instead
                # of leaving it at the edge where the system menu was opened.
                titlebar = getattr(self, "title_bar", None)
                if titlebar is not None:
                    center = titlebar.rect().center()
                    QCursor.setPos(titlebar.mapToGlobal(center))

            post_message = user32.PostMessageW
            post_message.argtypes = (
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            )
            post_message.restype = wintypes.BOOL
            if not post_message(
                wintypes.HWND(hwnd),
                _WM_SYSCOMMAND,
                wintypes.WPARAM(command),
                wintypes.LPARAM(0),
            ):
                logger.debug("Could not post native window command 0x%X.", command)
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Native window command failed.", exc_info=True)

    def _queue_window_system_menu(self, position=None, *, keyboard=False):
        """Defer popup creation until the current native message has returned."""
        if getattr(self, "_window_system_menu_pending", False):
            return
        self._window_system_menu_pending = True
        anchor = QPoint(position) if position is not None else None
        QTimer.singleShot(
            0,
            lambda current_anchor=anchor, from_keyboard=keyboard:
                self._show_window_system_menu(current_anchor, keyboard=from_keyboard),
        )

    def _show_window_system_menu(self, position=None, *, keyboard=False):
        self._window_system_menu_pending = False
        menu = getattr(self, "window_system_menu", None)
        if menu is None or not self.isVisible() or self.isMinimized():
            return

        if position is None:
            titlebar = getattr(self, "title_bar", None)
            if titlebar is None:
                return
            position = titlebar.app_icon.mapToGlobal(
                QPoint(0, titlebar.app_icon.height())
            )

        self._sync_window_system_menu_actions()
        menu.popup(position)
        if keyboard:
            first_enabled = next(
                (
                    action for action in menu.actions()
                    if action.isEnabled() and not action.isSeparator()
                ),
                None,
            )
            if first_enabled is not None:
                menu.setActiveAction(first_enabled)

    def _enable_native_snap_support(self):
        """Expose a custom frame as a native, resizable Windows main window."""
        if not IS_WINDOWS:
            return

        try:
            hwnd = int(self.winId())
            if not hwnd or hwnd == self._native_snap_hwnd:
                return

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            # Cache APIs used by WM_NCHITTEST. That message is frequent while
            # resizing/hovering near the frame; DLL lookup and ctypes signature
            # setup must not happen in the interactive hit-test path.
            self._native_user32 = user32
            try:
                self._native_dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
                self._native_dwm_get_window_attribute = (
                    self._native_dwmapi.DwmGetWindowAttribute
                )
                self._native_dwm_get_window_attribute.argtypes = (
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_void_p,
                    ctypes.c_uint,
                )
                self._native_dwm_get_window_attribute.restype = ctypes.c_long
            except (AttributeError, OSError):
                self._native_dwmapi = None
                self._native_dwm_get_window_attribute = None
                logger.debug("DWM frame-bound queries are unavailable.", exc_info=True)

            map_window_points = user32.MapWindowPoints
            map_window_points.argtypes = (
                wintypes.HWND, wintypes.HWND,
                ctypes.POINTER(wintypes.POINT), wintypes.UINT
            )
            map_window_points.restype = ctypes.c_int
            self._native_map_window_points = map_window_points

            get_window_rect = user32.GetWindowRect
            get_window_rect.argtypes = (
                wintypes.HWND, ctypes.POINTER(wintypes.RECT)
            )
            get_window_rect.restype = wintypes.BOOL
            self._native_get_window_rect = get_window_rect

            self._native_dpi_scale = max(1.0, float(self.devicePixelRatioF()))
            get_dpi_for_window = getattr(user32, "GetDpiForWindow", None)
            if get_dpi_for_window is not None:
                get_dpi_for_window.argtypes = (wintypes.HWND,)
                get_dpi_for_window.restype = wintypes.UINT
                native_dpi = int(get_dpi_for_window(wintypes.HWND(hwnd)))
                if native_dpi > 0:
                    self._native_dpi_scale = max(1.0, native_dpi / 96.0)

            get_window_long = getattr(
                user32, "GetWindowLongPtrW", user32.GetWindowLongW
            )
            set_window_long = getattr(
                user32, "SetWindowLongPtrW", user32.SetWindowLongW
            )
            get_window_long.argtypes = (wintypes.HWND, ctypes.c_int)
            get_window_long.restype = ctypes.c_ssize_t
            set_window_long.argtypes = (
                wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t
            )
            set_window_long.restype = ctypes.c_ssize_t

            # Qt's FramelessWindowHint initially creates a WS_POPUP window.
            # Normalize it to WS_OVERLAPPEDWINDOW so Windows owns the normal
            # taskbar minimize/restore transition and its configured animation.
            # WM_NCCALCSIZE below keeps the entire client area available to our
            # custom title bar, so no native caption is painted over the UI.
            style_index = -16  # GWL_STYLE
            style = int(get_window_long(wintypes.HWND(hwnd), style_index)) & 0xFFFFFFFF
            native_style = _native_main_window_style(style)
            if native_style != style:
                ctypes.set_last_error(0)
                previous = set_window_long(
                    wintypes.HWND(hwnd),
                    style_index,
                    ctypes.c_ssize_t(native_style),
                )
                error = ctypes.get_last_error()
                if previous == 0 and error:
                    raise OSError(error, "SetWindowLongPtrW failed")

                # Recalculate the non-client frame after changing native styles.
                # The WM_NCCALCSIZE handler preserves our custom client geometry.
                set_window_pos = user32.SetWindowPos
                set_window_pos.argtypes = (
                    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                    ctypes.c_int, ctypes.c_int, wintypes.UINT
                )
                set_window_pos.restype = wintypes.BOOL
                flags = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
                if not set_window_pos(
                    wintypes.HWND(hwnd), None, 0, 0, 0, 0, flags
                ):
                    raise ctypes.WinError(ctypes.get_last_error())

            self._native_snap_hwnd = hwnd
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug(
                "Could not enable native Windows snap/maximize styles.",
                exc_info=True,
            )

    def _set_native_max_button_hovered(self, hovered):
        """Mirror the non-client hover state to the Qt maximize button."""
        hovered = bool(hovered)
        if hovered == self._native_max_button_hovered:
            return
        self._native_max_button_hovered = hovered
        titlebar = getattr(self, "title_bar", None)
        button = getattr(titlebar, "btn_max", None) if titlebar is not None else None
        if button is not None:
            QApplication.sendEvent(
                button,
                QEvent(QEvent.Type.Enter if hovered else QEvent.Type.Leave),
            )
            button.update()

    def _forward_native_max_button_mouse_event(self, event_type, button, buttons):
        """Translate native non-client mouse messages to the existing Qt maximize button."""
        titlebar = getattr(self, "title_bar", None)
        target = getattr(titlebar, "btn_max", None) if titlebar is not None else None
        if target is None:
            return

        global_position = QCursor.pos()
        local_position = target.mapFromGlobal(global_position)
        event = QMouseEvent(
            event_type,
            QPointF(local_position),
            QPointF(global_position),
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(target, event)

    def nativeEvent(self, event_type, message):
        """Give Windows native drag and maximize hit-testing for the custom title bar."""
        if not IS_WINDOWS or event_type != b"windows_generic_MSG":
            return super().nativeEvent(event_type, message)

        try:
            native_message = wintypes.MSG.from_address(int(message))

            if (
                native_message.message == _WM_NCRBUTTONUP
                and (int(native_message.wParam) & 0xFFFF) == _HTCAPTION
            ):
                self._queue_window_system_menu(QCursor.pos())
                return True, 0

            if (
                native_message.message == _WM_SYSKEYDOWN
                and int(native_message.wParam) == _VK_SPACE
                and int(native_message.lParam) & 0x20000000
            ):
                self._queue_window_system_menu(keyboard=True)
                return True, 0

            if native_message.message == _WM_SYSCOMMAND:
                system_command = int(native_message.wParam) & 0xFFF0
                if system_command == _SC_CLOSE:
                    # Taskbar Close, the native caption close and Alt+F4 are
                    # ordinary window-dismissal actions. Keep Tor alive in the
                    # tray; the Tray menu's explicit Exit command owns shutdown.
                    QTimer.singleShot(0, self.hide_to_tray)
                    return True, 0
                if system_command == _SC_KEYMENU and int(native_message.lParam) == _VK_SPACE:
                    self._queue_window_system_menu(keyboard=True)
                    return True, 0

            if native_message.message == _WM_DPICHANGED:
                dpi_x = int(native_message.wParam) & 0xFFFF
                if dpi_x > 0:
                    self._native_dpi_scale = max(1.0, dpi_x / 96.0)
                # Let Qt process the suggested resize first, then re-apply the
                # DWM frame attributes on the destination monitor. DWM owns the
                # corner geometry, so it remains native rather than being
                # manually scaled with the window's device-pixel ratio.
                QTimer.singleShot(
                    0, lambda: self._apply_window_frame_border(force_native=True)
                )
                return super().nativeEvent(event_type, message)

            # The OS uses HTMAXBUTTON for the native Snap Layouts dwell. These
            # non-client messages do not reach QPushButton normally, so bridge them
            # to the existing Qt widget rather than drawing a second native control.
            titlebar = getattr(self, "title_bar", None)
            max_button = getattr(titlebar, "btn_max", None) if titlebar is not None else None

            if native_message.message == _WM_NCMOUSEMOVE:
                if self._native_max_button_hovered:
                    self._forward_native_max_button_mouse_event(
                        QEvent.Type.MouseMove,
                        Qt.MouseButton.NoButton,
                        Qt.MouseButton.NoButton,
                    )
                    # Deliver the movement to Qt, not DefWindowProc's classic
                    # caption-button loop. The OS still sees HTMAXBUTTON in hit-test.
                    return True, 0

            if native_message.message == _WM_NCMOUSELEAVE:
                self._set_native_max_button_hovered(False)
                return True, 0

            if (
                native_message.message in (_WM_NCLBUTTONDOWN, _WM_NCLBUTTONDBLCLK)
                and max_button is not None
                and max_button.rect().contains(max_button.mapFromGlobal(QCursor.pos()))
            ):
                self._native_max_button_pressed = True
                user32 = self._native_user32 or ctypes.WinDLL("user32", use_last_error=True)
                set_capture = user32.SetCapture
                set_capture.argtypes = (wintypes.HWND,)
                set_capture.restype = wintypes.HWND
                set_capture(wintypes.HWND(native_message.hWnd))
                self._forward_native_max_button_mouse_event(
                    QEvent.Type.MouseButtonPress,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
                # Use HWND capture so the same Qt button receives move/up even
                # if the pointer leaves the non-client maximize rectangle.
                # Never run DefWindowProc's own caption-button click loop.
                return True, 0

            if native_message.message == _WM_MOUSEMOVE and self._native_max_button_pressed:
                self._forward_native_max_button_mouse_event(
                    QEvent.Type.MouseMove,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
                return True, 0

            if native_message.message in (_WM_LBUTTONUP, _WM_NCLBUTTONUP) and self._native_max_button_pressed:
                self._native_max_button_pressed = False
                self._forward_native_max_button_mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
                user32 = self._native_user32 or ctypes.WinDLL("user32", use_last_error=True)
                user32.ReleaseCapture.argtypes = ()
                user32.ReleaseCapture.restype = wintypes.BOOL
                user32.ReleaseCapture()
                return True, 0

            if native_message.message == _WM_CAPTURECHANGED:
                # Qt's normal button release clears the tracked press before
                # releasing capture. If Windows reports capture loss while a
                # press is still active, recover only that one control.
                guard = getattr(self, "_home_island_mouse_guard", None)
                if guard is not None:
                    guard.native_capture_lost()
                if self._native_max_button_pressed:
                    self._native_max_button_pressed = False
                    if max_button is not None:
                        max_button.setDown(False)
                    self._set_native_max_button_hovered(False)
                return super().nativeEvent(event_type, message)

            if native_message.message == _WM_ENTERSIZEMOVE:
                self._native_move_loop_active = True
                menu_bar = getattr(self, "menu_bar", None)
                if menu_bar is not None:
                    menu_bar.set_live_resize_active(True)
                proxy_page = getattr(self, "proxyWidget", None)
                if proxy_page is not None:
                    proxy_page.set_live_resize_active(True)
                return super().nativeEvent(event_type, message)
            if native_message.message == _WM_EXITSIZEMOVE:
                self._native_move_loop_active = False
                menu_bar = getattr(self, "menu_bar", None)
                if menu_bar is not None:
                    menu_bar.set_live_resize_active(False)
                proxy_page = getattr(self, "proxyWidget", None)
                if proxy_page is not None:
                    proxy_page.set_live_resize_active(False)
                # Re-evaluate only after Windows has completed Snap/resize
                # placement; intermediate WM_MOVING rectangles are transient.
                QTimer.singleShot(
                    0, lambda: self._apply_window_frame_border(force_native=True)
                )
                return super().nativeEvent(event_type, message)
            if native_message.message == _WM_MOVING:
                # Keep the off-screen guard for window dragging only. Windows
                # owns WM_SIZING and its live size loop; querying monitor/DPI
                # information on every sizing tick was adding avoidable latency.
                user32 = self._native_user32
                if user32 is None:
                    return super().nativeEvent(event_type, message)
                moving_rect = ctypes.cast(
                    int(native_message.lParam),
                    ctypes.POINTER(wintypes.RECT),
                ).contents
                monitor_from_rect = user32.MonitorFromRect
                monitor_from_rect.argtypes = (
                    ctypes.POINTER(wintypes.RECT), wintypes.DWORD
                )
                monitor_from_rect.restype = wintypes.HANDLE
                monitor = monitor_from_rect(
                    ctypes.byref(moving_rect), 2  # MONITOR_DEFAULTTONEAREST
                )
                if monitor:
                    info = _MONITORINFO()
                    info.cbSize = ctypes.sizeof(info)
                    get_monitor_info = user32.GetMonitorInfoW
                    get_monitor_info.argtypes = (
                        wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)
                    )
                    get_monitor_info.restype = wintypes.BOOL
                    if get_monitor_info(monitor, ctypes.byref(info)):
                        work = info.rcWork
                        work_area = QRect(
                            work.left,
                            work.top,
                            work.right - work.left,
                            work.bottom - work.top,
                        )
                        width = moving_rect.right - moving_rect.left
                        height = moving_rect.bottom - moving_rect.top

                        dpi = 96
                        try:
                            get_dpi_for_monitor = ctypes.WinDLL("shcore").GetDpiForMonitor
                            get_dpi_for_monitor.argtypes = (
                                wintypes.HANDLE,
                                ctypes.c_int,
                                ctypes.POINTER(wintypes.UINT),
                                ctypes.POINTER(wintypes.UINT),
                            )
                            get_dpi_for_monitor.restype = ctypes.c_long
                            dpi_x = wintypes.UINT()
                            dpi_y = wintypes.UINT()
                            if get_dpi_for_monitor(
                                monitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
                            ) == 0 and dpi_x.value:
                                dpi = dpi_x.value
                        except (AttributeError, OSError, TypeError):
                            pass

                        scale = max(1.0, float(dpi) / 96.0)
                        logical_work_width = work_area.width() / scale
                        logical_work_height = work_area.height() / scale
                        visible_width = round(
                            min(120, max(88, int(logical_work_width // 12))) * scale
                        )
                        visible_titlebar = round(
                            min(40, max(28, int(logical_work_height // 12))) * scale
                        )
                        proposed = QRect(
                            moving_rect.left, moving_rect.top, width, height
                        )
                        constrained = _clamp_window_rect_to_work_area(
                            proposed,
                            work_area,
                            visible_width=visible_width,
                            visible_titlebar=visible_titlebar,
                        )
                        moving_rect.left = constrained.left()
                        moving_rect.top = constrained.top()
                        moving_rect.right = constrained.left() + width
                        moving_rect.bottom = constrained.top() + height
                        return True, 1
            if native_message.message == _WM_NCCALCSIZE:
                # Keep the custom Qt frame edge-to-edge while the native
                # thick-frame style supplies resize and Snap behavior.
                return True, 0
            if native_message.message == _WM_NCHITTEST:
                # WM_NCHITTEST lParam is a screen-space point. Use it with
                # GetWindowRect's screen-space rectangle for resize hit-testing;
                # do not mix MapWindowPoints output with Qt logical dimensions.
                screen_point = wintypes.POINT(
                    ctypes.c_short(native_message.lParam & 0xFFFF).value,
                    ctypes.c_short((native_message.lParam >> 16) & 0xFFFF).value,
                )

                resize_bounds_available = False
                if not self.isMaximized() and not self.isFullScreen():
                    get_window_rect = self._native_get_window_rect
                    if get_window_rect is not None:
                        native_rect = wintypes.RECT()
                        if get_window_rect(
                            wintypes.HWND(native_message.hWnd),
                            ctypes.byref(native_rect),
                        ):
                            resize_bounds_available = True
                            native_bounds = QRect(
                                native_rect.left,
                                native_rect.top,
                                native_rect.right - native_rect.left,
                                native_rect.bottom - native_rect.top,
                            )
                            resize_hit = _native_resize_hit_test(
                                QPoint(screen_point.x, screen_point.y),
                                native_bounds,
                                border=_native_resize_border(self._native_dpi_scale),
                            )
                            if resize_hit is not None:
                                self._set_native_max_button_hovered(False)
                                return True, resize_hit

                map_window_points = self._native_map_window_points
                if map_window_points is None:
                    return super().nativeEvent(event_type, message)

                # Keep a separate copy for title-bar controls. This mapping is
                # only for Qt child geometry; it is not reused for native sizing.
                client_point = wintypes.POINT(screen_point.x, screen_point.y)
                map_window_points(
                    wintypes.HWND(0),
                    wintypes.HWND(native_message.hWnd),
                    ctypes.byref(client_point),
                    1,
                )
                point = _native_point_to_logical(
                    QPoint(client_point.x, client_point.y), self._native_dpi_scale
                )

                # Fallback only if Win32 could not provide the native frame rect.
                if (
                    not resize_bounds_available
                    and not self.isMaximized()
                    and not self.isFullScreen()
                ):
                    resize_hit = _native_resize_hit_test(
                        point, QRect(0, 0, self.width(), self.height())
                    )
                    if resize_hit is not None:
                        self._set_native_max_button_hovered(False)
                        return True, resize_hit

                hit_test = None
                if hasattr(self, "title_bar"):
                    titlebar = self.title_bar
                    titlebar_rect = QRect(
                        titlebar.mapTo(self, QPoint(0, 0)), titlebar.size()
                    )
                    maximize = titlebar.btn_max
                    maximize_rect = QRect(
                        maximize.mapTo(self, QPoint(0, 0)), maximize.size()
                    )
                    other_button_rects = []
                    for button in (titlebar.btn_min, titlebar.btn_close):
                        other_button_rects.append(
                            QRect(button.mapTo(self, QPoint(0, 0)), button.size())
                        )

                    hit_test = _native_titlebar_hit_test(
                        point, titlebar_rect, maximize_rect, other_button_rects
                    )
                    self._set_native_max_button_hovered(hit_test == _HTMAXBUTTON)
                    # Native frame resize handles take priority around the outer
                    # edges; the remaining controls are handled by Qt. HTMAXBUTTON
                    # is still returned to Windows for its native Snap Layouts flyout.
                    if hit_test in (_HTMAXBUTTON, _HTCLIENT):
                        return True, hit_test

                # Blank title-bar space remains native caption space. Besides
                # dragging and double-click maximize, this allows Windows to
                # show its real system menu for Alt+Space and caption right-click.
                if hit_test is not None:
                    return True, hit_test
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Native title-bar hit testing failed.", exc_info=True)

        return super().nativeEvent(event_type, message)

    @staticmethod
    def _snapped_window_edges(window_geometry, available_geometry, tolerance: int = 6):
        """Return monitor edges touched by the current window rectangle."""
        tolerance = max(0, int(tolerance))
        edges = set()
        if abs(window_geometry.left() - available_geometry.left()) <= tolerance:
            edges.add("left")
        if abs(window_geometry.right() - available_geometry.right()) <= tolerance:
            edges.add("right")
        if abs(window_geometry.top() - available_geometry.top()) <= tolerance:
            edges.add("top")
        if abs(window_geometry.bottom() - available_geometry.bottom()) <= tolerance:
            edges.add("bottom")
        return edges

    def _native_window_square_edges(self):
        """Detect real Snap edges from the visible DWM frame, not the invisible resize gutter."""
        if not IS_WINDOWS:
            return None
        try:
            user32 = self._native_user32 or ctypes.WinDLL("user32", use_last_error=True)
            hwnd = int(self.winId())
            if not hwnd:
                return None

            native_rect = wintypes.RECT()
            get_window_rect = user32.GetWindowRect
            get_window_rect.argtypes = (
                wintypes.HWND, ctypes.POINTER(wintypes.RECT)
            )
            get_window_rect.restype = wintypes.BOOL
            if not get_window_rect(wintypes.HWND(hwnd), ctypes.byref(native_rect)):
                return None

            monitor_from_rect = user32.MonitorFromRect
            monitor_from_rect.argtypes = (
                ctypes.POINTER(wintypes.RECT), wintypes.DWORD
            )
            monitor_from_rect.restype = wintypes.HANDLE
            monitor = monitor_from_rect(
                ctypes.byref(native_rect), 2  # MONITOR_DEFAULTTONEAREST
            )
            if not monitor:
                return None

            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            get_monitor_info = user32.GetMonitorInfoW
            get_monitor_info.argtypes = (
                wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)
            )
            get_monitor_info.restype = wintypes.BOOL
            if not get_monitor_info(monitor, ctypes.byref(info)):
                return None

            work = info.rcWork
            scale = max(1.0, float(getattr(self, "_native_dpi_scale", 1.0)))
            fallback_tolerance = self._native_snap_edge_tolerance(scale)
            fallback_edges = set()
            if abs(native_rect.left - work.left) <= fallback_tolerance:
                fallback_edges.add("left")
            if abs(native_rect.right - work.right) <= fallback_tolerance:
                fallback_edges.add("right")
            if abs(native_rect.top - work.top) <= fallback_tolerance:
                fallback_edges.add("top")
            if abs(native_rect.bottom - work.bottom) <= fallback_tolerance:
                fallback_edges.add("bottom")

            # GetWindowRect includes the invisible resize frame. When DWM can
            # provide visible bounds, those are authoritative: do not union
            # them with the resize-gutter rectangle or a floating window parked
            # near a monitor edge can be mistaken for a snapped window.
            get_window_attribute = self._native_dwm_get_window_attribute
            if get_window_attribute is not None:
                try:
                    visible_rect = wintypes.RECT()
                    result = get_window_attribute(
                        ctypes.c_void_p(hwnd),
                        _DWMWA_EXTENDED_FRAME_BOUNDS,
                        ctypes.byref(visible_rect),
                        ctypes.sizeof(visible_rect),
                    )
                    if result == 0:
                        visible_tolerance = max(3, round(4 * scale))
                        visible_edges = set()
                        if abs(visible_rect.left - work.left) <= visible_tolerance:
                            visible_edges.add("left")
                        if abs(visible_rect.right - work.right) <= visible_tolerance:
                            visible_edges.add("right")
                        if abs(visible_rect.top - work.top) <= visible_tolerance:
                            visible_edges.add("top")
                        if abs(visible_rect.bottom - work.bottom) <= visible_tolerance:
                            visible_edges.add("bottom")
                        return visible_edges
                except (AttributeError, OSError, TypeError, ValueError, OverflowError):
                    logger.debug("Could not read the DWM visible frame bounds.", exc_info=True)

            return fallback_edges
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Could not read the native snapped window rectangle.", exc_info=True)
            return None

    @staticmethod
    def _window_frame_hard_edges(native_edges, logical_edges=()):
        """Prefer the DWM visible frame; use Qt geometry only as a native fallback."""
        detected_edges = (
            native_edges if native_edges is not None else logical_edges
        )
        valid_edges = set(detected_edges or ()) & {
            "left", "right", "top", "bottom"
        }
        # DWM's corner preference is per-window. Once a real edge contact
        # selects square native corners, expose that as a global frame policy.
        return (
            {"left", "right", "top", "bottom"}
            if valid_edges
            else set()
        )

    @staticmethod
    def _native_snap_edge_tolerance(dpi_scale: float) -> int:
        """Scale the invisible Win32 resize border used when matching work-area edges."""
        try:
            scale = max(1.0, float(dpi_scale))
        except (TypeError, ValueError):
            scale = 1.0
        return max(12, round(12 * scale))

    @staticmethod
    def _window_frame_visible_width(
        configured_width: int, *, full_screen: bool, maximized: bool = False
    ) -> int:
        """Hide the decorative frame in maximized/full-screen states without changing its saved setting."""
        if full_screen or maximized:
            return 0
        try:
            return max(0, min(8, int(configured_width)))
        except (TypeError, ValueError, OverflowError):
            return 1

    def _window_frame_square_edges(self):
        """Return a single square-corner mode for maximized, snapped, or full-screen windows."""
        if self.isMaximized() or self.isFullScreen():
            return self._window_frame_hard_edges({"maximized"})

        # GetWindowRect is the preferred Windows source, but it can miss some
        # Snap placements because its invisible resize frame and monitor work
        # area do not always line up. Always cross-check Qt's logical geometry;
        # an empty native result must not suppress a positive Qt edge match.
        native_edges = self._native_window_square_edges()
        if native_edges is not None:
            return self._window_frame_hard_edges(native_edges)

        # Only use Qt's logical geometry when the native DWM query could not
        # provide visible bounds. Never merge its estimate with DWM's answer.
        frame = self.frameGeometry()
        screen = self._screen_for_geometry(frame)
        logical_edges = set()
        if screen is not None:
            logical_edges = self._snapped_window_edges(
                frame, screen.availableGeometry(), tolerance=3
            )
        return self._window_frame_hard_edges(None, logical_edges)

    def _schedule_window_frame_border_refresh(self) -> None:
        """Coalesce snap-edge/DWM checks until interactive move/resize settles."""
        timer = getattr(self, "_window_frame_refresh_timer", None)
        if timer is not None:
            timer.start()

    def _apply_window_frame_border(self, *, force_native: bool = False) -> None:
        """Apply one coherent rounded/fixed-edge policy to DWM and the custom outline."""
        overlay = getattr(self, "window_frame_overlay", None)
        if overlay is None:
            return
        try:
            configured_width = int(CONFIG.get("window_border_width", 1))
        except (TypeError, ValueError):
            configured_width = 1
        maximized = self.isMaximized()
        full_screen = self.isFullScreen()
        width = self._window_frame_visible_width(
            configured_width,
            full_screen=full_screen,
            maximized=maximized,
        )
        square_edges = self._window_frame_square_edges()
        changed = overlay.set_border(
            width,
            CONFIG.get("mode", "dark"),
            square_edges=square_edges,
        )
        # DWM exposes one corner policy per HWND. Keep it and the custom
        # painter in the same two states: all-square on Snap/Maximize, all-round
        # for a floating window.
        native_corner_mode = 1 if (maximized or full_screen or square_edges) else 2
        previous_native_mode = getattr(self, "_native_window_corner_mode", None)
        if IS_WINDOWS and (
            force_native or changed or native_corner_mode != previous_native_mode
        ):
            self._native_window_corner_mode = native_corner_mode
            self._apply_native_window_corners(square_edges=square_edges)

    def _refresh_layout_after_restore(self):
        if self.isMinimized() or not hasattr(self, "stack"):
            return
        # Windows can restore a frameless QWidget tree before the central
        # layout has recomputed all child sizes. Activate layouts on the next
        # event-loop turn and request a fresh paint without changing the window size.
        for widget in (self.main_widget, self.stack, self.stack.currentWidget()):
            if widget is None:
                continue
            layout = widget.layout()
            if layout is not None:
                layout.activate()
            widget.updateGeometry()
            widget.update()
        self.main_layout.activate()
        self.update()
        self.repaint()

    def showEvent(self, event):
        super().showEvent(event)
        # The OS theme may have changed while TorProxy was hidden in the tray.
        self._ensure_visible_theme_pages()
        # Recheck in case Qt recreated the native HWND after a window-flag change.
        self._enable_native_snap_support()
        self._apply_window_frame_border(force_native=True)
        # Apply once more after the native HWND has completed its first show.
        QTimer.singleShot(
            0, lambda: self._apply_window_frame_border(force_native=True)
        )
        QTimer.singleShot(0, self._refresh_layout_after_restore)
        self._page_preloading_paused = False
        self._resume_deferred_page_loading()

    def hideEvent(self, event):
        self._pause_deferred_page_loading()
        super().hideEvent(event)

    def _pause_deferred_page_loading(self):
        """Pause background imports and construction while the window is unavailable."""
        self._page_preloading_paused = True
        for timer_name in (
            "_page_load_timer",
            "_page_build_timer",
            "_page_construct_timer",
            "_page_preload_start_timer",
        ):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()

        index = self._page_loading_index
        if index is None:
            return
        if self._page_loading_is_preload:
            self._page_states[index] = "unloaded"
            if index not in self._page_preload_queue:
                self._page_preload_queue.appendleft(index)
        else:
            self._page_states[index] = "queued"
            if index not in self._page_load_queue:
                self._page_load_queue.appendleft(index)
        self._page_loading_index = None
        self._page_loading_is_preload = False

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange:
            # DWM can refresh the non-client frame when activation changes.
            QTimer.singleShot(
                0, lambda: self._apply_window_frame_border(force_native=True)
            )
        if event.type() == QEvent.Type.WindowStateChange:
            # Keep the custom maximize/restore glyph in sync when Windows
            # maximizes the window through Snap, Win+Arrow or the taskbar.
            titlebar = getattr(self, "title_bar", None)
            if titlebar is not None:
                titlebar._sync_maximize_button()
            self._apply_window_frame_border(force_native=True)
            # Window-state transitions can complete after the first notification.
            QTimer.singleShot(
                0, lambda: self._apply_window_frame_border(force_native=True)
            )
            if self.isMinimized():
                self._pause_deferred_page_loading()
            else:
                self._page_preloading_paused = False
                self._resume_deferred_page_loading()
                QTimer.singleShot(0, self._refresh_layout_after_restore)

    def _apply_native_window_corners(self, *, square_edges=None):
        """Keep DWM's whole-window corner mode aligned with the custom frame."""
        # Keep native DWM metrics in logical pixels; do not multiply it by Qt's DPR.
        if not IS_WINDOWS or not self.isVisible():
            return

        # Windows 11 exposes both attributes through DwmSetWindowAttribute.
        # Older Windows builds reject unsupported attributes; that is a no-op.
        try:
            hwnd = int(self.winId())
            if not hwnd:
                return
            dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
            set_window_attribute = dwmapi.DwmSetWindowAttribute
            set_window_attribute.argtypes = (
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.c_void_p,
                ctypes.c_uint,
            )
            set_window_attribute.restype = ctypes.c_long

            # DWMWA_WINDOW_CORNER_PREFERENCE = 33
            # DWMWCP_DONOTROUND = 1; DWMWCP_ROUND = 2; DWMWCP_ROUNDSMALL = 3.
            # DWMWA_WINDOW_CORNER_PREFERENCE is whole-HWND, not per-corner.
            # Use one explicit decision shared by the custom frame: square all
            # corners for Snap/Maximize/Fullscreen, otherwise round all four.
            if square_edges is None:
                square_edges = self._window_frame_square_edges()
            if self.isMaximized() or self.isFullScreen() or square_edges:
                native_preference = 1  # DWMWCP_DONOTROUND
            else:
                native_preference = 2  # DWMWCP_ROUND
            preference = ctypes.c_int(native_preference)
            result = set_window_attribute(
                ctypes.c_void_p(hwnd),
                _DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(preference),
                ctypes.sizeof(preference),
            )
            if result != 0:
                logger.debug(
                    "Windows DWM rounded-corner preference is unavailable (HRESULT 0x%08X).",
                    result & 0xFFFFFFFF,
                )

            # The custom overlay is the only visible border. Leaving DWM's
            # independently painted border enabled created a second line and
            # ignored the user's border-width=0 setting.
            border_none = ctypes.c_uint(_DWMWA_COLOR_NONE)
            border_result = set_window_attribute(
                ctypes.c_void_p(hwnd),
                _DWMWA_BORDER_COLOR,
                ctypes.byref(border_none),
                ctypes.sizeof(border_none),
            )
            if border_result != 0:
                logger.debug(
                    "Windows DWM border color is unavailable (HRESULT 0x%08X).",
                    border_result & 0xFFFFFFFF,
                )
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Could not apply the native Windows window frame.", exc_info=True)

    def _screen_for_geometry(self, geometry):
        center = geometry.center()
        screen = QGuiApplication.screenAt(center)
        if screen is not None:
            return screen
        screens = QGuiApplication.screens()
        if not screens:
            return None

        def distance_to_screen(candidate):
            area = candidate.availableGeometry()
            nearest_x = min(max(center.x(), area.left()), area.right())
            nearest_y = min(max(center.y(), area.top()), area.bottom())
            return (center.x() - nearest_x) ** 2 + (center.y() - nearest_y) ** 2

        return min(screens, key=distance_to_screen)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # WindowFrameOverlay tracks the central widget's geometry independently.
        # Defer snap-edge/DWM policy checks until the resize drag settles.
        if hasattr(self, "window_frame_overlay"):
            self._schedule_window_frame_border_refresh()

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "window_frame_overlay"):
            self._schedule_window_frame_border_refresh()
        if (
            self._constraining_move
            or self._native_move_loop_active
            or self.isMinimized()
            or self.isMaximized()
            or self.isFullScreen()
        ):
            return
        screen = self._screen_for_geometry(self.frameGeometry())
        if screen is None:
            return
        area = screen.availableGeometry()
        visible_width = min(120, max(88, area.width() // 12))
        visible_titlebar = min(40, max(28, area.height() // 12))
        frame = self.frameGeometry()
        min_x = area.left() - frame.width() + visible_width
        max_x = area.right() - visible_width + 1
        min_y = area.top()
        max_y = area.bottom() - visible_titlebar + 1
        target_x = min(max(self.x(), min_x), max_x)
        target_y = min(max(self.y(), min_y), max_y)
        if target_x != self.x() or target_y != self.y():
            self._constraining_move = True
            try:
                self.move(target_x, target_y)
            finally:
                self._constraining_move = False

    def _toggle_visibility(self):
        if self.isVisible() and not self.isMinimized():
            self.hide_to_tray()
            return
        self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def hide_to_tray(self):
        """Hide the main window without stopping Tor or removing the tray icon."""
        self.hide()
        if hasattr(self, "tray_icon") and not self.tray_icon.isVisible():
            self.tray_icon.show()
        logger.debug("TorProxy window hidden to the system tray.")

    @contextmanager
    def shortcut_capture_scope(self):
        """Suspend every registered shortcut while a key-binding dialog listens.

        Global bindings are unregistered by HotkeyManager and the QActions
        attached to this main window are disabled temporarily. New navigation
        or application shortcuts can use these same registries without being
        triggered by keys being recorded in the capture dialog.
        """
        actions = [
            action for action in self.actions()
            if not action.shortcut().isEmpty()
        ]
        action_states = [(action, action.isEnabled()) for action in actions]
        manager = getattr(self, "hotkey_manager", None)
        suspended = False
        try:
            if manager is not None:
                manager.suspend()
                suspended = True
            for action, _was_enabled in action_states:
                action.setEnabled(False)
            yield
        finally:
            for action, was_enabled in action_states:
                action.setEnabled(was_enabled)
            if suspended:
                manager.resume()

    def _set_global_shortcut(self, shortcut):
        """Apply and persist a global shortcut as one transaction."""
        from torproxy.hotkeys import parse_hotkey

        normalized = parse_hotkey(shortcut).text
        previous = str(CONFIG["global_shortcut"])
        if normalized == previous:
            return normalized

        # Register first. Native Windows registration is synchronous for edits,
        # so a conflicting key combination can be rejected before config changes.
        self._ensure_hotkey_manager()
        self.hotkey_manager.update_shortcut("window_visibility", normalized)
        try:
            CONFIG["global_shortcut"] = normalized
        except Exception:
            try:
                self.hotkey_manager.update_shortcut("window_visibility", previous)
            except Exception:
                logger.exception("Failed to roll back the previous global shortcut.")
            raise

        shortcuts_page = getattr(self, "shortcutsWidget", None)
        if shortcuts_page is not None:
            shortcuts_page.update_global_shortcut(normalized)
        logger.info("Global show/hide shortcut changed to %s.", normalized)
        self.proxyWidget.logs_widget.update_log(
            "Global show/hide shortcut changed to {}.".format(normalized), level="success"
        )
        return normalized

    def _on_hotkey_error(self, message):
        """Surface native registration conflicts in Event Log and the tray."""
        logger.warning("Global shortcut issue: %s", message)
        try:
            self.proxyWidget.logs_widget.update_log(
                "Global shortcut: {}".format(message), level="warning"
            )
        except Exception:
            logger.debug("Could not append hotkey warning to Event Log.", exc_info=True)
        try:
            language = CONFIG.get("language", "en")
            self.tray_icon.showMessage(
                translate_text("Global shortcut", language),
                translate_text(message, language),
                QSystemTrayIcon.MessageIcon.Warning,
                4500,
            )
        except Exception:
            logger.debug("Could not show global-hotkey tray notification.", exc_info=True)

    def show_tray(self):
        self.hide()
        # # shold use show becuase tray will delete after system locked in this case windows
        # self.tray_icon.show()
        
    
    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Context:
            self._show_tray_context_menu()
        elif reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._toggle_visibility()

    def show_window(self, reason):
        # Retain the old signal-handler name for integrations and tests.
        self._on_tray_activated(reason)

    def _set_tray_system_proxy_mode(self, mode):
        """Route manual tray actions through Home; automatic mode owns the OS setting."""
        if bool(CONFIG.get("system_proxy_auto", True)):
            self._sync_tray_system_proxy_actions()
            return
        combo = getattr(getattr(self, "proxyWidget", None), "system_proxy_mode", None)
        if combo is None:
            logger.warning("System proxy tray action is unavailable because the Home policy control is missing.")
            return

        index = combo.findData(mode)
        if index < 0:
            logger.warning("Unknown system proxy mode selected from the tray: %r", mode)
            self._sync_tray_system_proxy_actions()
            return

        if combo.currentIndex() == index:
            # Re-selecting the current tray option is also a useful explicit retry,
            # for example after Tor finishes connecting or an OS action previously failed.
            self.proxyWidget._on_system_proxy_mode_changed(index)
        else:
            # The currentIndexChanged signal invokes the authoritative existing handler.
            combo.setCurrentIndex(index)
        self._sync_tray_system_proxy_actions()

    def _sync_tray_system_proxy_actions(self, *_args):
        """Keep the right-aligned tray checkmark in sync with Home's policy."""
        rows = getattr(self, "tray_system_proxy_mode_rows", {})
        current_mode = CONFIG.get("system_proxy_mode", "unchanged")
        automatic = bool(CONFIG.get("system_proxy_auto", True))
        for mode, row in rows.items():
            # Keep the check column reserved so labels never shift on selection.
            row["button"].setEnabled(not automatic)
            action = self.tray_system_proxy_mode_actions.get(mode)
            if action is not None:
                action.setEnabled(not automatic)
            check = row["check"]
            check.setText("✓" if mode == current_mode else "")
            check.setAccessibleName(
                "Selected system proxy policy" if mode == current_mode else ""
            )

    def _show_tray_context_menu(self):
        """Open the app menu just above its tray icon, inside the work area."""
        if not hasattr(self, "tray_menu"):
            return
        hidden = self.isHidden() or self.isMinimized()
        toggle_text = "Show window" if hidden else "Hide window"
        self.tray_toggle_action.setText(toggle_text)
        self.tray_toggle_button.setText(toggle_text)
        self._sync_tray_menu_theme()
        self.tray_menu.ensurePolished()
        self.tray_menu.adjustSize()
        size = self.tray_menu.sizeHint()
        anchor = QCursor.pos()
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        if screen is None:
            self.tray_menu.move(anchor)
            self.tray_menu.show()
            self.tray_menu.raise_()
            self.tray_menu.activateWindow()
            return

        area = screen.availableGeometry()
        x = anchor.x() - size.width() // 2
        y = anchor.y() - size.height() - 12
        # Prefer opening above the icon. Use below only if the work area really
        # has insufficient vertical room, and clamp both positions to the screen.
        if y < area.top():
            y = anchor.y() + 12
        x = min(max(x, area.left()), area.right() - size.width() + 1)
        y = min(max(y, area.top()), area.bottom() - size.height() + 1)
        self.tray_menu.move(QPoint(x, y))
        self.tray_menu.show()
        self.tray_menu.raise_()
        self.tray_menu.activateWindow()
   
    def _createMenuBar(self):
        # Use regular buttons: their icons and labels render consistently on every
        # platform, unlike native menu items whose icon/text style is OS-dependent.
        menu_bar = TopMenuBar(self.main_widget)
        menu_layout = menu_bar.navigation_layout
        self.menu_bar = menu_bar
        self.main_layout.addWidget(menu_bar)

        actions = [
            ("Home", "Home", "Ctrl+H", "fa6s.house", self._show_home, self.stack.indexOf(self.proxyWidget)),
            ("Settings", "Settings", "Ctrl+S", "fa6s.gear", self._show_setting, self.PAGE_SETTINGS),
            (
                "Developer Tor",
                "Host Onion Services with an isolated Tor runtime",
                "Ctrl+Alt+D",
                "fa6s.code",
                self._show_developer_tor,
                self.PAGE_DEVELOPER_TOR,
            ),
            (
                "Custom Tor",
                "Manage independent Tor services and profiles",
                "Ctrl+Alt+T",
                "fa6s.server",
                self._show_custom_tor,
                self.PAGE_CUSTOM_TOR,
            ),
            (
                "Help",
                "Keyboard shortcuts",
                "F1",
                "fa6s.circle-question",
                self._show_help,
                self.PAGE_HELP,
            ),
        ]
        self.page_action_group = QActionGroup(self)
        self.page_action_group.setExclusive(True)
        self.page_actions = []
        self.page_icon_names = []
        self.page_nav_buttons = []
        self.page_nav_page_indices = []
        self.page_action_pages = []
        self.page_nav_group = QButtonGroup(self)
        self.page_nav_group.setExclusive(True)
        icon_color = "#eff1f4" if CONFIG["mode"] == "dark" else "#202832"

        for index, (label, tooltip, shortcut, icon_name, callback, page_index) in enumerate(actions):
            action = QAction(label, self)
            action.setIcon(qta.icon(icon_name, color=icon_color))
            action.setCheckable(True)
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.setToolTip("{} ({})".format(tooltip, shortcut))
            action.triggered.connect(callback)
            self.page_action_group.addAction(action)
            self.addAction(action)
            self.page_actions.append(action)
            self.page_icon_names.append(icon_name)
            self.page_action_pages.append(page_index)

            button = GlassNavigationButton(label, menu_bar)
            button.setObjectName("topNavButton")
            button.setIcon(qta.icon(icon_name, color=icon_color))
            button.setIconSize(QSize(17, 17))
            button.setCheckable(True)
            button.setToolTip("{} ({})".format(tooltip, shortcut))
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.clicked.connect(callback)
            menu_layout.addWidget(button)
            self.page_nav_group.addButton(button, page_index)
            self.page_nav_buttons.append(button)
            self.page_nav_page_indices.append(page_index)
            if label == "Help":
                self.help_action = action
                self.help_nav_button = button

        # Preserve the host-rule keyboard shortcuts without taking up top-level
        # navigation space. Both shortcuts now open the corresponding Settings tab.
        self.block_hosts_shortcut_action = QAction("Blocked Hosts", self)
        self.block_hosts_shortcut_action.setShortcut("Ctrl+B")
        self.block_hosts_shortcut_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.block_hosts_shortcut_action.triggered.connect(self._show_block_host)
        self.addAction(self.block_hosts_shortcut_action)
        self.exclude_hosts_shortcut_action = QAction("Excluded Hosts", self)
        self.exclude_hosts_shortcut_action.setShortcut("Ctrl+E")
        self.exclude_hosts_shortcut_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.exclude_hosts_shortcut_action.triggered.connect(self._show_exclude_host)
        self.addAction(self.exclude_hosts_shortcut_action)

        self.updates_nav_button = UpdatesMenuButton(menu_bar)
        self.updates_nav_button.setObjectName("updatesNavButton")
        set_localized_text(self.updates_nav_button, "Updates")
        self._sync_updates_nav_icon()
        self.updates_nav_button.setIconSize(QSize(17, 17))
        self.updates_nav_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.updates_nav_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.updates_nav_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.updates_nav_button.setCheckable(True)
        self.updates_nav_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.updates_nav_button.setToolTip("Manage Tor bundles and the system tunnel")
        self.updates_menu = QMenu(self.updates_nav_button)
        self.updates_menu.setObjectName("updatesMenu")
        self.updates_menu.setMinimumWidth(268)
        self.updates_menu.setSeparatorsCollapsible(False)

        self.updates_menu_header = QWidget(self.updates_menu)
        self.updates_menu_header.setObjectName("updatesMenuHeader")
        updates_header_layout = QVBoxLayout(self.updates_menu_header)
        updates_header_layout.setContentsMargins(14, 10, 14, 8)
        updates_header_layout.setSpacing(2)
        updates_header_title = QLabel("UPDATES", self.updates_menu_header)
        updates_header_title.setObjectName("updatesMenuEyebrow")
        updates_header_subtitle = QLabel(
            "Manage software components", self.updates_menu_header
        )
        updates_header_subtitle.setObjectName("updatesMenuSubtitle")
        updates_header_layout.addWidget(updates_header_title)
        updates_header_layout.addWidget(updates_header_subtitle)
        self.updates_menu_header_action = QWidgetAction(self.updates_menu)
        self.updates_menu_header_action.setDefaultWidget(self.updates_menu_header)
        self.updates_menu.addAction(self.updates_menu_header_action)
        self.updates_menu.addSeparator()

        self.bundles_update_action = self.updates_menu.addAction(
            qta.icon("fa6s.boxes-stacked", color=icon_color), "Bundles"
        )
        self.bundles_update_action.setToolTip("Download and manage Tor Expert Bundles")
        self.bundles_update_action.triggered.connect(self._show_updater)
        self.bundles_update_action.setShortcut("Ctrl+U")
        self.bundles_update_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.addAction(self.bundles_update_action)
        self.tunnel_update_action = self.updates_menu.addAction(
            qta.icon("fa6s.network-wired", color=icon_color), "Tunnel"
        )
        self.tunnel_update_action.setToolTip("Install and manage the system tunnel engine")
        self.tunnel_update_action.triggered.connect(self._show_tunnel_page)
        self.updates_nav_button.setMenu(self.updates_menu)
        self.updates_menu.aboutToShow.connect(self._on_updates_menu_about_to_show)
        self.updates_menu.aboutToHide.connect(self._on_updates_menu_about_to_hide)
        menu_layout.addWidget(self.updates_nav_button)

        self.exit_action = QAction("Exit", self)
        self.exit_action.setIcon(qta.icon("fa6s.right-from-bracket", color=icon_color))
        self.exit_action.setShortcut("Ctrl+Q")
        self.exit_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.exit_action.setToolTip("Exit TorProxy")
        self.exit_action.triggered.connect(self.ask_close)
        self.addAction(self.exit_action)

        self.exit_nav_button = HoverIconButton(
            "Exit", "fa6s.right-from-bracket", icon_color, menu_bar
        )
        self.exit_nav_button.setObjectName("topNavExitButton")
        self.exit_nav_button.setIconSize(QSize(17, 17))
        self.exit_nav_button.setToolTip("Exit TorProxy (Ctrl+Q)")
        self.exit_nav_button.setAccessibleName("Exit TorProxy")
        self.exit_nav_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.exit_nav_button.clicked.connect(self.ask_close)

        self.global_state = TopStatusButton(menu_bar)
        self.global_state.setProperty("torState", "initializing")
        self.global_state.setToolTip("Open the Home Event Log when Tor reports a failure.")
        self.global_state.clicked.connect(self._open_event_log)
        self.global_state.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._notification_entries = []
        self.notifications_menu = QMenu(self)
        self.notifications_menu.setObjectName("notificationsMenu")
        self.notifications_menu.setMinimumWidth(344)
        self.notifications_menu.setSeparatorsCollapsible(False)

        self.notifications_menu_header = QWidget(self.notifications_menu)
        self.notifications_menu_header.setObjectName("notificationsMenuHeader")
        notifications_header_layout = QHBoxLayout(self.notifications_menu_header)
        notifications_header_layout.setContentsMargins(14, 10, 12, 9)
        notifications_header_layout.setSpacing(8)
        notifications_heading_layout = QVBoxLayout()
        notifications_heading_layout.setContentsMargins(0, 0, 0, 0)
        notifications_heading_layout.setSpacing(1)
        notifications_title = QLabel("Notifications", self.notifications_menu_header)
        notifications_title.setObjectName("notificationsMenuTitle")
        notifications_subtitle = QLabel(
            "Recent activity", self.notifications_menu_header
        )
        notifications_subtitle.setObjectName("notificationsMenuSubtitle")
        notifications_heading_layout.addWidget(notifications_title)
        notifications_heading_layout.addWidget(notifications_subtitle)
        notifications_header_layout.addLayout(notifications_heading_layout)
        notifications_header_layout.addStretch(1)
        self.notification_count_label = QLabel("0", self.notifications_menu_header)
        self.notification_count_label.setObjectName("notificationCountBadge")
        self.notification_count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        notifications_header_layout.addWidget(self.notification_count_label)
        self.notification_clear_button = QToolButton(self.notifications_menu_header)
        self.notification_clear_button.setObjectName("notificationClearButton")
        self.notification_clear_button.setText("Clear all")
        self.notification_clear_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.notification_clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notification_clear_button.clicked.connect(self._clear_notifications)
        notifications_header_layout.addWidget(self.notification_clear_button)
        self.notifications_menu_header_action = QWidgetAction(self)
        self.notifications_menu_header_action.setDefaultWidget(
            self.notifications_menu_header
        )
        self.notifications_menu.addAction(self.notifications_menu_header_action)
        self.notifications_menu.addSeparator()
        self._notification_menu_actions = []
        self.notification_btn = TopNotificationButton(self)
        self.notification_btn.setObjectName("notificationButton")
        self.notification_btn.setToolTip("Notifications")
        self.notification_btn.setAccessibleName(translate_text("Notifications"))
        self.notification_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.notification_btn.clicked.connect(self._show_notifications)

        self.toggle_btn = _ReleaseSafeButton(self)
        self.toggle_btn.setObjectName("themeToggle")
        self.toggle_btn.setToolTip("Toggle light/dark appearance")
        self.toggle_btn.setFixedSize(34, 34)
        self.toggle_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toggle_btn.clicked.connect(self._toggle_theme)

        corner = GlassIsland(menu_bar)
        initial_panel_palette = desktop_palette(CONFIG.get("mode", "light"))
        corner.set_palette(
            initial_panel_palette.surface,
            initial_panel_palette.header,
            initial_panel_palette.border,
        )
        self.menu_corner_widget = corner
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(8, 5, 8, 5)
        corner_layout.setSpacing(7)
        corner_layout.addWidget(self.global_state, alignment=Qt.AlignmentFlag.AlignVCenter)
        corner_layout.addWidget(self.notification_btn)
        corner_layout.addWidget(self.toggle_btn)
        corner_layout.addWidget(self.exit_nav_button)

        menu_bar.set_corner(
            corner,
            exit_button=self.exit_nav_button,
            status_button=self.global_state,
            notification_button=self.notification_btn,
        )

        # A release outside the island may be delivered to another widget, not
        # to the pressed button. Observe Qt's application event stream so all
        # four controls return to their normal visual state in that case too.
        self._home_island_mouse_guard = _HomeIslandMouseReleaseGuard(self)
        self._home_island_mouse_guard.set_buttons((
            self.exit_nav_button,
            self.notification_btn,
            self.toggle_btn,
            self.global_state,
        ))
        self._home_island_mouse_guard.set_panel(corner)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._home_island_mouse_guard)

    def _show_notifications(self):
        self.notifications_menu.exec(
            self.notification_btn.mapToGlobal(self.notification_btn.rect().bottomLeft())
        )

    def notify_user(self, title, message, level="info"):
        """Add a persistent, user-openable notification to the top-bar bell."""
        self._notification_entries.append({
            "title": str(title),
            "message": str(message),
            "level": "warning" if level == "warning" else "info",
        })
        self._notification_entries = self._notification_entries[-30:]
        count = len(self._notification_entries)
        self.notification_btn.setCount(count if count < 100 else "99+")
        set_localized_tooltip(self.notification_btn, "{}: {}".format(title, message))
        self._rebuild_notifications_menu()

    def _rebuild_notifications_menu(self, mode=None):
        """Refresh the notification popup while keeping its branded header intact."""
        menu = getattr(self, "notifications_menu", None)
        if menu is None:
            return

        for action in getattr(self, "_notification_menu_actions", []):
            menu.removeAction(action)
            action.deleteLater()
        self._notification_menu_actions = []

        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        muted, accent, warning = p.muted, p.accent, p.warning

        count = len(self._notification_entries)
        self.notification_count_label.setText(str(count if count < 100 else "99+"))
        set_localized_tooltip(self.notification_count_label, "{} stored notification{}".format(count, "" if count == 1 else "s"))
        self.notification_clear_button.setEnabled(count > 0)
        self.notification_clear_button.setVisible(count > 0)

        if not count:
            empty_action = menu.addAction(
                qta.icon("fa6s.inbox", color=muted), "You're all caught up"
            )
            empty_action.setEnabled(False)
            set_localized_tooltip(empty_action, "New TorProxy activity will appear here.")
            self._notification_menu_actions.append(empty_action)
            return

        for index, notice in enumerate(reversed(self._notification_entries)):
            is_warning = notice["level"] == "warning"
            icon = qta.icon(
                "fa6s.triangle-exclamation" if is_warning else "fa6s.circle-info",
                color=warning if is_warning else accent,
            )
            action = menu.addAction(icon, notice["title"])
            set_localized_tooltip(action, notice["message"])
            action.setStatusTip(notice["message"])
            action.triggered.connect(
                lambda _checked=False, t=notice["title"], m=notice["message"], lv=notice["level"]:
                    self._show_notice(t, m, lv)
            )
            self._notification_menu_actions.append(action)

            description_widget = QWidget(menu)
            description_widget.setObjectName("notificationDescriptionContainer")
            description_layout = QHBoxLayout(description_widget)
            description_layout.setContentsMargins(38, 0, 14, 8)
            description_layout.setSpacing(0)
            description_label = QLabel(description_widget)
            set_localized_text(description_label, notice["message"])
            description_label.setObjectName("notificationDescription")
            description_label.setWordWrap(True)
            description_label.setMinimumWidth(260)
            description_label.setMaximumWidth(304)
            description_layout.addWidget(description_label)
            description_action = QWidgetAction(self)
            description_action.setDefaultWidget(description_widget)
            menu.addAction(description_action)
            self._notification_menu_actions.append(description_action)

            if index < count - 1:
                separator = menu.addSeparator()
                self._notification_menu_actions.append(separator)

    def _show_notice(self, title, message, level):
        if level == "warning":
            QMessageBox.warning(self, title, message)
        else:
            QMessageBox.information(self, title, message)

    def _clear_notifications(self):
        self._notification_entries.clear()
        self.notification_btn.setCount(0)
        set_localized_tooltip(self.notification_btn, "No new notifications")
        self._rebuild_notifications_menu()

    def _on_updates_menu_about_to_show(self):
        """Point the dropdown chevron upward while the menu is visible."""
        self.updates_nav_button.setMenuIndicatorOpen(True)
        self._sync_updates_nav_icon()

    def _on_updates_menu_about_to_hide(self):
        """Restore the dropdown chevron after the menu closes."""
        self.updates_nav_button.setMenuIndicatorOpen(False)
        self._sync_updates_nav_icon()

    def _sync_updates_nav_icon(self, mode=None):
        """Make the Updates text, cloud icon, and dropdown chevron share one state."""
        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        selected = self.stack.currentWidget() in (
            getattr(self, "updater_window", None),
            getattr(self, "tunnel_window", None),
        )
        self.updates_nav_button.setChecked(selected)
        color = p.accent if selected else p.text
        self.updates_nav_button.setIcon(qta.icon("fa6s.cloud-arrow-down", color=color))
        self.updates_nav_button.setLabelColor(color)
        self.updates_nav_button.setMenuIndicatorColor(color)

    def _apply_shell_styles(self, mode=None, *, apply_home=True):
        mode = mode or CONFIG["mode"]
        dark = mode == "dark"
        p = desktop_palette(mode)
        border, surface, menu_surface = p.border, p.canvas, p.header
        text, accent, hover = p.text, p.accent, p.hover

        def qss_rgba(color: str, alpha: int) -> str:
            red, green, blue, _ = QColor(color).getRgb()
            return f"rgba({red}, {green}, {blue}, {max(0, min(255, int(alpha)))})"

        # Use a true red for destructive and failed states in every theme;
        # the violet palette's shared danger token leans pink in dark mode.
        exit_red = "#D92D20" if not dark else "#F04438"
        ready_surface = qss_rgba(p.success, 28)
        starting_surface = qss_rgba(p.accent, 26)
        stopping_surface = qss_rgba(p.warning, 28)
        failed_surface = qss_rgba(exit_red, 28)
        notification_surface = qss_rgba(p.accent, 22)
        exit_surface = qss_rgba(exit_red, 24)

        island = getattr(self, "menu_corner_widget", None)
        if island is not None:
            island.set_palette(p.surface, p.header, p.border)

        def tinted(color: str, alpha: int) -> QColor:
            value = QColor(color)
            value.setAlpha(max(0, min(255, int(alpha))))
            return value

        glass_colors = (
            tinted(p.surface, 232),
            tinted(p.header, 224),
            tinted(p.hover, 232),
            tinted(p.selected, 242),
            tinted(p.pressed, 242),
            tinted(p.border, 176),
            tinted(p.accent, 228),
        )
        glass_buttons = list(getattr(self, "page_nav_buttons", ()))
        updates_button = getattr(self, "updates_nav_button", None)
        if updates_button is not None:
            glass_buttons.append(updates_button)
        for nav_button in glass_buttons:
            nav_button.setGlassPalette(*glass_colors)

        # Keep the application-wide QDarkStyle base unchanged at runtime.
        # The compact theme overrides are scoped to this main-window subtree and
        # avoid QApplication.setStyleSheet's full-process repolish.
        root_stylesheet_started = time.perf_counter()
        self.setStyleSheet(desktop_theme_overrides(mode) + f"""
            QWidget#topMenuBar {{ background-color: {menu_surface}; }}
            QFrame#menuBarCorner {{
                background: transparent;
                border: none;
                border-radius: 0;
            }}
            QWidget#topMenuBar {{ border: none; border-bottom: 1px solid {border}; }}
            QPushButton#topNavButton, QToolButton#updatesNavButton {{
                min-height: 32px; max-height: 32px;
                padding: 0 8px; margin: 0;
                color: {text};
                background: transparent;
                border: none;
                border-radius: 0;
                font-size: 9pt; font-weight: 600;
            }}
            QPushButton#topNavButton:checked, QToolButton#updatesNavButton:checked {{
                color: {accent}; font-weight: 700;
            }}
            QPushButton#topNavButton:disabled, QToolButton#updatesNavButton:disabled {{
                color: {p.disabled};
            }}
            /* Reserve a clear lane for the bottom-right dropdown chevron. */
            QToolButton#updatesNavButton {{ padding-left: 16px; padding-right: 30px; }}
            QToolButton#updatesNavButton::menu-indicator {{
                image: none;
                width: 12px;
                height: 12px;
                subcontrol-origin: padding;
                subcontrol-position: bottom right;
            }}
            QPushButton#topNavExitButton {{
                min-height: 32px; padding: 0 9px; margin: 0 1px;
                border: none; border-radius: 16px;
                color: {exit_red}; background: {exit_surface};
                font-size: 9pt; font-weight: 700;
            }}
            QWidget#menuBarCorner QPushButton#topNavExitButton {{
                border: none; border-radius: 16px; padding: 0 11px;
                color: {exit_red}; background: {exit_surface};
            }}
            QWidget#menuBarCorner QPushButton#topNavExitButton[compact="true"] {{
                min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
                border-radius: 17px; padding: 0;
            }}
            QPushButton#topNavExitButton:hover,
            QWidget#menuBarCorner QPushButton#topNavExitButton:hover,
            QPushButton#topNavExitButton:pressed,
            QWidget#menuBarCorner QPushButton#topNavExitButton:pressed {{
                color: #ffffff; background: {exit_red}; border: none;
            }}
            QPushButton#topNavExitButton:focus,
            QWidget#menuBarCorner QPushButton#topNavExitButton:focus {{
                background: {qss_rgba(accent, 48)};
                border: none;
            }}
            QWidget#menuBarCorner QLabel {{
                background: transparent; color: {text}; border: none; padding: 0 4px;
            }}
            QWidget#menuBarCorner QPushButton#globalState {{
                min-height: 28px;
                background: {p.field}; color: {p.muted};
                border: none; border-radius: 14px;
                padding: 0 11px; margin: 0;
                font-size: 9pt; font-weight: 700;
            }}
            QWidget#menuBarCorner QPushButton#globalState[compact="true"] {{
                min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
                border-radius: 17px; padding: 0;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="ready"] {{
                background: {ready_surface}; color: {p.success};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="bootstrapping"],
            QWidget#menuBarCorner QPushButton#globalState[torState="starting"] {{
                background: {starting_surface}; color: {p.accent};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="stopping"] {{
                background: {stopping_surface}; color: {p.warning};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="failed"] {{
                background: {failed_surface}; color: {exit_red};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="ready"]:hover {{
                background: {qss_rgba(p.success, 46)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="bootstrapping"]:hover,
            QWidget#menuBarCorner QPushButton#globalState[torState="starting"]:hover {{
                background: {qss_rgba(p.accent, 42)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="stopping"]:hover {{
                background: {qss_rgba(p.warning, 44)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="failed"]:hover {{
                background: {qss_rgba(exit_red, 44)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[keyboardFocus="true"] {{
                background: {p.selected};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton {{
                background: transparent; color: {text}; border: none; border-radius: 17px;
            }}
            QWidget#menuBarCorner QPushButton:hover {{ background: {hover}; }}
            QWidget#menuBarCorner QPushButton#notificationButton {{
                min-width: 46px; max-width: 46px; min-height: 34px; max-height: 34px;
                background: {notification_surface}; color: {accent};
                border: none; border-radius: 17px;
                padding: 0 7px; font-size: 9pt; font-weight: 750;
            }}
            QWidget#menuBarCorner QPushButton#themeToggle {{
                min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
                background: {p.field}; color: {accent};
                border: none; border-radius: 17px;
                padding: 0;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton:hover,
            QWidget#menuBarCorner QPushButton#themeToggle:hover {{
                background: {p.selected}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton:pressed,
            QWidget#menuBarCorner QPushButton#themeToggle:pressed {{
                background: {p.pressed}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton[keyboardFocus="true"],
            QWidget#menuBarCorner QPushButton#themeToggle[keyboardFocus="true"] {{
                border: none;
                background: {p.selected};
            }}
            QWidget#customTitleBar {{ background: {menu_surface}; border-bottom: 1px solid {border}; }}
            QLabel#windowTitle {{ color: {text}; font-size: 13px; font-weight: 700; }}
            QLabel#windowTitleActivity {{
                color: {p.muted}; font-size: 11px; font-weight: 550;
                padding-left: 9px; border-left: 1px solid {border};
            }}
            QWidget#titleBarWindowControls {{ background: transparent; border: none; }}
            QPushButton#titleBarButton, QPushButton#titleBarCloseButton {{
                min-width: 46px; max-width: 46px; min-height: 40px; max-height: 40px;
                background: transparent; border: none; border-radius: 0px;
                padding: 0px; margin: 0px;
            }}
            QPushButton#titleBarButton:hover {{ background: {hover}; }}
            QPushButton#titleBarButton:pressed {{ background: rgba(90, 105, 125, 0.24); }}
            QPushButton#titleBarCloseButton:hover {{ background: #c42b1c; }}
            QPushButton#titleBarCloseButton:pressed {{ background: #a61f16; }}
            QStackedWidget#pageStack {{ border: none; outline: none; background: {surface}; padding: 0; margin: 0; }}
            QMenu {{ background: {menu_surface}; color: {text}; border: 1px solid {border}; padding: 5px; }}
            QMenu::item {{ padding: 7px 20px 7px 10px; border-radius: 5px; }}
            QMenu::item:selected {{ background: {hover}; }}
            QMenu#updatesMenu, QMenu#notificationsMenu {{
                background: {p.surface}; color: {text};
                border: 1px solid {border};
                border-radius: 11px;
                padding: 6px;
                margin: 0;
            }}
            QMenu#updatesMenu::item, QMenu#notificationsMenu::item {{
                color: {text};
                background: transparent;
                padding: 8px 15px 8px 36px;
                margin: 1px 3px;
                min-height: 22px;
                border-radius: 7px;
            }}
            QMenu#updatesMenu::item:selected, QMenu#notificationsMenu::item:selected {{
                color: {text};
                background: {p.selected};
            }}
            QMenu#updatesMenu::item:disabled, QMenu#notificationsMenu::item:disabled {{
                color: {"#94a2b5" if dark else "#7b8798"};
            }}
            QMenu#updatesMenu::separator, QMenu#notificationsMenu::separator {{
                height: 1px;
                background: {border};
                margin: 5px 11px;
            }}
            QWidget#updatesMenuHeader, QWidget#notificationsMenuHeader,
            QWidget#notificationDescriptionContainer {{
                background: transparent;
                border: none;
            }}
            /* Header copy should sit directly on the menu surface, never on its own tile. */
            QLabel#updatesMenuEyebrow, QLabel#updatesMenuSubtitle,
            QLabel#notificationsMenuTitle, QLabel#notificationsMenuSubtitle,
            QLabel#notificationDescription {{
                background: transparent;
                border: none;
            }}
            QLabel#updatesMenuEyebrow {{
                color: {"#94a2b5" if dark else "#7b8798"};
                font-size: 8pt;
                font-weight: 750;
                letter-spacing: 1px;
            }}
            QLabel#updatesMenuSubtitle, QLabel#notificationsMenuSubtitle {{
                color: {"#94a2b5" if dark else "#7b8798"};
                font-size: 8pt;
            }}
            QLabel#notificationsMenuTitle {{
                color: {text};
                font-size: 10pt;
                font-weight: 750;
            }}
            QLabel#notificationCountBadge {{
                color: {accent};
                background: {p.selected}; border: 1px solid {border};
                border-radius: 9px;
                min-width: 22px;
                min-height: 19px;
                padding: 1px 6px;
                font-size: 8pt;
                font-weight: 750;
            }}
            QToolButton#notificationClearButton {{
                color: {accent};
                background: transparent;
                border: none;
                border-radius: 6px;
                padding: 5px 7px;
                font-size: 8pt;
                font-weight: 650;
            }}
            QToolButton#notificationClearButton:hover {{
                background: {"#29384d" if dark else "#edf3fb"};
            }}
            QLabel#notificationDescription {{
                color: {"#94a2b5" if dark else "#7b8798"};
                background: transparent;
                font-size: 8pt;
                padding: 0;
            }}
        """)
        root_stylesheet_ms = (time.perf_counter() - root_stylesheet_started) * 1000.0
        if self.isVisible() and root_stylesheet_ms >= 8.0:
            logger.info("Theme window root stylesheet: %.1f ms.", root_stylesheet_ms)
        icon_color = text
        for index, (action, icon_name) in enumerate(zip(self.page_actions, self.page_icon_names)):
            color = p.accent if action.isChecked() else icon_color
            action.setIcon(qta.icon(icon_name, color=color))
            if index < len(self.page_nav_buttons):
                self.page_nav_buttons[index].setIcon(qta.icon(icon_name, color=color))
        self._sync_updates_nav_icon(mode)
        self.bundles_update_action.setIcon(qta.icon("fa6s.boxes-stacked", color=icon_color))
        self.tunnel_update_action.setIcon(qta.icon("fa6s.network-wired", color=icon_color))
        self.exit_action.setIcon(qta.icon("fa6s.right-from-bracket", color=icon_color))
        self.exit_nav_button.setThemeColors(
            normal_foreground=exit_red,
            normal_background=exit_surface,
            danger_color=exit_red,
            focus_background=qss_rgba(accent, 48),
        )
        self.toggle_btn.setIcon(qta.icon("fa6s.sun" if dark else "fa6s.moon", color=accent))
        self.notification_btn.setIcon(qta.icon("fa6s.bell", color=accent))
        self.notification_btn.setCount(
            len(self._notification_entries) if len(self._notification_entries) < 100 else "99+"
        )
        self.notification_btn.setIconSize(QSize(15, 15))
        self._rebuild_notifications_menu(mode)
        if IS_WINDOWS and hasattr(self, "title_bar"):
            self.title_bar.update_theme(icon_color)
        if apply_home and hasattr(self, "proxyWidget") and hasattr(self.proxyWidget, "_apply_home_theme"):
            self.proxyWidget._apply_home_theme()
        if IS_WINDOWS and self.isVisible():
            # Theme changes must use the same snap/rounding policy as the frame
            # overlay, not the retired border-color-only DWM call.
            self._apply_window_frame_border(force_native=True)

        menu_bar = getattr(self, "menu_bar", None)
        if menu_bar is not None:
            menu_bar.refresh_responsive_layout()

    def _open_event_log(self):
        self._show_home()
        proxy = getattr(self, "proxyWidget", None)
        if proxy is not None and (
            getattr(proxy, "failed", False)
            or getattr(getattr(proxy, "tor", None), "state", "") == "FAILED"
        ):
            if not getattr(proxy, "logs_open", False):
                proxy.show_logs()

    def _on_navigation_changed(self, row):
        # Compatibility hook for integrations which select a page by index.
        self._show_page(row)

    def _show_page(self, index):
        if 0 <= index < self.stack.count():
            page = self._ensure_page_created(index)
            # Apply local page styling only after the lazy page exists and just
            # before it becomes visible. Subsequent visits reuse that instance.
            self._ensure_page_theme(page)
            self.stack.setCurrentIndex(index)
            if hasattr(self, "page_actions"):
                self.page_action_group.setExclusive(False)
                for action, page_index in zip(self.page_actions, self.page_action_pages):
                    action.setChecked(page_index == index)
                self.page_action_group.setExclusive(True)
                if hasattr(self, "updates_nav_button"):
                    updates_pages = {
                        self.PAGE_BUNDLES,
                        self.PAGE_SYSTEM_TUNNEL,
                    }
                    self.updates_nav_button.setChecked(index in updates_pages)
                    self._sync_updates_nav_icon()
            if hasattr(self, "page_nav_buttons"):
                p = desktop_palette(CONFIG["mode"])
                # Updates is a separate menu destination, not one of the regular
                # top-level pages. Temporarily disable exclusivity so the old
                # Home/Settings button can actually become unchecked.
                self.page_nav_group.setExclusive(False)
                try:
                    for page_index, button, icon_name in zip(
                        self.page_nav_page_indices, self.page_nav_buttons, self.page_icon_names
                    ):
                        selected = page_index == index
                        button.setChecked(selected)
                        button.setIcon(qta.icon(icon_name, color=p.accent if selected else p.text))
                finally:
                    self.page_nav_group.setExclusive(True)
            self._update_global_state()

    def _refresh_global_state_button_text(self) -> None:
        """Keep the full localized caption; the chip elides only when painting."""
        button = getattr(self, "global_state", None)
        if button is None:
            return
        status = getattr(self, "_global_state_status", "")
        if not status:
            return
        # This button has a dedicated renderer because it combines dynamic
        # state, Persian translation, and width-based elision. Never run it
        # through set_localized_text: the generic Paint translator would restore
        # its unelided value and compete with this renderer.
        manager = get_language_manager()
        language = (
            manager.language
            if manager is not None
            else ("fa" if str(CONFIG.get("language", "en")).lower() == "fa" else "en")
        )
        button.set_status_language(language)
        source_text = status
        rendered_text = translate_text(source_text, language)
        accessible_name = translate_text("Tor status: {status}", language).format(status=rendered_text)
        if button.accessibleName() != accessible_name:
            button.setAccessibleName(accessible_name)
        if language == "fa":
            rendered_text = "\u2067" + rendered_text + "\u2069"
        if button.text() != rendered_text:
            button.setText(rendered_text)

    def _set_global_state_display(self, status: str, state_key: str) -> None:
        """Update the top-bar status chip and repolish it only when state changes."""
        button = getattr(self, "global_state", None)
        if button is None:
            return
        self._global_state_status = str(status)
        self._refresh_global_state_button_text()
        if getattr(self, "_global_state_key", None) != state_key:
            self._global_state_key = state_key
            button.setProperty("torState", state_key)
            button.style().unpolish(button)
            button.style().polish(button)
        button.set_status_state(state_key)
        button.update()

    def _update_global_state(self):
        proxy_widget = getattr(self, "proxyWidget", None)
        if proxy_widget is None:
            self._set_global_state_display(TopStatusButton.CAPTIONS["initializing"], "initializing")
            return
        self._sample_traffic_session()
        refresh_tunnel = getattr(proxy_widget, "_update_tunnel_hint", None)
        if callable(refresh_tunnel):
            refresh_tunnel()
        tor = getattr(proxy_widget, "tor", None)
        if tor is not None and not getattr(tor, "path_set", False):
            # The notification bell carries actionable setup warnings; keep the
            # persistent top-bar status short and visually unobtrusive.
            state_key = "stopped"
        elif getattr(proxy_widget, "failed", False) or getattr(tor, "state", "") == "FAILED":
            state_key = "failed"
        elif getattr(tor, "state", "") == "STOPPING" or getattr(proxy_widget, "_stopping", False):
            state_key = "stopping"
        elif getattr(tor, "state", "") == "STARTING":
            state_key = "starting"
        elif getattr(tor, "state", "") in {"BOOTSTRAPPING", "CONNECTING"}:
            state_key = "bootstrapping"
        elif getattr(proxy_widget, "connected", False):
            state_key = "ready"
        elif getattr(proxy_widget, "running", False):
            state_key = "bootstrapping"
        else:
            state_key = "stopped"
        status = TopStatusButton.CAPTIONS[state_key]
        self._set_global_state_display(status, state_key)
        last_error = str(getattr(tor, "last_error", None) or "").strip()
        setup_hint = (
            "No Tor bundle is configured. Open Bundles or review the notification bell. "
            if tor is not None and not getattr(tor, "path_set", False) else ""
        )
        status_explanation = (
            "State is derived from TorRunner lifecycle and bootstrap/control-port checks. "
            "A running local HTTP proxy alone is not shown as Tor-ready."
        )
        tooltip_source = " ".join(
            part for part in (status, last_error, setup_hint, status_explanation) if part
        )
        set_localized_tooltip(self.global_state, tooltip_source)

    def _prewarm_theme_stylesheets(self):
        """Compatibility hook: warm QSS strings without touching the widget tree."""
        _theme_stylesheet(CONFIG.get("mode", "dark"))
        _theme_stylesheet("light" if CONFIG.get("mode", "dark") == "dark" else "dark")

    def _ensure_page_theme(self, page, mode=None):
        """Apply a page's local theme once, immediately before it becomes visible."""
        if page is None:
            return False
        mode = mode or CONFIG.get("mode", "dark")
        signature = (mode, visual_theme_key())
        if getattr(page, "_torproxy_theme_signature", None) == signature:
            return False

        apply_theme = getattr(page, "_apply_local_styles", None)
        if not callable(apply_theme):
            apply_theme = getattr(page, "apply_theme", None)
        if not callable(apply_theme):
            return False

        apply_theme(mode)
        page._torproxy_theme_signature = signature
        return True

    def _ensure_visible_theme_pages(self):
        """Catch up pages after the app is restored from the system tray."""
        for page in (
            getattr(self, "updater_window", None),
            getattr(self, "tunnel_window", None),
            getattr(self, "settingWidget", None),
            getattr(self, "block_host_window", None),
            getattr(self, "exclude_host_window", None),
            getattr(self, "shortcutsWidget", None),
            getattr(self, "statisticsWidget", None),
            getattr(self, "customTorWidget", None),
            getattr(self, "developerTorWidget", None),
        ):
            if page is not None and page.isVisible():
                self._ensure_page_theme(page)

    def _apply_local_theme_styles(self, mode, *, visible_only=False):
        """Update visible pages now; hidden pages are themed as they are opened."""
        pages = (
            getattr(self, "updater_window", None),
            getattr(self, "tunnel_window", None),
            getattr(self, "settingWidget", None),
            getattr(self, "block_host_window", None),
            getattr(self, "exclude_host_window", None),
            getattr(self, "shortcutsWidget", None),
            getattr(self, "statisticsWidget", None),
            getattr(self, "customTorWidget", None),
            getattr(self, "developerTorWidget", None),
        )
        for page in pages:
            if page is None or (visible_only and not page.isVisible()):
                continue
            started = time.perf_counter()
            self._ensure_page_theme(page, mode)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if visible_only and elapsed_ms >= 8.0:
                name = page.objectName() or type(page).__name__
                logger.info("Theme page styling: %s took %.1f ms.", name, elapsed_ms)

        self._apply_shell_styles(mode)
        if hasattr(self, "window_system_menu"):
            self._sync_window_system_menu_theme(mode)
        if hasattr(self, "tray_menu"):
            self._sync_tray_menu_theme(mode)

    def _apply_local_theme_styles_async(
        self, mode, *, generation: int, on_complete=None
    ) -> None:
        """Theme visible pages one event-loop turn at a time.

        Synchronous repolishing of every visible page in one callback starves
        QVariantAnimation and the Connect pulse timer. Applying one page per
        turn keeps the UI responsive while the 300 ms transition is running.
        """
        pages = (
            getattr(self, "updater_window", None),
            getattr(self, "tunnel_window", None),
            getattr(self, "settingWidget", None),
            getattr(self, "block_host_window", None),
            getattr(self, "exclude_host_window", None),
            getattr(self, "shortcutsWidget", None),
            getattr(self, "statisticsWidget", None),
            getattr(self, "customTorWidget", None),
            getattr(self, "developerTorWidget", None),
        )
        started_at = time.perf_counter()

        def apply_next(index: int) -> None:
            if generation != getattr(self, "_theme_change_generation", None):
                return

            if index < len(pages):
                page = pages[index]
                if page is not None and page.isVisible():
                    page_started = time.perf_counter()
                    try:
                        self._ensure_page_theme(page, mode)
                    except Exception:
                        name = page.objectName() or type(page).__name__
                        logger.exception("Could not update theme for visible page %s.", name)
                    else:
                        elapsed_ms = (time.perf_counter() - page_started) * 1000.0
                        if elapsed_ms >= 8.0:
                            name = page.objectName() or type(page).__name__
                            logger.info(
                                "Theme page styling: %s took %.1f ms.",
                                name,
                                elapsed_ms,
                            )
                QTimer.singleShot(0, lambda next_index=index + 1: apply_next(next_index))
                return

            if generation != getattr(self, "_theme_change_generation", None):
                return

            # Home owns the animated Connect control. Update it in its own event
            # loop turn before the top navigation stylesheet is repolished.
            proxy_widget = getattr(self, "proxyWidget", None)
            apply_home = getattr(proxy_widget, "_apply_home_theme", None)
            if callable(apply_home):
                home_started = time.perf_counter()
                try:
                    apply_home()
                except Exception:
                    logger.exception("Could not update the Home page theme.")
                else:
                    home_ms = (time.perf_counter() - home_started) * 1000.0
                    if home_ms >= 8.0:
                        logger.info("Theme Home styling took %.1f ms.", home_ms)

            def finish_shell() -> None:
                if generation != getattr(self, "_theme_change_generation", None):
                    return
                shell_started = time.perf_counter()
                self._apply_shell_styles(mode, apply_home=False)
                if hasattr(self, "window_system_menu"):
                    self._sync_window_system_menu_theme(mode)
                if hasattr(self, "tray_menu"):
                    self._sync_tray_menu_theme(mode)
                shell_ms = (time.perf_counter() - shell_started) * 1000.0
                if shell_ms >= 8.0:
                    logger.info("Theme shell styling took %.1f ms.", shell_ms)

                total_ms = (time.perf_counter() - started_at) * 1000.0
                logger.info(
                    "Theme page/style sequence completed in %.1f ms.",
                    total_ms,
                )
                if callable(on_complete):
                    on_complete()

            QTimer.singleShot(0, finish_shell)

        QTimer.singleShot(0, lambda: apply_next(0))

    def _sync_tray_menu_theme(self, mode=None):
        """Apply the current app theme to the floating system-tray menu."""
        menu = getattr(self, "tray_menu", None)
        if menu is None:
            return

        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        surface, border, text, muted = p.surface, p.border, p.text, p.muted
        hover, divider, danger = p.hover, p.border, p.danger

        # The root surface is painted by TrayPopupFrame; styling its background
        # here would leave transparent pixels in the frameless native popup.
        menu.set_surface_colors(surface, border)
        menu.setStyleSheet(f"""
            QFrame#trayContextMenu {{
                background: transparent;
                color: {text};
                border: none;
                border-radius: 14px;
                padding: 0;
            }}
            QWidget#trayMenuSection, QWidget#trayPolicyRow {{
                background: transparent;
                border: none;
            }}
            QLabel#trayMenuSectionLabel, QLabel#trayPolicyCheck {{
                background: transparent;
                border: none;
            }}
            QLabel#trayMenuSectionLabel {{
                color: {muted};
                font-size: 8pt;
                font-weight: 700;
            }}
            QLabel#trayPolicyCheck {{
                color: {text};
                font-size: 13pt;
                font-weight: 800;
                padding: 0;
            }}
            QPushButton#trayPopupAction, QPushButton#trayPolicyButton {{
                color: {text};
                background: transparent;
                border: none;
                border-radius: 8px;
                text-align: left;
                padding: 6px 9px;
                margin: 0;
                min-height: 32px;
                font-size: 9pt;
            }}
            QPushButton#trayPopupAction:hover,
            QPushButton#trayPolicyButton:hover {{
                background: {hover};
            }}
            QPushButton#trayPopupAction:pressed,
            QPushButton#trayPolicyButton:pressed {{
                background: {hover};
            }}
            QFrame#trayMenuSeparator {{
                background: {divider};
                border: none;
                max-height: 1px;
            }}
        """)

        icon_color = p.text
        hidden = self.isHidden() or self.isMinimized()
        self.tray_toggle_action.setIcon(
            qta.icon("fa6s.eye" if hidden else "fa6s.eye-slash", color=icon_color)
        )
        self.tray_toggle_button.setIcon(self.tray_toggle_action.icon())
        proxy_icons = {
            "set": "fa6s.link",
            "unchanged": "fa6s.circle-minus",
            "clear": "fa6s.link-slash",
        }
        proxy_icon_colors = {
            "set": p.success,
            "unchanged": p.muted,
            "clear": danger,
        }
        for proxy_mode, row in self.tray_system_proxy_mode_rows.items():
            icon_color = proxy_icon_colors[proxy_mode]
            row["button"].setIcon(
                qta.icon(proxy_icons[proxy_mode], color=icon_color)
            )
            row["check"].setStyleSheet(
                f"QLabel#trayPolicyCheck {{ color: {icon_color}; background: transparent; border: none; }}"
            )
        self.tray_exit_action.setIcon(
            qta.icon("fa6s.right-from-bracket", color=danger)
        )
        self.tray_exit_button.setIcon(self.tray_exit_action.icon())

    def _theme_reveal_origin(self):
        """Choose the pointer position as the reveal origin, with a safe fallback."""
        pointer = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(pointer):
            return pointer
        toggle = getattr(self, "toggle_btn", None)
        if toggle is not None:
            return toggle.mapTo(self, toggle.rect().center())
        return self.rect().center()

    def _cancel_theme_reveal(self):
        overlay = getattr(self, "_theme_reveal", None)
        self._theme_reveal = None
        if overlay is not None:
            overlay.cancel()

    def _finish_theme_reveal(self, overlay):
        if getattr(self, "_theme_reveal", None) is overlay:
            self._theme_reveal = None

    def _set_visual_theme(self, visual_theme):
        return self._set_theme(CONFIG.get("mode", "dark"), visual_theme=visual_theme)

    def _set_theme(self, mode, *, preference=None, visual_theme=None):
        if mode not in {"dark", "light"}:
            return False
        if preference is not None and preference not in {"system", "dark", "light"}:
            return False
        if visual_theme is not None and visual_theme not in VISUAL_THEMES:
            return False

        theme_started = time.perf_counter()
        app = QApplication.instance()
        transition_requested = (
            app is not None
            and self.isVisible()
            and self.width() > 0
            and self.height() > 0
            and (CONFIG.get("mode") != mode or visual_theme not in (None, visual_theme_key()))
        )
        motion_check_started = time.perf_counter()
        motion_allowed = system_animations_enabled() if transition_requested else False
        motion_preference_ms = (time.perf_counter() - motion_check_started) * 1000.0
        should_animate = transition_requested and motion_allowed

        generation = getattr(self, "_theme_change_generation", 0) + 1
        self._theme_change_generation = generation
        snapshot_ms = 0.0
        if should_animate:
            self._cancel_theme_reveal()
            capture_started = time.perf_counter()
            old_snapshot = self.grab()
            snapshot_ms = (time.perf_counter() - capture_started) * 1000.0
            if not old_snapshot.isNull():
                # Show and start the cached old frame first. The expensive theme
                # update is queued to the next event-loop turn, so the transition
                # is already active before QApplication and page styles are repolished.
                proxy_widget = getattr(self, "proxyWidget", None)
                connect_button = getattr(proxy_widget, "connect_btn", None)
                live_widgets = (
                    (connect_button,)
                    if connect_button is not None and connect_button.isVisible()
                    else ()
                )
                overlay = ThemeCrossfade(
                    self,
                    old_snapshot,
                    duration_ms=300,
                    live_widgets=live_widgets,
                )
                overlay.setGeometry(self.rect())
                overlay.finished.connect(
                    lambda current=overlay: self._finish_theme_reveal(current)
                )
                self._theme_reveal = overlay
                overlay.show()
                overlay.raise_()
                # Keep the old frame fully opaque while all visible pages and
                # controls are restyled. Connect is repainted independently by
                # the overlay's live-control timer during this preparation phase.
                overlay.repaint()
                preparation_started_ms = (time.perf_counter() - theme_started) * 1000.0
                QTimer.singleShot(
                    0,
                    lambda selected_mode=mode, selected_preference=preference,
                    selected_visual_theme=visual_theme, selected_generation=generation,
                    selected_start=theme_started, selected_motion_ms=motion_preference_ms,
                    selected_snapshot_ms=snapshot_ms:
                    self._apply_theme_change(
                        selected_mode,
                        preference=selected_preference,
                        visual_theme=selected_visual_theme,
                        generation=selected_generation,
                        theme_started=selected_start,
                        motion_preference_ms=selected_motion_ms,
                        snapshot_ms=selected_snapshot_ms,
                    ),
                )
                logger.info(
                    "Theme transition preparation to %s shown %.1f ms after click "
                    "(motion preference %.1f ms, snapshot %.1f ms).",
                    mode,
                    preparation_started_ms,
                    motion_preference_ms,
                    snapshot_ms,
                )
                return True

        self._cancel_theme_reveal()
        return self._apply_theme_change(
            mode,
            preference=preference,
            visual_theme=visual_theme,
            generation=generation,
            theme_started=theme_started,
            motion_preference_ms=motion_preference_ms,
            snapshot_ms=snapshot_ms,
        )

    def _apply_theme_change(
        self,
        mode,
        *,
        preference=None,
        visual_theme=None,
        generation=None,
        theme_started=None,
        motion_preference_ms=0.0,
        snapshot_ms=0.0,
    ):
        """Apply the theme after the transition overlay is already on screen."""
        if generation != getattr(self, "_theme_change_generation", generation):
            return False

        theme_started = theme_started or time.perf_counter()
        persist_started = time.perf_counter()
        try:
            updates = {}
            if CONFIG.get("mode") != mode:
                updates["mode"] = mode
            if preference is not None:
                updates["theme_preference"] = preference
            if visual_theme is not None:
                updates["visual_theme"] = visual_theme
            if updates:
                CONFIG.update_many(updates)
        except (ValueError, OSError, KeyError):
            logger.exception("Could not persist the selected theme preference.")
            self._cancel_theme_reveal()
            return False
        persist_ms = (time.perf_counter() - persist_started) * 1000.0

        # The large QDarkStyle application stylesheet is intentionally not
        # replaced here. _apply_shell_styles installs the cached, compact color
        # overrides on this window only, avoiding a global widget repolish.
        if hasattr(self, "settingWidget"):
            sync_theme = getattr(self.settingWidget, "set_theme_mode", None)
            if callable(sync_theme):
                sync_theme(mode)

        local_started = time.perf_counter()

        def finish_theme_apply() -> None:
            if generation != getattr(self, "_theme_change_generation", None):
                return
            self._apply_window_frame_border()

            # All visible pages now use the same target palette. Capture that
            # complete state behind the still-opaque old frame, then blend the
            # two full-window images. This avoids background/input colors
            # appearing in separate visual waves as individual QSS rules land.
            overlay = getattr(self, "_theme_reveal", None)
            if overlay is not None:
                overlay.hide()
                new_snapshot = self.grab()
                if overlay.set_new_snapshot(new_snapshot):
                    overlay.show()
                    overlay.raise_()
                    overlay.start()
                    crossfade_started_ms = (
                        time.perf_counter() - theme_started
                    ) * 1000.0
                    logger.info(
                        "Theme cross-fade to %s started %.1f ms after click "
                        "(style preparation %.1f ms, motion preference %.1f ms, "
                        "old snapshot %.1f ms).",
                        mode,
                        crossfade_started_ms,
                        (time.perf_counter() - local_started) * 1000.0,
                        motion_preference_ms,
                        snapshot_ms,
                    )
                else:
                    self._cancel_theme_reveal()

            local_styles_ms = (time.perf_counter() - local_started) * 1000.0
            total_ms = (time.perf_counter() - theme_started) * 1000.0
            logger.info(
                "Theme styling for %s prepared in %.1f ms "
                "(motion preference %.1f, old snapshot %.1f, config %.1f, "
                "visible-page and shell styling %.1f).",
                mode,
                total_ms,
                motion_preference_ms,
                snapshot_ms,
                persist_ms,
                local_styles_ms,
            )

        self._apply_local_theme_styles_async(
            mode,
            generation=generation,
            on_complete=finish_theme_apply,
        )
        return True

    def _set_language(self, language):
        """Persist the UI language and refresh visible controls immediately."""
        if language not in {"en", "fa"}:
            return
        try:
            CONFIG["language"] = language
        except (ValueError, OSError, KeyError):
            logger.exception("Could not persist the selected language.")
            QMessageBox.warning(
                self, "Language", "Could not save the language preference."
            )
            settings = getattr(self, "settingWidget", None)
            if settings is not None and hasattr(settings, "_sync_language_controls"):
                settings._sync_language_controls()
            return

        set_application_language(language)
        self._refresh_activity_status()
        self._refresh_global_state_button_text()
        menu_bar = getattr(self, "menu_bar", None)
        if menu_bar is not None:
            menu_bar.refresh_responsive_layout()
        settings = getattr(self, "settingWidget", None)
        if settings is not None and hasattr(settings, "_sync_language_controls"):
            settings._sync_language_controls()

        # Keep the application shell and every other feature page LTR. Only
        # Settings and Help follow the selected language's reading direction.
        for page in (settings, getattr(self, "shortcutsWidget", None)):
            refresh_direction = getattr(page, "refresh_localized_geometry", None)
            if callable(refresh_direction):
                try:
                    refresh_direction()
                except RuntimeError:
                    logger.debug("Could not refresh a localized page direction.", exc_info=True)

    def _set_theme_preference(self, preference):
        """Apply and persist one of the three supported theme preferences."""
        if preference not in {"system", "light", "dark"}:
            return
        mode = (
            resolve_system_theme(QApplication.instance())
            if preference == "system"
            else preference
        )
        self._set_theme(mode, preference=preference)

    def _on_system_color_scheme_changed(self, _scheme=None):
        """Refresh the UI when the OS changes appearance while System is selected."""
        if CONFIG.get("theme_preference", "system") != "system":
            return
        mode = resolve_system_theme(QApplication.instance())
        if mode != CONFIG.get("mode"):
            self._set_theme(mode)

    def _toggle_theme(self):
        # The title-bar shortcut is an explicit override, not a temporary
        # departure from System mode that would be undone by the next OS event.
        mode = "light" if CONFIG["mode"] == "dark" else "dark"
        self._set_theme(mode, preference=mode)

    def _request_exit(self):
        """Coalesce menu and native Alt+F4 requests into one confirmed exit."""
        if (
            getattr(self, "_exit_request_pending", False)
            or getattr(self, "_exit_request_in_progress", False)
            or getattr(self, "_exit_authorized", False)
            or getattr(self, "_shutdown_in_progress", False)
            or getattr(self, "_shutdown_complete", False)
        ):
            return

        self._exit_request_pending = True
        QTimer.singleShot(0, self._dispatch_exit_request)

    def _dispatch_exit_request(self):
        """Run the potentially modal exit confirmation outside native message handling."""
        self._exit_request_pending = False
        if (
            getattr(self, "_exit_request_in_progress", False)
            or getattr(self, "_exit_authorized", False)
            or getattr(self, "_shutdown_in_progress", False)
            or getattr(self, "_shutdown_complete", False)
        ):
            return

        self._exit_request_in_progress = True
        try:
            self.ask_close()
        finally:
            self._exit_request_in_progress = False

    def ask_close(self):
        """Perform a deliberate application exit from either Exit command."""
        if bool(CONFIG["confirm_exit"]):
            dialog = ExitConfirmDialog(self if self.isVisible() else None)
            dialog.exec()
            if dialog.dont_ask_checkbox.isChecked():
                try:
                    CONFIG["confirm_exit"] = False
                except (ValueError, OSError, KeyError):
                    logger.exception("Could not persist the do-not-ask-again preference.")
                if hasattr(self, "settingWidget"):
                    checkbox = getattr(self.settingWidget, "chk_confirm_exit", None)
                    if checkbox is not None:
                        checkbox.blockSignals(True)
                        checkbox.setChecked(bool(CONFIG["confirm_exit"]))
                        checkbox.blockSignals(False)
            if dialog.choice != QMessageBox.Yes:
                return
        self._exit_authorized = True
        self.close()
            
    
    def _show_help(self):
        self._show_page(self.PAGE_HELP)

    def _show_statistics(self):
        self._show_page(self.PAGE_STATISTICS)

    def _show_custom_tor(self):
        self._show_page(self.PAGE_CUSTOM_TOR)

    def _show_developer_tor(self):
        self._show_page(self.PAGE_DEVELOPER_TOR)

    def _show_home(self):
        self._show_page(self.PAGE_HOME)

    def _show_settings_subpage(
        self, page_index: int, focus_widget_name: str | None = None
    ) -> None:
        """Open a Settings subsection safely, including while its page is loading."""
        self._pending_settings_navigation = (
            int(page_index),
            str(focus_widget_name) if focus_widget_name else None,
        )
        self._show_page(self.PAGE_SETTINGS)
        self._apply_pending_settings_navigation()

    def _apply_pending_settings_navigation(self) -> bool:
        pending = self._pending_settings_navigation
        settings_page = getattr(self, "settingWidget", None)
        if pending is None or settings_page is None:
            return False

        page_index, focus_widget_name = pending
        select_page = getattr(settings_page, "_set_settings_page", None)
        if not callable(select_page):
            return False
        select_page(page_index)

        if focus_widget_name:
            target = getattr(settings_page, focus_widget_name, None)
            if target is not None:
                QTimer.singleShot(
                    0,
                    lambda widget=target: (
                        widget.setFocus(Qt.FocusReason.OtherFocusReason)
                        if widget is not None and widget.isVisible() and widget.isEnabled()
                        else None
                    ),
                )
        self._pending_settings_navigation = None
        return True

    def _show_setting(self):
        self._show_page(self.PAGE_SETTINGS)

    def _show_block_host(self):
        self._show_setting()
        self.settingWidget.show_blocked_hosts()

    def _show_exclude_host(self):
        self._show_setting()
        self.settingWidget.show_excluded_hosts()

    def _show_updater(self):
        self._show_page(self.PAGE_BUNDLES)

    def _show_tunnel_page(self):
        self._show_page(self.PAGE_SYSTEM_TUNNEL)

    def _notify(self, title, message):
        language = CONFIG.get("language", "en")
        self.tray_icon.showMessage(
            translate_text(title, language),
            translate_text(message, language),
            QSystemTrayIcon.Information,
            2000,
        )

    def closeEvent(self, event):
        # Ordinary window closes only hide to the tray. Explicit Exit performs
        # cleanup asynchronously, then closes again when the worker completes.
        if not getattr(self, "_exit_authorized", False):
            event.ignore()
            self.hide_to_tray()
            return

        if getattr(self, "_shutdown_complete", False):
            event.accept()
            return

        event.ignore()
        if self._shutdown_in_progress:
            return

        self._shutdown_in_progress = True
        self._closing = True
        self._pause_deferred_page_loading()
        if hasattr(self, "_state_timer"):
            self._state_timer.stop()
        hotkey_manager = getattr(self, "hotkey_manager", None)
        if hotkey_manager is not None:
            hotkey_manager.stop()
        try:
            self.tray_icon.hide()
        except Exception:
            pass

        if not self.proxyWidget._request_stop_services(final_status="APPLICATION EXIT"):
            self._on_proxy_shutdown_complete(
                False,
                "Application exit could not start asynchronous cleanup. "
                "Resolve the active tunnel operation and try again.",
            )

    def _on_proxy_shutdown_complete(self, success: bool, error: str = "") -> None:
        """Finish or roll back an explicit asynchronous application shutdown."""
        self._shutdown_in_progress = False
        if success:
            self._shutdown_complete = True
            self._exit_authorized = True
            self.close()
            app = QApplication.instance()
            if app is not None:
                app.quit()
            return

        self._closing = False
        self._exit_authorized = False
        self._shutdown_complete = False
        # The exit worker may have stopped Developer Tor successfully before
        # another child (for example the system tunnel) failed. Re-open the
        # Developer Tor lifecycle when the application exit is rolled back.
        onion_manager = getattr(self.proxyWidget, "onion_hosting_manager", None)
        resume_runtime = getattr(onion_manager, "resume_after_cancelled_shutdown", None)
        if callable(resume_runtime):
            try:
                resume_runtime()
            except Exception:
                logger.exception("Could not resume Developer Tor after the application exit was cancelled.")
        try:
            self.tray_icon.show()
        except Exception:
            pass
        if hasattr(self, "_state_timer"):
            self._state_timer.start()
        self._start_hotkey_manager_async()
        QMessageBox.warning(
            self,
            "Could not exit TorProxy",
            str(error or "Cleanup failed; the app remains open for network-state inspection."),
        )
