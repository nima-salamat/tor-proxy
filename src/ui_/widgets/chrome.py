"""Reusable top-bar surfaces, notification/status controls and release-safe buttons."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import qtawesome as qta
from PySide6.QtCore import (
    QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, QTimer, Qt,
)
from PySide6.QtGui import (
    QColor, QCursor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QPushButton, QSizePolicy, QStyle,
    QStyleOptionButton, QStylePainter, QToolButton, QWidget,
)

from config import IS_WINDOWS
from ui_.window.theme import system_animations_enabled_for_status
from ui_.window.i18n import translate_text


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


class TopNotificationButton(QToolButton):
    """Release-safe notification menu button with compact count presentation."""

    _FULL_WIDTH = 46
    _COMPACT_SIZE = 34
    _HEIGHT = 34
    _RESET_PRESS_EVENTS = frozenset({
        QEvent.Type.Hide,
        QEvent.Type.EnabledChange,
    })

    def __init__(self, parent=None):
        super().__init__(parent)
        self._compact = False
        self._count_text = "0"
        self._keyboard_focus = False
        self.setProperty("keyboardFocus", False)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setCheckable(True)
        self.setFixedSize(self._FULL_WIDTH, self._HEIGHT)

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
            self.setDown(False)
            self.update()
        return result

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
        self.setProperty("compact", compact)
        size = self._COMPACT_SIZE if compact else self._FULL_WIDTH
        self.setFixedSize(size, self._HEIGHT)
        self.setText("" if compact else self._count_text)
        self.style().unpolish(self)
        self.style().polish(self)
        self.updateGeometry()
        self.update()


class TopMenuBar(QWidget):
    """Keep the navigation and right-hand island responsive during live resizing."""

    _NORMAL_GAP = 3
    _HYSTERESIS = 18
    # Compact each optional control before navigation captions can be squeezed.
    # The margin also absorbs Qt layout rounding and small font/style variations.
    _COMPACT_EARLY_MARGIN = 28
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

        self._resize_parent = parent
        self._parent_resize_update_pending = False
        if parent is not None:
            parent.installEventFilter(self)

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
        self._responsive_resize_timer.setInterval(0)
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
        """Measure selected items expanded and inactive items at their fixed width.

        Hover is visual-only, so it must never reserve width or compact the
        trailing controls in the right-hand island.
        """
        widths = []
        for widget in self._navigation_widgets():
            compact_width_hint = getattr(widget, "navigation_compact_width", None)
            expanded_width_hint = getattr(widget, "navigation_expanded_width", None)
            if callable(compact_width_hint) and callable(expanded_width_hint):
                ordinary_width = max(
                    int(compact_width_hint()),
                    widget.minimumSizeHint().width(),
                    widget.minimumWidth(),
                )
                is_selected = (
                    callable(getattr(widget, "isChecked", None))
                    and widget.isChecked()
                )
                width = ordinary_width
                if is_selected:
                    width = max(ordinary_width, int(expanded_width_hint()))
                widths.append(width)
            else:
                widths.append(
                    max(
                        widget.sizeHint().width(),
                        widget.minimumSizeHint().width(),
                        widget.minimumWidth(),
                    )
                )
        return sum(widths)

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
            if widget is self._notification_button:
                width = 34 if stage >= 1 else widget.fullWidthHint()
            elif widget is self._exit_button:
                width = 34 if stage >= 2 else widget.fullWidthHint()
            elif widget is self._status_button:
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

    def eventFilter(self, watched, event):
        if (
            watched is self._resize_parent
            and event.type() == QEvent.Type.Resize
            and self._corner is not None
            and not self._parent_resize_update_pending
        ):
            self._parent_resize_update_pending = True
            QTimer.singleShot(0, self._apply_after_parent_resize)
        return super().eventFilter(watched, event)

    def _apply_after_parent_resize(self):
        """Reflow after the central widget's layout has resized the menu bar."""
        self._parent_resize_update_pending = False
        self._layout_update_pending = False
        self._apply_responsive_layout()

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
            # Shrink in the requested priority order: notifications, Exit,
            # then status. The stage thresholds below restore them in reverse.
            if self._notification_button is not None:
                self._notification_button.setCompact(stage >= 1)
            if self._exit_button is not None:
                self._exit_button.setCompact(stage >= 2)
            if self._status_button is not None:
                self._status_button.setCompact(stage >= 3)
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
            notification_compact_required = self._required_content_width(1)
            exit_compact_required = self._required_content_width(2)
            status_compact_required = self._required_content_width(3)
            early_margin = self._COMPACT_EARLY_MARGIN
            stage = self._compact_stage

            # 0 = full captions, 1 = notifications compact,
            # 2 = notifications + Exit compact, 3 = all three compact.
            # Each control yields its width before the current layout can
            # squeeze navigation captions. Widening restores controls in the
            # exact reverse order: status, Exit, then notifications.
            for _ in range(6):
                if stage == 0 and available < full_required + early_margin:
                    stage = 1
                    continue
                if stage == 1:
                    if available < notification_compact_required + early_margin:
                        stage = 2
                        continue
                    if available >= full_required + early_margin + self._HYSTERESIS:
                        stage = 0
                        continue
                if stage == 2:
                    if available < exit_compact_required + early_margin:
                        stage = 3
                        continue
                    if available >= notification_compact_required + early_margin + self._HYSTERESIS:
                        stage = 1
                        continue
                if stage == 3 and available >= exit_compact_required + early_margin + self._HYSTERESIS:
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
        """Switch the status glyph and keep its spinner synchronized on every tick."""
        state_key = str(state_key or "initializing")
        changed = state_key != self._status_state
        if changed:
            self._status_state = state_key
        # Re-evaluate even when the lifecycle state is unchanged: the cached
        # desktop motion preference may have become available since last tick.
        self._sync_spinner_animation()
        if changed:
            self.update()

    def _sync_spinner_animation(self) -> None:
        should_animate = (
            self._status_state in self._SPINNER_STATES
            and self.isVisible()
            and system_animations_enabled_for_status()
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
