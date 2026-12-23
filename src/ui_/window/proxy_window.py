from __future__ import annotations

from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QToolButton,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFrame,
    QPushButton,
    QComboBox,
    QSizePolicy,
    QBoxLayout,
)


from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPainter, QPen

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QObject,
    QEvent,
    Property,
    QPropertyAnimation,
    QThreadPool,
    QTimer,
    QSize,
    QPoint,
    QRect,
    QRectF,
    Qt,
    Signal,
    Slot,
)
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from ui_.window.design import desktop_palette, desktop_theme_overrides, visual_theme_key
from ui_.window.lazy_log_window import LazyLogWindow
from ui_.btn.pulse_button import PulseButton, PulseButtonHost
from ui_.worker.worker import Worker
from ui_.worker.utils import Data
from ui_.widgets.button_spinner import ButtonIconSpinner
from config import CONFIG
from ui_.window.dialogs import QMessageBox
from ui_.window.i18n import set_localized_text, set_localized_tooltip, translate_text
import ipaddress
import json
import logging
import socket
import threading
import time
from queue import Empty, SimpleQueue
import qtawesome as qta

logger = logging.getLogger(__name__)


class CoreStartupProgress(QObject):
    """Thread-safe progress relay from the dedicated startup worker to Home."""

    changed = Signal(str)


def _hysteretic_below(
    value: int, threshold: int, previous: bool | None, margin: int = 18
) -> bool:
    """Apply a dead band around a responsive breakpoint to prevent resize chatter."""
    if previous is None:
        return int(value) < int(threshold)
    boundary = int(threshold) + int(margin) if previous else int(threshold) - int(margin)
    return int(value) < boundary


def _monthly_traffic_bytes(history_store, now: datetime | None = None) -> int:
    """Return traffic recorded from local calendar-month start through now."""
    current = now if now is not None else datetime.now()
    month_start = current.replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    buckets = history_store.load_buckets(
        int(month_start.timestamp()),
        int(current.timestamp()) + 1,
        bucket_count=1,
    )
    total = 0
    for bucket in buckets:
        try:
            total += max(0, int(bucket.get("total_bytes", 0) or 0))
        except (AttributeError, TypeError, ValueError, OverflowError):
            continue
    return total


def _configured_listener_port(key: str) -> int:
    """Return a safe display-only port value without probing sockets or disk."""
    try:
        value = int(CONFIG.get(key, 0) or 0)
    except (TypeError, ValueError, OverflowError):
        return 0
    return value if 1 <= value <= 65535 else 0


def _system_proxy_auto_hint_stylesheet(palette) -> str:
    """Style the popup message without applying any stylesheet to its window."""
    return (
        f"color: {palette.text}; background: transparent; border: none; "
        "font-size: 11px; font-weight: 650;"
    )


class SystemProxyAutoHintPopup(QFrame):
    """Frameless in-window overlay that paints a single rounded surface."""

    visibility_changed = Signal(bool)
    dismiss_requested = Signal()

    def __init__(self, parent=None, toggle_target=None):
        # This is deliberately a normal child widget in the main window, not
        # Qt.Popup or Qt.Tool. A native transient window can be deactivated by
        # the window manager during a click on its owner, then reopened by that
        # same click as it reaches the ComboBox.
        super().__init__(parent)
        self._toggle_target = toggle_target
        self.setObjectName("systemProxyAutomaticHintPopup")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setLineWidth(0)
        self.setMidLineWidth(0)
        self._surface_color = QColor("#ffffff")
        self._border_color = QColor("#dcd7e3")
        self._event_filter_installed = False

    def set_palette(self, palette) -> None:
        self._surface_color = QColor(palette.surface)
        self._border_color = QColor(palette.border)
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        app = QApplication.instance()
        if app is not None and not self._event_filter_installed:
            app.installEventFilter(self)
            self._event_filter_installed = True
        self.visibility_changed.emit(True)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.visibility_changed.emit(False)

    def eventFilter(self, watched, event) -> bool:
        if not self.isVisible():
            return False
        event_type = event.type()
        if event_type == QEvent.Type.MouseButtonPress:
            # Decide from the actual global click position, not QObject
            # ancestry. Qt may deliver a press to a parent/viewport widget
            # even when the pointer is visually over a child overlay.
            global_pos_getter = getattr(event, "globalPosition", None)
            global_pos = (
                global_pos_getter().toPoint()
                if callable(global_pos_getter)
                else QCursor.pos()
            )
            popup_rect = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
            if popup_rect.contains(global_pos):
                # Any click on the visible popup surface or its child controls
                # belongs to the popup; only controls with their own handlers
                # (such as Settings) may close it.
                return False

            toggle_target = self._toggle_target
            if toggle_target is not None:
                toggle_rect = QRect(
                    toggle_target.mapToGlobal(QPoint(0, 0)),
                    toggle_target.size(),
                )
                if toggle_rect.contains(global_pos):
                    # Consume the System Proxy button press before the
                    # ComboBox can process it and accidentally reopen the hint.
                    self.dismiss_requested.emit()
                    return True

            # Preserve the existing outside-click dismissal behavior.
            self.dismiss_requested.emit()
        elif event_type == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.dismiss_requested.emit()
            return True
        return False

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() > 0 and rect.height() > 0:
            # Draw one continuous, uniform rounded outline on the overlay;
            # there is no separate native window or window-manager shadow.
            painter.setPen(QPen(self._border_color, 1.0))
            painter.setBrush(self._surface_color)
            painter.drawRoundedRect(rect, 9.0, 9.0)
        painter.end()


class SystemProxyDropdownIndicator(QWidget):
    """A theme-aware chevron that rotates with the System Proxy popup state."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("systemProxyDropdownIndicator")
        self.setFixedSize(14, 14)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")
        self._angle = 0.0
        self._target_angle = 0.0
        self._color = QColor("#667386")
        self._animation = QPropertyAnimation(self, b"angle", self)
        self._animation.setDuration(180)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)

    def _get_angle(self) -> float:
        return self._angle

    def _set_angle(self, angle: float) -> None:
        self._angle = float(angle)
        self.update()

    angle = Property(float, _get_angle, _set_angle)

    @property
    def target_angle(self) -> float:
        return self._target_angle

    def set_color(self, color: str) -> None:
        self._color = QColor(color)
        self.update()

    def set_expanded(self, expanded: bool) -> None:
        target = 180.0 if expanded else 0.0
        self._target_angle = target
        if self._animation.state() == QAbstractAnimation.State.Running:
            self._animation.stop()
        if abs(self._angle - target) < 0.01:
            self._set_angle(target)
            return
        self._animation.setStartValue(self._angle)
        self._animation.setEndValue(target)
        self._animation.start()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.translate(self.width() / 2.0, self.height() / 2.0)
        painter.rotate(self._angle)
        painter.setPen(QPen(
            self._color,
            1.7,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        ))
        painter.drawLine(-3, -1, 0, 2)
        painter.drawLine(0, 2, 3, -1)
        painter.end()


def _system_proxy_settings_link_stylesheet(palette) -> str:
    """Keep the Settings shortcut as plain link text, not a nested button surface."""
    return (
        "QPushButton#systemProxySettingsLink, "
        "QPushButton#systemProxySettingsLink:hover, "
        "QPushButton#systemProxySettingsLink:pressed, "
        "QPushButton#systemProxySettingsLink:focus, "
        "QPushButton#systemProxySettingsLink:checked, "
        "QPushButton#systemProxySettingsLink:disabled {"
        "background: transparent; background-color: transparent; "
        "border: 0px; border-radius: 0px; outline: none; "
        "padding: 0px; margin: 0px; min-height: 0px; min-width: 0px; "
        "font-size: 10px; font-weight: 750; text-align: left; "
        "text-decoration: underline;}"
        "QPushButton#systemProxySettingsLink {"
        f"color: {palette.accent}; "
        "}"
        "QPushButton#systemProxySettingsLink:hover {"
        f"color: {palette.text}; "
        "}"
        "QPushButton#systemProxySettingsLink:pressed {"
        f"color: {palette.accent}; "
        "}"
        "QPushButton#systemProxySettingsLink:disabled {"
        f"color: {palette.muted}; "
        "}"
    )


class SystemProxyModeComboBox(QComboBox):
    """System Proxy selector with an animated open/closed chevron indicator."""

    automatic_mode_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # Auto mode is a mouse-toggle, but keep the selector keyboard-accessible.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._popup_open = False
        # The selector must remain keyboard-accessible, but a mouse click on
        # another Home control (or empty Home space) should release its focus.
        # A QApplication filter is needed because many surrounding Home widgets
        # intentionally use NoFocus and therefore cannot take focus themselves.
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._indicator = SystemProxyDropdownIndicator(self)
        self._sync_indicator_geometry()
        self._indicator.raise_()

    @staticmethod
    def _contains_global_point(widget, point) -> bool:
        if widget is None or not widget.isVisible():
            return False
        rect = QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())
        return rect.contains(point)

    def eventFilter(self, watched, event) -> bool:
        if event.type() != QEvent.Type.MouseButtonPress or not self.hasFocus():
            return False

        global_pos_getter = getattr(event, "globalPosition", None)
        global_pos = (
            global_pos_getter().toPoint()
            if callable(global_pos_getter)
            else QCursor.pos()
        )
        if self._contains_global_point(self, global_pos):
            return False

        # Do not steal focus while the user is selecting from the native
        # manual-mode list or interacting with the automatic-mode hint popup.
        view = self.view()
        if view is not None and view.isVisible():
            if self._contains_global_point(view.window(), global_pos):
                return False

        ancestor = self.parentWidget()
        while ancestor is not None:
            hint_popup = getattr(ancestor, "_system_proxy_auto_hint_popup", None)
            if self._contains_global_point(hint_popup, global_pos):
                return False
            ancestor = ancestor.parentWidget()

        # Clear only pointer-retained focus. Keyboard navigation can still
        # focus and operate the selector normally until the next outside click.
        self.clearFocus()
        return False

    @property
    def popup_open(self) -> bool:
        return self._popup_open

    def set_popup_open(self, opened: bool) -> None:
        opened = bool(opened)
        if opened == self._popup_open:
            return
        self._popup_open = opened
        self._indicator.set_expanded(opened)

    def set_indicator_color(self, color: str) -> None:
        self._indicator.set_color(color)

    def _sync_indicator_geometry(self) -> None:
        if not hasattr(self, "_indicator"):
            return
        indicator = self._indicator
        x = 7 if self.layoutDirection() == Qt.LayoutDirection.RightToLeft else self.width() - indicator.width() - 8
        y = max(0, (self.height() - indicator.height()) // 2)
        indicator.move(x, y)
        indicator.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_indicator_geometry()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.LayoutDirectionChange:
            self._sync_indicator_geometry()

    def mousePressEvent(self, event) -> None:
        if bool(CONFIG.get("system_proxy_auto", True)):
            # In Auto mode the control is a toggle, not a native item list.
            # Open it on press. When already open, the popup's application
            # event filter consumes this press and closes it before it reaches
            # this handler, so the same gesture can never reopen the popup on
            # release.
            if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
                # This is a pointer toggle, not a request to move keyboard focus.
                # Tab can still focus the control and activate it through showPopup().
                self.automatic_mode_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if bool(CONFIG.get("system_proxy_auto", True)):
            # Auto toggling is handled exactly once on MouseButtonPress.
            # Accept the matching release without invoking QComboBox's native
            # popup logic, regardless of where the pointer was released.
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def showPopup(self):
        if bool(CONFIG.get("system_proxy_auto", True)):
            # Keyboard-triggered popup requests use the same explicit toggle
            # as a mouse click. Visibility signals own the chevron state.
            self.automatic_mode_requested.emit()
            return
        self.set_popup_open(True)
        super().showPopup()

    def hidePopup(self):
        try:
            super().hidePopup()
        finally:
            self.set_popup_open(False)


class ConnectionStatusPill(QWidget):
    """Draw the status capsule directly so its antialiased corners stay transparent."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = "disconnected"
        self._dark = True
        self._theme_signature = None
        self.setObjectName("connectionStatusFrame")
        # Override app-wide QWidget surfaces for this custom-painted child.
        # Its stylesheet is transparent; the antialiased capsule is painted
        # explicitly while the uncovered corners composite over Home.
        self.setStyleSheet("background: transparent; border: none;")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.set_theme_mode(CONFIG.get("mode", "dark"))

    def set_theme_mode(self, mode: str) -> None:
        normalized = "dark" if str(mode).strip().lower() == "dark" else "light"
        signature = (normalized, visual_theme_key())
        if signature != self._theme_signature:
            self._dark = normalized == "dark"
            self._theme_signature = signature
            self.update()
    def set_connection_state(self, state: str) -> None:
        normalized = str(state or "disconnected").strip().lower()
        if normalized != self._state:
            self._state = normalized
            self.update()

    def set_status_text(self, label: QLabel, text: str, max_width: int) -> None:
        """Size the capsule to its text, eliding only when Home is genuinely narrow."""
        source_text = str(text or "")
        full_text = translate_text(source_text, str(CONFIG.get("language", "en")))
        layout = self.layout()
        margins = layout.contentsMargins() if layout is not None else None
        horizontal_padding = (
            margins.left() + margins.right() if margins is not None else 40
        )
        status_icon = self.findChild(QLabel, "connectionStatusIcon")
        icon_width = (
            int(status_icon.width())
            if status_icon is not None and not status_icon.isHidden()
            else 0
        )
        icon_spacing = max(0, int(layout.spacing())) if icon_width and layout is not None else 0
        status_content_extra = icon_width + icon_spacing
        available_label_width = max(
            1, int(max_width) - horizontal_padding - status_content_extra - 2
        )
        metrics = QFontMetrics(label.font())
        display_text = metrics.elidedText(
            full_text, Qt.TextElideMode.ElideRight, available_label_width
        )
        # QSS letter-spacing is not included by every Qt font-metrics backend.
        tracking = max(0, len(display_text) - 1)
        label_width = min(
            available_label_width,
            metrics.horizontalAdvance(display_text) + tracking + 2,
        )
        target_label_width = max(1, label_width)
        target_frame_width = max(
            1, label_width + horizontal_padding + status_content_extra + 2
        )
        geometry_changed = (
            label.width() != target_label_width
            or self.width() != target_frame_width
        )

        if label.text() != display_text:
            label.setText(display_text)
        # Keep the unlocalized source available to LanguageManager so switching
        # back to English restores the original status before re-eliding it.
        setattr(label, "_torproxy_i18n_managed_text", True)
        setattr(label, "_torproxy_i18n_source_text", source_text)
        setattr(label, "_torproxy_i18n_rendered_text", display_text)
        if label.width() != target_label_width:
            label.setFixedWidth(target_label_width)
        is_elided = display_text != full_text
        setattr(label, "_torproxy_status_text_elided", is_elided)
        label.setProperty("statusTextElided", is_elided)
        tooltip = full_text if is_elided else ""
        if label.toolTip() != tooltip:
            label.setToolTip(tooltip)
        tooltip_source = source_text if tooltip else ""
        setattr(label, "_torproxy_i18n_source_toolTip", tooltip_source)
        setattr(label, "_torproxy_i18n_rendered_toolTip", tooltip)
        if self.width() != target_frame_width:
            self.setFixedWidth(target_frame_width)
        if geometry_changed:
            self.updateGeometry()
            label.updateGeometry()
        if layout is not None:
            layout.invalidate()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if not painter.isActive():
            return

        # Paint only the rounded capsule. Do not clear or fill the widget
        # rectangle: Qt must keep the Home parent's background visible behind
        # the transparent corner areas.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        p = desktop_palette(
            "dark" if self._dark else "light", visual_theme_key()
        )
        background, border = QColor(p.surface), QColor(p.border)
        if self._state == "connected":
            background, border = QColor(p.success), QColor(p.success)
            background.setAlpha(28)
            border.setAlpha(160)
        elif self._state == "connecting":
            background, border = QColor(p.selected), QColor(p.accent)
            border.setAlpha(135)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.width() > 0 and rect.height() > 0:
            radius = min(rect.width(), rect.height()) / 2.0
            painter.setPen(QPen(border, 1.15))
            painter.setBrush(background)
            painter.drawRoundedRect(rect, radius, radius)
        painter.end()


class SystemTunnelActionButton(QPushButton):
    """Keep the Home tunnel action responsive and visibly busy during transitions."""

    def __init__(self, text: str = "Start", parent=None):
        super().__init__(text, parent)
        self._icon_name = "fa6s.play"
        self._hovered = False
        self._busy = False
        self._hover_color = "#253041"
        self._disabled_color = "#667386"
        self._icon_color = "#ffffff"
        self.setIconSize(QSize(14, 14))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._spinner = ButtonIconSpinner(self, lambda: self._icon_color)
        self._reserve_state_width()
        self._sync_icon()

    def _reserve_state_width(self) -> None:
        """Reserve one width for every action caption in English and Persian."""
        labels = (
            "Start", "Stop", "Reconcile", "Checking…",
            "Preparing…", "Stopping…", "Starting…", "Waiting for Tor", "Open",
        )
        metrics = QFontMetrics(self.font())
        text_width = max(
            metrics.horizontalAdvance(translate_text(label, language) or label)
            for label in labels
            for language in ("en", "fa")
        )
        # Text + icon + icon gap + horizontal padding + borders.
        self.setFixedWidth(max(112, text_width + self.iconSize().width() + 42))

    def set_icon_name(self, name: str) -> None:
        self._icon_name = str(name)
        self._sync_icon()

    def set_busy(self, busy: bool) -> None:
        busy = bool(busy)
        if busy == self._busy:
            if busy:
                self._spinner.refresh()
            return
        self._busy = busy
        self._sync_icon()

    def set_theme_colors(self, *, text: str, muted: str) -> None:
        self._hover_color = str(text)
        self._disabled_color = str(muted)
        self._sync_icon()

    def _sync_icon(self) -> None:
        if not self.isEnabled():
            color = self._disabled_color
        elif self._hovered:
            color = self._hover_color
        else:
            color = "#ffffff"
        self._icon_color = color
        if self._busy:
            if self.isVisible():
                if self._spinner.is_running:
                    self._spinner.refresh()
                else:
                    self._spinner.start()
            return
        self._spinner.stop()
        self.setIcon(qta.icon(self._icon_name, color=color))

    def _set_hovered(self, hovered: bool) -> None:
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

    def showEvent(self, event):
        super().showEvent(event)
        if self._busy:
            self._sync_icon()

    def hideEvent(self, event):
        self._spinner.stop()
        super().hideEvent(event)

    def changeEvent(self, event):
        if hasattr(self, "_icon_name"):
            if event.type() == QEvent.Type.FontChange:
                self._reserve_state_width()
            if event.type() == QEvent.Type.EnabledChange:
                self._sync_icon()
        super().changeEvent(event)


class ProxyWindow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        # The main window's central surface is the single canvas for all pages.
        # Keep Home transparent so it cannot cover that surface's antialiased
        # lower corners with another full-size opaque QWidget background.
        self.setObjectName("proxyWindowSurface")
        self.setStyleSheet(
            "QWidget#proxyWindowSurface { background: transparent; border: none; }"
        )
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.data = Data()
        # Core startup checks are intentionally deferred until after Home's first
        # frame. No host-rule I/O, port probing, bundle discovery or tunnel-manager
        # initialization is allowed to hold the GUI thread during construction.
        self.running = False
        self.connected = False
        self.failed = False
        self.proxy_set = False
        self._core_preparation_complete = False
        self._core_preparation_busy = False
        self._connect_prerequisites_ready = False
        self._core_preparation_worker = None
        # The startup QRunnable can outlive QWidget teardown. Keep its
        # progress sender outside the widget QObject tree; Qt disconnects
        # the Home receiver automatically when that widget is destroyed.
        # The worker's bound method retains this relay until it finishes.
        self._core_startup_progress = CoreStartupProgress()
        self._core_startup_progress.changed.connect(
            self._on_core_preparation_progress
        )
        self._core_preparation_started_at = 0.0
        self._core_preparation_last_progress_at = 0.0
        self._core_preparation_current_stage = "Starting startup checks"
        self._core_preparation_stall_logged = False
        self._pending_listener_ports: dict[str, int] = {}
        self._home_info_worker = None
        self._startup_prepared_objects = SimpleQueue()
        self._startup_block_reason = ""
        self._home_lan_ipv4 = None
        self._stopping = False
        self._disconnect_worker = None
        self._disconnect_final_status = "NOT CONNECTED"
        self._identity_busy = False
        self._exit_ip_check_busy = False
        self._exit_ip_worker = None
        self._parent = parent
        self._operation_lock = threading.RLock()
        self._connect_operation_busy = False
        self.listener_ports = {
            "proxy_port": _configured_listener_port("proxy_port"),
            "tor_port": _configured_listener_port("tor_port"),
            "control_port": _configured_listener_port("control_port"),
            "dns_port": _configured_listener_port("dns_port"),
        }
        self._port_initialization_messages = []
        self.proxy_port = self.listener_ports["proxy_port"]
        self.tor_socks_port = self.listener_ports["tor_port"]
        self.tor_control_port = self.listener_ports["control_port"]
        self.tor_dns_port = self.listener_ports["dns_port"]
        # The Tor/proxy backend graph is imported only after Home's first frame.
        # TorRunner is a QObject, so its instance is still created later on the
        # GUI thread after the import worker has populated Python's module cache.
        self.tor = None
        self.proxy = None
        self._runtime_controllers_ready = False
        self._runtime_initialization_started = False
        self._runtime_import_worker = None
        self._runtime_import_started_at = 0.0
        self.system_tunnel_manager = None
        self._system_tunnel_busy = False
        self._system_tunnel_transition = ""
        self._system_tunnel_worker = None
        self._home_tunnel_page_load_action: str | None = None
        self._home_tunnel_preparing = False
        self._home_tunnel_action_error = ""
        self._home_tunnel_page_wait_timer = QTimer(self)
        self._home_tunnel_page_wait_timer.setInterval(75)
        self._home_tunnel_page_wait_timer.timeout.connect(
            self._dispatch_home_tunnel_action_when_ready
        )
        self._deferred_startup_enabled = False
        self._system_tunnel_status_worker = None
        self._system_tunnel_status_checked_at = 0.0
        self._system_tunnel_status_generation = 0
        self._system_tunnel_status_worker_generation = None
        self._system_tunnel_home_snapshot = {
            "checked": False,
            "installed_version": None,
            "status": {
                "active": False,
                "verified": False,
                "detail": "System tunnel status has not been checked yet.",
            },
        }
        # The TorRunner and HTTP Runner are created after Home is first painted.
        # The pool belongs to the long-lived Home controller, not the Settings
        # widget. Closing Settings must never detach or forget isolated Tor processes.
        self.tor_service_pool: TorServicePool | None = None
        self.tor_service_profile_errors: dict[str, str] = {}
        self._tor_service_pool_lock = threading.RLock()
        # Animated left-side Event Log drawer and a clean, spacious Home canvas.
        self.main_layout = QHBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        self.logs_widget = LazyLogWindow(
            layout=self.main_layout,
            widget_factory=self._create_log_widget,
        )
        self.logs_open = False
        self._logs_overlay_mode = False
        self._logs_overlay_width: int | None = None
        self._logs_last_docked_width: int | None = None
        self._logs_animation = None
        self._logs_animation_property = None
        self._system_proxy_action_busy = False
        self._system_proxy_set_automatic = False
        self._system_proxy_last_error = ""
        self._system_proxy_route_may_use_local_listener = False
        self._proxy_clear_waiting_for_shutdown = False
        self._system_proxy_is_cleared = False
        self._system_proxy_clear_failed = False

        # Home is a single adaptive canvas. Its contents compress and reflow
        # into the available geometry instead of introducing a scroll viewport.
        self.home_content = QWidget(self)
        self.home_content.setObjectName("homeContent")
        self.home_content.setMinimumSize(0, 0)
        self.home_content.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.main_layout.addWidget(self.home_content, 1)
        self.home_layout = QVBoxLayout(self.home_content)
        self.home_layout.setContentsMargins(20, 14, 20, 12)
        self.home_layout.setSpacing(10)

        self._home_responsive_mode = None
        self._home_responsive_flags: dict[str, bool] = {}
        self._home_height_band: int | None = None
        # Keep the capsule visually centered while reserving a separate action
        # slot on its right. The action never becomes part of the capsule.
        self._home_status_row = QWidget(self.home_content)
        self._home_status_row.setObjectName("homeStatusRow")
        self._home_status_row.setMinimumHeight(48)
        self._home_status_row.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self._home_status_row_layout = QHBoxLayout(self._home_status_row)
        self._home_status_row_layout.setContentsMargins(0, 0, 0, 0)
        self._home_status_row_layout.setSpacing(8)
        self._home_status_row_layout.addStretch(1)

        # Recovery actions flank the status capsule symmetrically. Retry is
        # always on the left; downloading a missing Tor bundle stays on the right.
        self._home_status_left_slot = QWidget(self._home_status_row)
        self._home_status_left_slot.setObjectName("homeStatusLeftSlot")
        self._home_status_left_slot.setFixedSize(QSize(36, 36))
        self._home_status_left_layout = QHBoxLayout(self._home_status_left_slot)
        self._home_status_left_layout.setContentsMargins(0, 0, 0, 0)
        self._home_status_left_layout.setSpacing(0)
        self.btn_retry_startup = QToolButton(self._home_status_left_slot)
        self.btn_retry_startup.setObjectName("startupRecoveryButton")
        self.btn_retry_startup.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self.btn_retry_startup.setIconSize(QSize(16, 16))
        self.btn_retry_startup.setAutoRaise(True)
        self.btn_retry_startup.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_retry_startup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_retry_startup.setFixedSize(QSize(36, 36))
        self.btn_retry_startup.setVisible(False)
        set_localized_tooltip(self.btn_retry_startup, "Retry startup checks")
        self.btn_retry_startup.clicked.connect(self._on_startup_retry_clicked)
        self._home_status_left_layout.addWidget(self.btn_retry_startup)
        self._home_status_row_layout.addWidget(
            self._home_status_left_slot, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self.connection_status_frame = ConnectionStatusPill(self._home_status_row)
        self.connection_status_frame.setMinimumHeight(48)
        self.connection_status_frame.setMaximumHeight(63)
        self.connection_status_frame.setMaximumWidth(900)
        self.connection_status_frame.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        status_frame_layout = QHBoxLayout(self.connection_status_frame)
        status_frame_layout.setContentsMargins(20, 6, 20, 6)
        status_frame_layout.setSpacing(7)
        status_frame_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.btn_status_icon = QLabel(self.connection_status_frame)
        self.btn_status_icon.setObjectName("connectionStatusIcon")
        self.btn_status_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_status_icon.setFixedSize(QSize(16, 16))
        self.btn_status_icon.setVisible(False)
        status_frame_layout.addWidget(
            self.btn_status_icon, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self.btn_status = QLabel("", self.connection_status_frame)
        self.btn_status.setObjectName("connectionStatusText")
        self.btn_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn_status.setWordWrap(False)
        self.btn_status.setMinimumWidth(0)
        self.btn_status.setMaximumWidth(870)
        self.btn_status.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        status_frame_layout.addWidget(self.btn_status)
        self._home_status_action_slot = QWidget(self._home_status_row)
        self._home_status_action_slot.setObjectName("homeStatusActionSlot")
        self._home_status_action_slot.setFixedSize(QSize(36, 36))
        self._home_status_action_layout = QHBoxLayout(self._home_status_action_slot)
        self._home_status_action_layout.setContentsMargins(0, 0, 0, 0)
        self._home_status_action_layout.setSpacing(0)
        self.btn_install_bundle = QToolButton(self._home_status_action_slot)
        self.btn_install_bundle.setObjectName("startupBundleButton")
        self.btn_install_bundle.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self.btn_install_bundle.setIconSize(QSize(16, 16))
        self.btn_install_bundle.setAutoRaise(True)
        self.btn_install_bundle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_install_bundle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_install_bundle.setFixedSize(QSize(36, 36))
        self.btn_install_bundle.setVisible(False)
        set_localized_tooltip(
            self.btn_install_bundle, "Install a Tor Expert Bundle from Updates"
        )
        self.btn_install_bundle.clicked.connect(self._on_startup_action_clicked)
        self._home_status_action_layout.addWidget(self.btn_install_bundle)
        self._home_status_row_layout.addWidget(
            self.connection_status_frame, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self._home_status_row_layout.addWidget(
            self._home_status_action_slot, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self._home_status_row_layout.addStretch(1)
        self._startup_action_mode = "retry"

        self.set_btn_status_style("disconnected")
        # The capsule and its independent round recovery action stay above Connect.
        self.home_layout.addWidget(self._home_status_row, 0)
        self._home_status_full_text = "NOT CONNECTED"
        self._refresh_home_status_geometry()

        self.connect_btn = PulseButton("CONNECT")
        self.connect_btn.setObjectName("connectPulseButton")
        self.connect_btn.setEnabled(False)
        set_localized_tooltip(self.connect_btn, "TorProxy is preparing the connection services.")
        self.connect_btn.clicked.connect(self._toggle)

        # The expanding host receives the row's available rectangle. The fixed
        # circular child is resized inside it and cannot affect the parent's
        # sizeHint, so maximizing/restoring cannot create a layout feedback loop.
        self._home_connect_host = PulseButtonHost(self.connect_btn, self.home_content)
        self.home_layout.addWidget(self._home_connect_host, 1)

        # This compact shortcut sits over the lower-left corner of the Connect host.
        self.home_status_button = QPushButton(self._home_connect_host)
        self.home_status_button.setObjectName("homeStatusFloatingButton")
        self.home_status_button.setText("STATUS")
        self.home_status_button.setIcon(
            qta.icon("fa6s.diagram-project", color="#ffffff")
        )
        self.home_status_button.setIconSize(QSize(15, 15))
        self.home_status_button.setCursor(
            Qt.CursorShape.PointingHandCursor
        )
        self.home_status_button.setFocusPolicy(
            Qt.FocusPolicy.NoFocus
        )
        self.home_status_button.setFixedSize(QSize(112, 38))
        set_localized_tooltip(
            self.home_status_button, "Open live Tor status"
        )
        self._home_connect_host.set_floating_button(
            self.home_status_button
        )
        show_status = getattr(
            self._parent, "_show_status_page", None
        )
        if callable(show_status):
            self.home_status_button.clicked.connect(show_status)

        # Split the metric strip into equal-width halves so the divider stays
        # on the exact center line regardless of changing percentage/traffic text.
        metrics_panel = QFrame(self.home_content)
        metrics_panel.setObjectName("homeMetricsPanel")
        metrics_panel.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        metrics_panel.setMinimumHeight(0)
        metrics_panel.setMaximumHeight(56)
        self._home_metrics_panel = metrics_panel
        metrics = QHBoxLayout(metrics_panel)
        metrics.setContentsMargins(0, 0, 0, 0)
        metrics.setSpacing(0)
        self._home_metrics_layout = metrics

        self.lbl_percent = QLabel("")
        self.lbl_percent.setObjectName("bootstrapPercent")
        self.lbl_percent.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # Keep a stable width so 1–3 digit progress updates never shift the row.
        self.lbl_percent.setFixedWidth(44)
        self.lbl_bootstrap_text = QLabel("Not connected", metrics_panel)
        self.lbl_bootstrap_text.setObjectName("bootstrapDetail")
        self.lbl_bootstrap_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        set_localized_text(self.lbl_bootstrap_text, "Not connected")
        self.lbl_bootstrap_text.setMinimumWidth(0)
        self.lbl_bootstrap_text.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._bootstrap_full_text = "Not connected"
        self._monthly_traffic_worker = None
        self.lbl_data_usage = QLabel("Loading monthly traffic…")
        self.lbl_data_usage.setObjectName("trafficUsage")
        set_localized_text(self.lbl_data_usage, "Loading monthly traffic…")
        self.btn_statistics = QPushButton("Statistics", metrics_panel)
        self.btn_statistics.setObjectName("statisticsLink")
        self.btn_statistics.setFlat(True)
        self.btn_statistics.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_statistics.setAutoDefault(False)
        self.btn_statistics.setDefault(False)
        self.btn_statistics.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_statistics.setToolTip("Open live proxy traffic statistics and charts")
        self.btn_statistics.clicked.connect(self.open_statistics_page)

        bootstrap_caption = QLabel("BOOTSTRAP", metrics_panel)
        bootstrap_caption.setObjectName("homeMetricCaption")
        self.lbl_percent.setToolTip("Tor bootstrap progress")

        left_metrics = QWidget(metrics_panel)
        left_metrics.setObjectName("homeMetricsLeft")
        left_metrics_layout = QHBoxLayout(left_metrics)
        left_metrics_layout.setContentsMargins(12, 0, 14, 0)
        left_metrics_layout.setSpacing(8)
        left_metrics_layout.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._home_metrics_left_layout = left_metrics_layout
        left_metrics_layout.addWidget(bootstrap_caption, 0)
        left_metrics_layout.addWidget(self.lbl_bootstrap_text, 1)
        left_metrics_layout.addWidget(self.lbl_percent, 0)

        separator = QFrame(metrics_panel)
        separator.setObjectName("homeMetricSeparator")
        separator.setFrameShape(QFrame.Shape.VLine)
        separator.setFixedWidth(1)
        separator.setFixedHeight(36)
        self._home_metric_separator = separator

        right_metrics = QWidget(metrics_panel)
        right_metrics.setObjectName("homeMetricsRight")
        right_metrics_layout = QHBoxLayout(right_metrics)
        right_metrics_layout.setContentsMargins(14, 0, 12, 0)
        right_metrics_layout.setSpacing(10)
        right_metrics_layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._home_metrics_right_layout = right_metrics_layout
        right_metrics_layout.addWidget(self.lbl_data_usage)
        right_metrics_layout.addStretch(1)
        right_metrics_layout.addWidget(self.btn_statistics, 0, Qt.AlignmentFlag.AlignRight)

        metrics.addWidget(left_metrics, 1)
        metrics.addWidget(separator, 0, Qt.AlignmentFlag.AlignCenter)
        metrics.addWidget(right_metrics, 1)
        self.home_layout.addWidget(metrics_panel)
        self.data.valueChanged.connect(self.dataValueChanged)

        proxy_controls = QWidget(self.home_content)
        proxy_controls.setObjectName("systemProxyControls")
        # This is a layout-only container; let the Home canvas show through it.
        proxy_controls.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        proxy_controls.setAutoFillBackground(False)
        proxy_controls.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        proxy_controls_layout = QVBoxLayout(proxy_controls)
        proxy_controls_layout.setContentsMargins(0, 0, 0, 0)
        proxy_controls_layout.setSpacing(3)
        self._home_proxy_controls_layout = proxy_controls_layout

        proxy_row = QHBoxLayout()
        proxy_row.setContentsMargins(0, 0, 0, 0)
        proxy_row.setSpacing(8)
        self._home_proxy_row = proxy_row
        proxy_title = QLabel("SYSTEM PROXY")
        proxy_title.setObjectName("systemProxyTitle")
        self._home_proxy_title = proxy_title
        proxy_row.addWidget(proxy_title)
        self.system_proxy_mode = SystemProxyModeComboBox(proxy_controls)
        self.system_proxy_mode.setObjectName("systemProxyMode")
        self.system_proxy_mode.setIconSize(QSize(15, 15))
        self.system_proxy_mode.automatic_mode_requested.connect(
            self._toggle_system_proxy_auto_hint
        )
        self.system_proxy_mode.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.system_proxy_mode.addItem("Set system proxy", "set")
        self.system_proxy_mode.addItem("Do not change system proxy", "unchanged")
        self.system_proxy_mode.addItem("Clear system proxy", "clear")
        current_mode = CONFIG["system_proxy_mode"]
        mode_index = self.system_proxy_mode.findData(current_mode)
        self.system_proxy_mode.setCurrentIndex(mode_index if mode_index >= 0 else 1)
        self.system_proxy_mode.currentIndexChanged.connect(self._on_system_proxy_mode_changed)
        self._system_proxy_auto_hint_popup = None
        self._system_proxy_auto_hint_timer = QTimer(self)
        self._system_proxy_auto_hint_timer.setSingleShot(True)
        self._system_proxy_auto_hint_timer.timeout.connect(
            self._dismiss_system_proxy_auto_hint_if_unhovered
        )
        self._sync_system_proxy_control_state()
        proxy_row.addWidget(self.system_proxy_mode, 1)
        proxy_controls_layout.addLayout(proxy_row)

        # Keep status text available to accessibility/debugging and existing
        # state transitions, but do not consume Home space with explanatory copy.
        self.proxy_status_label = QLabel(proxy_controls)
        self.proxy_status_label.setObjectName("proxyStatusLabel")
        self.proxy_status_label.setVisible(False)

        self.system_tunnel_hint = QFrame(self.home_content)
        self.system_tunnel_hint.setObjectName("systemTunnelHint")
        self.system_tunnel_hint.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        tunnel_hint_layout = QHBoxLayout(self.system_tunnel_hint)
        self._home_tunnel_hint_layout = tunnel_hint_layout
        tunnel_hint_layout.setContentsMargins(10, 5, 10, 5)
        tunnel_hint_layout.setSpacing(10)
        self.system_tunnel_hint_label = QLabel("System tunnel is not installed · Manage it in Updates")
        self.system_tunnel_hint_label.setObjectName("systemTunnelHintLabel")
        self.system_tunnel_hint_label.setWordWrap(True)
        self.system_tunnel_hint_label.setMinimumWidth(0)
        self.system_tunnel_hint_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        tunnel_hint_layout.addWidget(self.system_tunnel_hint_label, 1)
        self.btn_system_tunnel_action = SystemTunnelActionButton("Start", self.system_tunnel_hint)
        self.btn_system_tunnel_action.setObjectName("systemTunnelAction")
        self.btn_system_tunnel_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_system_tunnel_action.clicked.connect(self.toggle_system_tunnel)
        tunnel_hint_layout.addWidget(self.btn_system_tunnel_action)

        self.btn_system_tunnel_manage = QPushButton("Manage", self.system_tunnel_hint)
        self.btn_system_tunnel_manage.setObjectName("systemTunnelManage")
        self.btn_system_tunnel_manage.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_system_tunnel_manage.setIcon(qta.icon("fa6s.arrow-right"))
        self.btn_system_tunnel_manage.clicked.connect(self.open_tunnel_manager)
        tunnel_hint_layout.addWidget(self.btn_system_tunnel_manage)

        # System proxy policy and the system-wide TUN are peer controls, not
        # separate Home sections. Keep both actions visible in one compact row.
        service_controls_row = QHBoxLayout()
        service_controls_row.setContentsMargins(0, 0, 0, 0)
        service_controls_row.setSpacing(12)
        self._home_service_controls_layout = service_controls_row
        self._home_proxy_controls = proxy_controls
        service_controls_row.addWidget(proxy_controls, 1)
        service_controls_row.addWidget(self.system_tunnel_hint, 1)
        self.home_layout.addLayout(service_controls_row)

        # Compact copyable listener endpoints sit beside the observed exit IP.
        self._home_endpoint_controls = {}
        self._home_endpoint_values = {}
        self._home_endpoint_value_layouts = {}
        self._home_endpoint_card_layouts = {}
        endpoint_row = QHBoxLayout()
        endpoint_row.setContentsMargins(0, 0, 0, 0)
        endpoint_row.setSpacing(12)
        self._home_endpoint_row = endpoint_row
        endpoint_panel = QWidget(self.home_content)
        endpoint_panel.setObjectName("homeEndpointPanel")
        endpoint_panel.setMinimumWidth(0)
        self._home_endpoint_panel = endpoint_panel
        endpoint_layout = QHBoxLayout(endpoint_panel)
        self._home_endpoint_layout = endpoint_layout
        endpoint_layout.setContentsMargins(0, 0, 0, 0)
        endpoint_layout.setSpacing(8)
        endpoint_layout.addWidget(self._build_home_endpoint_card("SOCKS5", "socks"), 1)
        endpoint_layout.addWidget(self._build_home_endpoint_card("HTTP", "http"), 1)
        endpoint_row.addWidget(endpoint_panel, 2)

        self.exit_ip_card = QFrame(self.home_content)
        self.exit_ip_card.setObjectName("homeExitIpCard")
        self.exit_ip_card.setMinimumWidth(0)
        self.exit_ip_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        exit_ip_layout = QVBoxLayout(self.exit_ip_card)
        exit_ip_layout.setContentsMargins(12, 9, 12, 9)
        exit_ip_layout.setSpacing(5)
        exit_ip_title = QLabel("TOR EXIT IP", self.exit_ip_card)
        exit_ip_title.setObjectName("homeExitIpTitle")
        exit_ip_layout.addWidget(exit_ip_title)

        self.tor_ip_label = QLabel("Not checked yet", self.exit_ip_card)
        self.tor_ip_label.setObjectName("exitIpLabel")
        self.tor_ip_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tor_ip_label.setWordWrap(True)
        self.tor_ip_label.setMinimumWidth(0)
        self.exit_ip_card.setToolTip(
            "Exit address observed through Tor using the local HTTP proxy."
        )
        exit_ip_layout.addWidget(self.tor_ip_label, 1)
        endpoint_row.addWidget(self.exit_ip_card, 1)
        self.home_layout.addLayout(endpoint_row)

        utility_row = QHBoxLayout()
        utility_row.setContentsMargins(0, 0, 0, 0)
        utility_row.setSpacing(10)
        self._home_utility_layout = utility_row

        self.btn_change_identity = QPushButton(qta.icon("fa6s.arrows-rotate"), "New Identity")
        self.btn_change_identity.setObjectName("secondaryAction")
        self.btn_change_identity.setToolTip("Request a new Tor circuit identity.")
        self.btn_change_identity.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_change_identity.clicked.connect(self.change_identity_)
        self.btn_log = QPushButton(qta.icon("fa6s.list-ul"), "Event Log")
        self.btn_log.setObjectName("secondaryAction")
        self.btn_log.setCheckable(True)
        self.btn_log.setToolTip("Show or hide the live Tor and proxy event log.")
        self.btn_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_log.clicked.connect(self.show_logs)
        self.btn_whatismyip = QPushButton(qta.icon("fa6s.globe"), "Check Exit IP")
        self.btn_whatismyip.setObjectName("secondaryAction")
        self.btn_whatismyip.setToolTip("Check the public IP observed through the Tor HTTP proxy.")
        self.btn_whatismyip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_whatismyip.clicked.connect(self.whatismyip_clicked)
        self.btn_open_browser = QPushButton(
            qta.icon("fa6s.arrow-up-right-from-square"), "Open Browser", self.home_content
        )
        self.btn_open_browser.setObjectName("secondaryAction")
        self.btn_open_browser.setCheckable(True)
        self.btn_open_browser.setToolTip(
            "Connect to Tor and wait for the verified bootstrap to finish before opening a browser."
        )
        self.btn_open_browser.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_browser.setEnabled(False)
        self.btn_open_browser.clicked.connect(self.open_browser_dialog)
        # Keep the Home actions in the requested visual order.
        utility_row.addWidget(self.btn_log, 1)
        utility_row.addWidget(self.btn_open_browser, 1)
        utility_row.addWidget(self.btn_change_identity, 1)
        utility_row.addWidget(self.btn_whatismyip, 1)

        self._home_utility_buttons = (
            self.btn_log,
            self.btn_open_browser,
            self.btn_change_identity,
            self.btn_whatismyip,
        )
        for button in self._home_utility_buttons:
            button.setIconSize(QSize(16, 16))
            button.setMinimumWidth(0)
            button.setMinimumHeight(42)
            button.setMaximumHeight(48)
        self.home_layout.addLayout(utility_row)

        self.thread_pool = QThreadPool(self)
        # Connection-critical preparation must not queue behind unrelated page,
        # traffic, or browser tasks in the general desktop worker pool.
        self._core_startup_pool = QThreadPool(self)
        self._core_startup_pool.setMaxThreadCount(1)
        self._core_preparation_watchdog = QTimer(self)
        self._core_preparation_watchdog.setInterval(1000)
        self._core_preparation_watchdog.timeout.connect(
            self._tick_core_preparation_watchdog
        )
        self.apply_theme(CONFIG["mode"])
        self._torproxy_theme_signature = (CONFIG["mode"], visual_theme_key())
        self._refresh_home_endpoint_display(resolve_lan_ip=False)
        self._sync_system_proxy_control_state()
        self._update_proxy_buttons()
        self._update_proxy_mode_status()
        self.timer_data_usage = QTimer(self)
        self.timer_data_usage.setInterval(5000)
        self.timer_data_usage.timeout.connect(self.change_data_usage)
        set_localized_text(self.lbl_data_usage, "Loading monthly traffic…")
        # Coalesce responsive work to the next Qt event-loop turn during
        # interactive resizing. A repeating 40 ms timer made breakpoint changes
        # visibly trail fast native WM_SIZE sequences and could miss the final size.
        self._live_resize_active = False
        self._home_resize_timer = QTimer(self)
        self._home_resize_timer.setSingleShot(True)
        self._home_resize_timer.setInterval(240)
        self._home_resize_timer.timeout.connect(self._apply_home_resize_update)
        self._home_live_resize_timer = QTimer(self)
        self._home_live_resize_timer.setSingleShot(True)
        self._home_live_resize_timer.setInterval(0)
        self._home_live_resize_timer.timeout.connect(
            self._apply_home_live_resize_update
        )
        # Let the parent window establish final geometry before the first responsive pass.
        QTimer.singleShot(0, self._update_home_responsive_layout)

    def _create_log_widget(self):
        """Construct the optional Event Log only when the drawer is first opened."""
        from ui_.window.log_window import LogWindow

        widget = LogWindow(self)
        widget.setMinimumWidth(0)
        widget.setMaximumWidth(0)
        widget.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Expanding,
        )
        return widget

    def _logs_drawer_width(self) -> int:
        """Keep the Event Log drawer at a stable width regardless of Home resizing."""
        return 360

    def _logs_home_available_width(self) -> int:
        """Return Home's actual width in the current drawer mode.

        When docked, the drawer consumes part of Home's layout width. When
        floating, it is detached from main_layout, so the Home area underneath
        the overlay remains part of Home and must be counted.
        """
        window_width = max(0, int(self.width()))
        if not self.logs_open:
            return window_width
        if self._logs_overlay_mode:
            home = getattr(self, "home_content", None)
            if home is not None:
                return max(0, int(home.width()))
            return window_width

        return max(0, window_width - int(self._logs_drawer_width()))

    def _stop_logs_animation(self) -> None:
        """Cancel the previous transition without leaving a stale animation alive."""
        animation = self._logs_animation
        self._logs_animation = None
        self._logs_animation_property = None
        if animation is not None:
            animation.stop()
            animation.deleteLater()

    def _finish_logs_animation(self, animation, property_name, target_value) -> None:
        if self._logs_animation is not animation:
            return
        self._logs_animation = None
        self._logs_animation_property = None
        widget = self.logs_widget.ensure_widget()
        if property_name == b"geometry":
            widget.setGeometry(target_value)
        else:
            widget.setMaximumWidth(int(target_value))
            if self.logs_open and not self._logs_overlay_mode:
                self._logs_last_docked_width = int(target_value)
        animation.deleteLater()
        self._update_home_responsive_layout()

    def _start_logs_animation(self, property_name: bytes, target_value) -> None:
        """Run one interruptible Qt property animation for the current drawer mode."""
        self._stop_logs_animation()
        widget = self.logs_widget.ensure_widget()
        start_value = (
            widget.geometry()
            if property_name == b"geometry"
            else widget.maximumWidth()
        )
        if start_value == target_value:
            if property_name == b"geometry":
                widget.setGeometry(target_value)
            else:
                widget.setMaximumWidth(int(target_value))
            self._update_home_responsive_layout()
            return

        animation = QPropertyAnimation(widget, property_name, self)
        animation.setDuration(220)
        animation.setEasingCurve(
            QEasingCurve.Type.OutCubic if self.logs_open
            else QEasingCurve.Type.InOutCubic
        )
        animation.setStartValue(start_value)
        animation.setEndValue(target_value)
        # Do not reflow Home on each animation frame. One responsive pass is
        # performed after the transition has settled in _finish_logs_animation.
        animation.finished.connect(
            lambda current=animation, prop=property_name, target=target_value:
            self._finish_logs_animation(current, prop, target)
        )
        self._logs_animation = animation
        self._logs_animation_property = property_name
        animation.start()

    def _sync_logs_overlay_mode(self) -> bool:
        """Move the open drawer between docked and overlay modes with hysteresis."""
        if not self.logs_open:
            return False

        widget = self.logs_widget.ensure_widget()
        # Home's real width depends on the mode: docked mode loses the drawer
        # width, while overlay mode includes the area underneath the floating
        # drawer. Use 820px as the minimum docked Home width: this is the
        # responsive compact-layout breakpoint, so the drawer can re-dock
        # earlier without squeezing Home below its supported compact width.
        available_home_width = self._logs_home_available_width()
        if self._logs_overlay_mode:
            drawer_width = (
                self._logs_overlay_width
                or self._logs_last_docked_width
                or self._logs_drawer_width()
            )
            target_overlay_mode = available_home_width < (820 + int(drawer_width))
        else:
            target_overlay_mode = available_home_width < 820
        if target_overlay_mode == self._logs_overlay_mode:
            return False

        self._stop_logs_animation()
        current_width = max(0, int(widget.width()))
        target_width = self._logs_drawer_width() if self.logs_open else 0
        if target_overlay_mode and self.logs_open:
            # Freeze the last docked width when moving to the overlay. It must
            # remain unchanged while the window gets narrower; floating mode
            # is allowed to cover Home rather than squeezing the log contents.
            preserved_width = self._logs_last_docked_width or max(current_width, target_width)
            self._logs_overlay_width = max(220, min(360, int(preserved_width)))
            target_width = self._logs_overlay_width
        elif target_overlay_mode:
            self._logs_overlay_width = None
        else:
            if self.logs_open:
                # Re-docking must keep the exact width used by the floating
                # drawer. Otherwise crossing the breakpoint makes the panel
                # visibly grow or shrink even though it is the same drawer.
                target_width = (
                    self._logs_overlay_width
                    or self._logs_last_docked_width
                    or target_width
                )
                self._logs_last_docked_width = target_width
            self._logs_overlay_width = None
        current_geometry = QRect(0, 0, current_width, max(0, int(self.height())))

        if target_overlay_mode:
            self.main_layout.removeWidget(widget)
            self._logs_overlay_mode = True
            widget.set_overlay_mode(True)
            widget.setMaximumWidth(16777215)
            widget.setGeometry(current_geometry)
            widget.raise_()
            self.main_layout.invalidate()
            self.main_layout.activate()
            target_geometry = QRect(
                0, 0, target_width, max(0, int(self.height()))
            )
            if self.logs_open and current_width > 0:
                widget.setGeometry(target_geometry)
            else:
                self._start_logs_animation(b"geometry", target_geometry)
        else:
            # Pin the current width before re-inserting so the panel does not jump
            # to its size hint for a frame while the docked transition begins.
            widget.setGeometry(current_geometry)
            widget.setMaximumWidth(current_width)
            self.main_layout.insertWidget(0, widget, 0)
            self._logs_overlay_mode = False
            widget.set_overlay_mode(False)
            self.main_layout.invalidate()
            self.main_layout.activate()
            self._start_logs_animation(b"maximumWidth", target_width)

        return True

    def _update_home_responsive_layout(self, *, refresh_status: bool = True) -> None:
        """Fit all Home controls into the visible page without a scroll bar."""
        required = (
            "_home_service_controls_layout",
            "_home_proxy_row",
            "_home_tunnel_hint_layout",
            "_home_endpoint_row",
            "_home_endpoint_layout",
            "_home_utility_layout",
            "_home_metrics_layout",
            "_home_metric_separator",
        )
        if any(not hasattr(self, name) for name in required):
            return

        width = max(0, self.home_content.width() or self.width())
        height = max(0, self.height())
        flags = self._home_responsive_flags

        def below(key: str, value: int, threshold: int) -> bool:
            state = _hysteretic_below(value, threshold, flags.get(key))
            flags[key] = state
            return state

        very_compact = below("very_compact_height", height, 490)
        # Home's fixed secondary rows used to keep their full height until the
        # page was already extremely short. Compress those rows earlier so the
        # primary Connect viewport does not lose most of its vertical space.
        dense_height = below("dense_height", height, 560)
        compact_height = below("compact_height", height, 640)
        compact_width = below("compact_width", width, 820)
        compact = compact_height or compact_width
        stacked_service_controls = below("stacked_service_controls", width, 680)
        stacked_endpoints = below("stacked_endpoints", width, 680)
        stacked_metrics = below("stacked_metrics", width, 520)
        stacked_actions = below("stacked_actions", width, 620)
        stacked_proxy_mode = below("stacked_proxy_mode", width, 440)
        stacked_endpoint_values = below("stacked_endpoint_values", width, 300)

        # Height has six spacing bands. Hold the current band until the window
        # crosses the edge by the hysteresis margin in either direction.
        height_thresholds = (490, 530, 570, 630, 700)
        height_band = self._home_height_band
        if height_band is None:
            height_band = sum(height >= threshold for threshold in height_thresholds)
        else:
            while (
                height_band < len(height_thresholds)
                and height >= height_thresholds[height_band] + 18
            ):
                height_band += 1
            while (
                height_band > 0
                and height < height_thresholds[height_band - 1] - 18
            ):
                height_band -= 1
        self._home_height_band = height_band
        mode = (
            height_band, very_compact, dense_height, compact, stacked_service_controls,
            stacked_endpoints, stacked_metrics, stacked_actions,
            stacked_proxy_mode, stacked_endpoint_values,
        )
        if mode == self._home_responsive_mode:
            self._refresh_bootstrap_text()
            if refresh_status:
                self._refresh_home_status_geometry()
            return
        self._home_responsive_mode = mode

        horizontal = QBoxLayout.Direction.LeftToRight
        vertical = QBoxLayout.Direction.TopToBottom

        # The connection row receives the page's remaining height. Its button
        # is sized from the actual geometry after the other sections are laid out.
        if height < 490:
            margins, spacing = (10, 4, 10, 4), 4
        elif dense_height:
            margins, spacing = (12, 6, 12, 6), 5
        elif compact_height:
            margins, spacing = (20, 12, 20, 12), 8
        else:
            margins, spacing = (26, 18, 26, 16), 12

        self.home_layout.setContentsMargins(*margins)
        self.home_layout.setSpacing(spacing)

        # Keep the status capsule readable while reducing its reserved height.
        status_slot_size = 30 if dense_height else 36
        self._home_status_row.setMinimumHeight(36 if dense_height else 48)
        self.connection_status_frame.setMinimumHeight(34 if dense_height else 48)
        self.connection_status_frame.setMaximumHeight(42 if dense_height else 63)
        status_layout = self.connection_status_frame.layout()
        if status_layout is not None:
            status_padding = 12 if dense_height else 20
            status_vertical_padding = 3 if dense_height else 6
            status_layout.setContentsMargins(
                status_padding, status_vertical_padding,
                status_padding, status_vertical_padding,
            )
        for slot, button in (
            (self._home_status_left_slot, self.btn_retry_startup),
            (self._home_status_action_slot, self.btn_install_bundle),
        ):
            slot.setFixedSize(QSize(status_slot_size, status_slot_size))
            button.setFixedSize(QSize(status_slot_size, status_slot_size))

        metrics_height = (
            44 if stacked_metrics else 30
        ) if dense_height else (
            50 if stacked_metrics else 40 if very_compact or compact else 44
        )
        self._home_metrics_panel.setProperty("dense", dense_height)
        self._home_metrics_panel.style().unpolish(self._home_metrics_panel)
        self._home_metrics_panel.style().polish(self._home_metrics_panel)
        self._home_metrics_panel.setFixedHeight(metrics_height)
        self._home_metrics_panel.updateGeometry()

        self._home_proxy_controls_layout.setContentsMargins(0, 0, 0, 0)
        self._home_proxy_controls_layout.setSpacing(1 if dense_height else 3)
        self._home_service_controls_layout.setSpacing(8 if dense_height else 12)
        self._home_tunnel_hint_layout.setSpacing(6 if dense_height else 10)
        tunnel_horizontal_padding = (
            6 if dense_height else 8 if compact else 10
        )
        tunnel_vertical_padding = 2 if dense_height else 4 if compact else 5
        self._home_tunnel_hint_layout.setContentsMargins(
            tunnel_horizontal_padding, tunnel_vertical_padding,
            tunnel_horizontal_padding, tunnel_vertical_padding,
        )
        self.system_tunnel_hint.setProperty("dense", dense_height)
        self.system_tunnel_hint.style().unpolish(self.system_tunnel_hint)
        self.system_tunnel_hint.style().polish(self.system_tunnel_hint)
        self.system_tunnel_hint_label.style().unpolish(self.system_tunnel_hint_label)
        self.system_tunnel_hint_label.style().polish(self.system_tunnel_hint_label)
        for tunnel_button in (
            self.btn_system_tunnel_action, self.btn_system_tunnel_manage
        ):
            tunnel_button.style().unpolish(tunnel_button)
            tunnel_button.style().polish(tunnel_button)
        self.system_proxy_mode.setProperty("dense", dense_height)
        self.system_proxy_mode.setMinimumHeight(26 if dense_height else 32)

        endpoint_card_base_height = (
            56 if dense_height else 66 if very_compact else 78 if compact else 92
        )
        for card_layout in self._home_endpoint_card_layouts.values():
            card = card_layout.parentWidget()
            if card is not None:
                # Release the previous responsive fixed height before
                # measuring the newly arranged card contents.
                card.setMinimumHeight(endpoint_card_base_height)
                card.setMaximumHeight(16777215)
        for button in self._home_utility_buttons:
            button.setProperty("dense", dense_height)
            button.setMinimumHeight(
                28 if dense_height else 36 if compact else 42
            )
            button.setMaximumHeight(
                32 if dense_height else 42 if compact else 48
            )
        self.connection_status_frame.setProperty("dense", dense_height)
        self.btn_status.setProperty("compact", "true" if compact else "false")
        self.btn_status.setProperty("dense", dense_height)
        self.btn_status.style().unpolish(self.btn_status)
        self.btn_status.style().polish(self.btn_status)
        self.connection_status_frame.style().unpolish(self.connection_status_frame)
        self.connection_status_frame.style().polish(self.connection_status_frame)
        self.btn_status.update()
        self._refresh_home_status_geometry()
        self._refresh_bootstrap_text()

        self._home_service_controls_layout.setDirection(
            vertical if stacked_service_controls else horizontal
        )
        self._home_proxy_row.setDirection(
            vertical if stacked_proxy_mode else horizontal
        )
        self._home_tunnel_hint_layout.setDirection(
            vertical if stacked_proxy_mode else horizontal
        )
        self._home_endpoint_row.setDirection(
            vertical if stacked_endpoints else horizontal
        )
        self._home_endpoint_layout.setDirection(
            vertical if stacked_endpoints else horizontal
        )
        for value_layout in self._home_endpoint_value_layouts.values():
            value_layout.setDirection(vertical if stacked_endpoint_values else horizontal)
        self._home_utility_layout.setDirection(vertical if stacked_actions else horizontal)
        for index, button in enumerate(self._home_utility_buttons):
            self._home_utility_layout.setStretch(index, 0 if stacked_actions else 1)
            button.setIconSize(
                QSize(12, 12) if dense_height else
                QSize(14, 14) if compact else QSize(16, 16)
            )
            button.style().unpolish(button)
            button.style().polish(button)

        self._home_metrics_layout.setDirection(
            vertical if stacked_metrics else horizontal
        )
        self._home_metrics_layout.setSpacing(4 if stacked_metrics else 0)
        if stacked_metrics:
            self._home_metric_separator.setFrameShape(QFrame.Shape.HLine)
            self._home_metric_separator.setFixedWidth(36)
            self._home_metric_separator.setFixedHeight(1)
            self._home_metrics_left_layout.setContentsMargins(10, 0, 10, 0)
            self._home_metrics_left_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._home_metrics_right_layout.setContentsMargins(10, 0, 10, 0)
            self._home_metrics_right_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        else:
            self._home_metric_separator.setFrameShape(QFrame.Shape.VLine)
            self._home_metric_separator.setFixedWidth(1)
            self._home_metric_separator.setFixedHeight(30 if compact else 36)
            self._home_metrics_left_layout.setContentsMargins(12, 0, 10, 0)
            self._home_metrics_left_layout.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self._home_metrics_right_layout.setContentsMargins(10, 0, 12, 0)
            self._home_metrics_right_layout.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )

        # Height-only compaction must not turn a one-line status hint into a
        # taller wrapped row. Wrapping is driven by the width breakpoint only.
        self.system_tunnel_hint_label.setWordWrap(compact_width)
        # Word-wrap changes the label's height-for-width contract. Propagate
        # that change before the peer service-control row is measured.
        self.system_tunnel_hint_label.updateGeometry()
        self.system_tunnel_hint.updateGeometry()
        for button in self._home_utility_buttons:
            button.setProperty("compact", "true" if compact else "false")
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding if stacked_actions else QSizePolicy.Policy.Preferred,
                QSizePolicy.Policy.Fixed,
            )
            button.style().unpolish(button)
            button.style().polish(button)

        self.system_proxy_mode.setProperty("compact", "true" if compact else "false")
        self.system_proxy_mode.setProperty("dense", dense_height)
        self.system_proxy_mode.style().unpolish(self.system_proxy_mode)
        self.system_proxy_mode.style().polish(self.system_proxy_mode)
        for card_layout in self._home_endpoint_card_layouts.values():
            card = card_layout.parentWidget()
            if card is not None:
                card.setProperty("dense", dense_height)
                card.style().unpolish(card)
                card.style().polish(card)
            if dense_height:
                card_layout.setContentsMargins(6, 3, 6, 3)
                card_layout.setSpacing(2)
            else:
                card_layout.setContentsMargins(
                    8 if compact else 10,
                    5 if very_compact else 7,
                    8 if compact else 9,
                    5 if very_compact else 7,
                )
                card_layout.setSpacing(3 if compact else 4)
        self.exit_ip_card.setProperty("dense", dense_height)
        self.exit_ip_card.style().unpolish(self.exit_ip_card)
        self.exit_ip_card.style().polish(self.exit_ip_card)
        exit_ip_layout = self.exit_ip_card.layout()
        if exit_ip_layout is not None:
            exit_ip_layout.setContentsMargins(
                8 if dense_height else 12,
                4 if dense_height else 9,
                8 if dense_height else 12,
                4 if dense_height else 9,
            )
            exit_ip_layout.setSpacing(3 if dense_height else 5)
        for controls in self._home_endpoint_controls.values():
            copy_button = controls["copy"]
            copy_button.setProperty("compact", "true" if compact else "false")
            copy_button.setProperty("dense", dense_height)
            copy_button.setFixedSize(
                64 if dense_height else 72 if compact else 84,
                24 if dense_height else 29 if compact else 32,
            )
            copy_button.style().unpolish(copy_button)
            copy_button.style().polish(copy_button)

        # Match the System Proxy side to the sing-box panel. Both containers
        # expand vertically, and the combo box fills the proxy row's available
        # height instead of remaining a short, fixed-height control.
        # Let the wrapped hint participate in Qt's height-for-width layout.
        # A fixed height copied from sizeHint() before the new width is applied
        # can preserve the previous one-line height and clip the wrapped text.
        # Keep both peer controls content-driven; the horizontal row itself
        # aligns their outer heights, while the vertical compact layout lets
        # each control request the height its own content actually needs.
        self._home_proxy_controls.setMinimumHeight(0)
        self._home_proxy_controls.setMaximumHeight(16777215)
        self._home_proxy_controls.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.system_tunnel_hint.setMinimumHeight(0)
        self.system_tunnel_hint.setMaximumHeight(16777215)
        self.system_tunnel_hint.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.system_tunnel_hint_label.setMinimumHeight(0)
        self.system_tunnel_hint_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.system_proxy_mode.setMinimumHeight(26 if dense_height else 32)
        self.system_proxy_mode.setMaximumHeight(16777215)
        self.system_proxy_mode.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.system_tunnel_hint_label.updateGeometry()
        self.system_tunnel_hint.updateGeometry()
        self._home_proxy_controls.updateGeometry()
        self._home_service_controls_layout.invalidate()
        self.home_layout.invalidate()

        # The exit-IP card uses the exact same height as both listener cards.
        # Account for content-driven height in very narrow layouts where the
        # address/port columns reflow vertically.
        endpoint_cards = [
            card_layout.parentWidget()
            for card_layout in self._home_endpoint_card_layouts.values()
            if card_layout.parentWidget() is not None
        ]
        endpoint_card_height = max(
            endpoint_card_base_height,
            *(card.sizeHint().height() for card in endpoint_cards),
        )
        for card in endpoint_cards:
            card.setFixedHeight(endpoint_card_height)
        self.exit_ip_card.setFixedHeight(endpoint_card_height)

        # Layout invalidation is enough here. Forcing a synchronous parent
        # negotiation during interactive resize re-entered Home while child
        # sizes were still changing, producing visible whole-page jumps.

    def _apply_home_live_resize_update(self) -> None:
        """Apply only breakpoint-driven Home changes while the user is resizing."""
        if not self._live_resize_active:
            return
        # Do not rebuild layouts for every pixel. The existing hysteresis and
        # mode comparison make this a small update only when a breakpoint flips.
        self._update_home_responsive_layout(refresh_status=False)

    def _apply_home_resize_update(self) -> None:
        """Retarget the drawer and reflow once the native interactive resize has ended."""
        if self._live_resize_active:
            return
        animation = self._logs_animation
        animation_running = (
            animation is not None
            and animation.state() == QAbstractAnimation.State.Running
        )
        if getattr(self, "logs_open", False) or animation_running:
            self._sync_logs_overlay_mode()
        self._update_home_responsive_layout()

        target_width = (
            (self._logs_overlay_width or self._logs_last_docked_width or self._logs_drawer_width())
            if getattr(self, "logs_open", False) and self._logs_overlay_mode else
            self._logs_drawer_width() if getattr(self, "logs_open", False) else 0
        )
        animation = self._logs_animation
        if (
            animation is not None
            and animation.state() == QAbstractAnimation.State.Running
        ):
            # Keep an in-flight transition smooth while updating its destination
            # to the latest window size; do not stop/recreate it on every resize.
            if self._logs_overlay_mode and self._logs_animation_property == b"geometry":
                # Retarget only the height; keep the frozen overlay width.
                animation.setEndValue(
                    QRect(0, 0, target_width, max(0, int(self.height())))
                )
                return
            if not self._logs_overlay_mode and self._logs_animation_property == b"maximumWidth":
                animation.setEndValue(target_width)
                self._logs_last_docked_width = target_width if self.logs_open else self._logs_last_docked_width
                return

        if not self.logs_open:
            return
        if self._logs_overlay_mode:
            target_geometry = QRect(
                0, 0, target_width, max(0, int(self.height()))
            )
            if self.logs_widget.geometry() != target_geometry:
                self.logs_widget.setGeometry(target_geometry)
                self.logs_widget.raise_()
        elif self.logs_widget.maximumWidth() != target_width:
            self.logs_widget.setMaximumWidth(target_width)
            if self.logs_open:
                self._logs_last_docked_width = target_width

    def set_live_resize_active(self, active: bool) -> None:
        """Keep Home's compact layout synchronized throughout native resizing."""
        active = bool(active)
        if active == self._live_resize_active:
            return

        resize_timer = getattr(self, "_home_resize_timer", None)
        live_timer = getattr(self, "_home_live_resize_timer", None)
        self._live_resize_active = active

        button = getattr(self, "connect_btn", None)
        if button is not None:
            button.set_live_resize_active(active)

        if active:
            if resize_timer is not None:
                resize_timer.stop()
            # Apply the geometry at the start of the native loop. Subsequent
            # QResizeEvents schedule one coalesced update for the next Qt turn.
            self._apply_home_live_resize_update()
            return

        # A quick drag can finish before the queued zero-delay update runs.
        # Cancel that stale callback and apply the final native geometry through
        # the normal single-shot path immediately, rather than waiting 240 ms.
        if live_timer is not None:
            live_timer.stop()
        if resize_timer is not None:
            # Keep the normal 240 ms debounce interval unchanged for later
            # non-native/programmatic resizes.
            resize_timer.stop()
            QTimer.singleShot(0, self._apply_home_resize_update)
        else:
            self._apply_home_resize_update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Child layouts and PulseButtonHost receive every geometry change. While
        # native sizing is active, schedule a single coalesced responsive pass
        # for the next Qt event-loop turn instead of polling at a fixed rate.
        if self._live_resize_active:
            live_timer = getattr(self, "_home_live_resize_timer", None)
            if live_timer is not None:
                if not live_timer.isActive():
                    live_timer.start()
            else:
                self._apply_home_live_resize_update()
            return

        resize_timer = getattr(self, "_home_resize_timer", None)
        if resize_timer is not None:
            resize_timer.start()

    def _build_home_endpoint_card(self, title: str, key: str) -> QFrame:
        card = QFrame(self.home_content)
        card.setObjectName("homeEndpointCard")
        card.setMinimumWidth(0)
        card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        card.setMinimumHeight(0)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 7, 9, 7)
        layout.setSpacing(4)
        self._home_endpoint_card_layouts[key] = layout

        title_label = QLabel(title, card)
        title_label.setObjectName("homeEndpointTitle")
        layout.addWidget(title_label)

        values = QHBoxLayout()
        values.setContentsMargins(0, 0, 0, 0)
        values.setSpacing(10)
        self._home_endpoint_value_layouts[key] = values

        host_column = QVBoxLayout()
        host_column.setContentsMargins(0, 0, 0, 0)
        host_column.setSpacing(2)
        host_caption = QLabel("ADDRESS", card)
        host_caption.setObjectName("homeEndpointFieldLabel")
        host_column.addWidget(host_caption)

        host_button = QToolButton(card)
        host_button.setObjectName("homeEndpointPart")
        host_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        host_button.setAutoRaise(True)
        host_button.setCursor(Qt.CursorShape.PointingHandCursor)
        host_button.setMinimumWidth(84)
        host_button.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        host_button.setToolTip("Copy IP address")
        host_button.clicked.connect(
            lambda _checked=False, endpoint=key: self._copy_home_endpoint_part(endpoint, "host")
        )
        host_column.addWidget(host_button)

        port_column = QVBoxLayout()
        port_column.setContentsMargins(0, 0, 0, 0)
        port_column.setSpacing(2)
        port_caption = QLabel("PORT", card)
        port_caption.setObjectName("homeEndpointFieldLabel")
        port_column.addWidget(port_caption)

        port_button = QToolButton(card)
        port_button.setObjectName("homeEndpointPart")
        port_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        port_button.setAutoRaise(True)
        port_button.setCursor(Qt.CursorShape.PointingHandCursor)
        port_button.setMinimumWidth(48)
        port_button.setToolTip("Copy port")
        port_button.clicked.connect(
            lambda _checked=False, endpoint=key: self._copy_home_endpoint_part(endpoint, "port")
        )
        port_column.addWidget(port_button)

        copy_button = QPushButton("Copy", card)
        copy_button.setObjectName("homeEndpointCopy")
        copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_button.setFixedSize(84, 32)
        copy_button.setToolTip("Copy the complete host:port endpoint")
        copy_button.setIcon(qta.icon("fa6s.copy", color="#aab4c1"))
        copy_button.clicked.connect(
            lambda _checked=False, endpoint=key: self._copy_home_endpoint_full(endpoint)
        )

        values.addLayout(host_column, 1)
        values.addLayout(port_column, 0)
        values.addWidget(copy_button, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(values)

        copy_feedback_timer = QTimer(card)
        copy_feedback_timer.setSingleShot(True)
        copy_feedback_timer.timeout.connect(
            lambda endpoint=key: self._restore_home_endpoint_copy_button(endpoint)
        )
        self._home_endpoint_controls[key] = {
            "title": title_label,
            "host_caption": host_caption,
            "host": host_button,
            "port_caption": port_caption,
            "port": port_button,
            "copy": copy_button,
            "copy_timer": copy_feedback_timer,
        }
        return card

    @staticmethod
    def _resolve_lan_ipv4() -> str | None:
        """Find a usable physical LAN IPv4 address, never returning a wildcard or loopback."""
        try:
            import psutil

            interface_stats = psutil.net_if_stats()
            candidates: list[tuple[int, str, str]] = []
            virtual_markers = (
                "loopback", "torproxy", "sing-box", "wintun", "tun", "tap",
                "virtual", "vmware", "virtualbox", "vbox", "hyper-v", "docker",
                "wsl", "tailscale", "zerotier", "teredo", "bluetooth", "wireguard", "wg-",

            )
            preferred_markers = ("wi-fi", "wifi", "wlan", "wireless", "ethernet", "eth")
            lan_networks = tuple(
                ipaddress.ip_network(network)
                for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
            )
            for interface_name, addresses in psutil.net_if_addrs().items():
                name = str(interface_name).casefold()
                if any(marker in name for marker in virtual_markers):
                    continue
                stats = interface_stats.get(interface_name)
                if stats is not None and not bool(getattr(stats, "isup", False)):
                    continue
                for item in addresses:
                    if item.family != socket.AF_INET:
                        continue
                    try:
                        address = ipaddress.ip_address(str(item.address))
                    except ValueError:
                        continue
                    if not any(address in network for network in lan_networks):
                        continue
                    priority = 2 if any(marker in name for marker in preferred_markers) else 1
                    candidates.append((priority, name, str(address)))

            if not candidates:
                return None

            # UDP connect performs a local route lookup; it does not send a packet.
            route_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                route_socket.connect(("1.1.1.1", 53))
                route_address = str(route_socket.getsockname()[0])
                if any(address == route_address for _priority, _name, address in candidates):
                    return route_address
            except OSError:
                pass
            finally:
                route_socket.close()

            candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
            return candidates[0][2]
        except Exception:
            logger.debug("Could not determine a physical LAN IPv4 address for proxy endpoint display.", exc_info=True)
            return None

    def _refresh_home_endpoint_display(
        self, *, resolve_lan_ip: bool = True, lan_ip: str | None = None
    ) -> None:
        """Show listener endpoints, optionally resolving LAN data outside startup."""
        if not getattr(self, "_home_endpoint_controls", None):
            return
        socks_remote = bool(CONFIG.get("tor_socks_bind_all_interfaces", False))
        http_remote = bool(CONFIG.get("http_proxy_bind_all_interfaces", False))
        if socks_remote or http_remote:
            if lan_ip is None and resolve_lan_ip:
                lan_ip = self._resolve_lan_ipv4()
            elif lan_ip is None:
                lan_ip = self._home_lan_ipv4
        else:
            lan_ip = None
        endpoint_specs = (
            ("socks", socks_remote, int(self.tor_socks_port), "SOCKS5"),
            ("http", http_remote, int(self.proxy_port), "HTTP"),
        )
        for key, remote, port, label in endpoint_specs:
            host = lan_ip if remote else "127.0.0.1"
            available_host = bool(host)
            displayed_host = host or "LAN IP unavailable"
            controls = self._home_endpoint_controls[key]
            set_localized_text(controls["title"], 
                label + (" · OFF" if key == "http" and not bool(CONFIG.get("http_proxy_enabled", True)) else "")
            )
            controls["host"].setText(displayed_host)
            controls["host"].setEnabled(available_host)
            port_text = str(port) if 1 <= port <= 65535 else "—"
            controls["port"].setText(port_text)
            controls["port"].setEnabled(1 <= port <= 65535)
            controls["copy"].setEnabled(available_host and 1 <= port <= 65535)
            set_localized_tooltip(controls["host"], 
                "Copy IP address" if available_host else "No physical LAN IPv4 address was detected."
            )
            self._home_endpoint_values[key] = {
                "host": host or "",
                "port": port_text,
            }

    def refresh_home_endpoint_display(self) -> None:
        """Public hook for Settings when a listener changes between local and LAN binding."""
        # Updating a listener's bind mode must never enumerate network
        # interfaces on the GUI thread. Use the cached address and refresh it
        # asynchronously only when a LAN-bound endpoint actually needs one.
        self._refresh_home_endpoint_display(
            resolve_lan_ip=False, lan_ip=self._home_lan_ipv4
        )
        if (
            bool(CONFIG.get("tor_socks_bind_all_interfaces", False))
            or bool(CONFIG.get("http_proxy_bind_all_interfaces", False))
        ) and not self._home_lan_ipv4:
            self._start_optional_home_info_async()

    def set_port(self, port: str, value: int) -> bool:
        """Synchronize a saved listener port with every adapter that owns it.

        Changes made while a service is active are held until it has stopped;
        an already-bound socket is never presented as if it moved to the new port.
        """
        if port not in {"proxy_port", "tor_port", "control_port", "dns_port"}:
            raise ValueError(f"Unsupported listener port: {port!r}")
        try:
            selected = int(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"{port} must be an integer between 1 and 65535.") from exc
        if not 1 <= selected <= 65535:
            raise ValueError(f"{port} must be an integer between 1 and 65535.")

        busy = bool(
            getattr(self, "running", False)
            or getattr(self, "connected", False)
            or getattr(self, "_connect_operation_busy", False)
            or getattr(self, "_core_preparation_busy", False)
            or getattr(self, "_stopping", False)
        )
        if busy:
            self._pending_listener_ports[port] = selected
            return False

        ports = dict(self.listener_ports)
        ports[port] = selected
        self.listener_ports = ports
        self.proxy_port = int(ports["proxy_port"])
        self.tor_socks_port = int(ports["tor_port"])
        self.tor_control_port = int(ports["control_port"])
        self.tor_dns_port = int(ports["dns_port"])
        self.proxy.port = self.proxy_port
        self.proxy.tor_socks_port = self.tor_socks_port
        self.tor.socks_port = self.tor_socks_port
        self.tor.contorl_port = self.tor_control_port
        self.tor.control_port = self.tor_control_port
        self.tor.dns_port = self.tor_dns_port
        self._pending_listener_ports.pop(port, None)
        self._refresh_home_endpoint_display(
            resolve_lan_ip=False,
            lan_ip=getattr(self, "_home_lan_ipv4", None),
        )
        return True

    def _apply_pending_listener_ports(self) -> None:
        """Apply edits deferred while a listener or connection operation was active."""
        if (
            not self._pending_listener_ports
            or self.running
            or self.connected
            or self._connect_operation_busy
            or self._core_preparation_busy
            or self._stopping
        ):
            return
        pending = dict(self._pending_listener_ports)
        for port, value in pending.items():
            self.set_port(port, value)

    def _copy_home_endpoint_part(self, key: str, part: str) -> None:
        value = str(self._home_endpoint_values.get(key, {}).get(part, "") or "")
        if value:
            QApplication.clipboard().setText(value)
            copied_item = "address" if part == "host" else "port"
            self._show_home_endpoint_copy_feedback(key, copied_item=copied_item)

    def _copy_home_endpoint_full(self, key: str) -> None:
        values = self._home_endpoint_values.get(key, {})
        host = str(values.get("host", "") or "")
        port = str(values.get("port", "") or "")
        if host and port:
            QApplication.clipboard().setText(f"{host}:{port}")
            self._show_home_endpoint_copy_feedback(key)

    def _show_home_endpoint_copy_feedback(
        self, key: str, *, copied_item: str = "endpoint"
    ) -> None:
        controls = self._home_endpoint_controls.get(key, {})
        button = controls.get("copy")
        if button is None:
            return
        dark = CONFIG["mode"] == "dark"
        success = "#45c98b" if dark else "#16834f"
        set_localized_text(button, "Copied")
        button.setIcon(qta.icon("fa6s.check", color=success))
        set_localized_tooltip(button, f"{copied_item.capitalize()} copied to the clipboard")
        timer = controls.get("copy_timer")
        if timer is not None:
            timer.start(1100)

    def _restore_home_endpoint_copy_button(self, key: str) -> None:
        controls = self._home_endpoint_controls.get(key, {})
        button = controls.get("copy")
        if button is None:
            return
        muted = "#aab4c1" if CONFIG["mode"] == "dark" else "#667386"
        set_localized_text(button, "Copy")
        button.setIcon(qta.icon("fa6s.copy", color=muted))
        button.setToolTip("Copy the complete host:port endpoint")

    @staticmethod
    def _user_directories():
        """Resolve per-user paths only when a secondary action needs them."""
        from torproxy.paths import user_directories

        return user_directories()

    def _tor_service_reserved_ports(self) -> tuple[int, ...]:
        """Return configured and dynamically allocated primary Tor listener ports."""
        values = {self.tor_socks_port, self.tor_control_port, self.tor_dns_port, self.proxy_port}
        for manager in getattr(self.tor, "_backend_managers", ()):
            settings = getattr(manager, "settings", None)
            if settings is None:
                continue
            values.update((
                getattr(settings, "socks_port", None),
                getattr(settings, "control_port", None),
                getattr(settings, "dns_port", None),
            ))
        return tuple(sorted({int(value) for value in values if value}))

    def _tor_service_reserved_paths(self) -> tuple[Path, ...]:
        """Keep independent profiles away from every primary Tor worker's state and logs."""
        directories = self._user_directories()
        return (
            directories.data / "tor",
            directories.data / "tor-workers",
            directories.logs / "tor.log",
            directories.logs / "tor-workers",
        )

    def _build_tor_service_settings(self, profile: dict) -> TorSettings:
        """Build an isolated manager configuration from a persisted profile."""
        from torproxy.service_credentials import read_upstream_credentials
        from torproxy.tor_manager import TorManagerError, TorSettings

        selected_bundle_version = str(profile.get("tor_bundle_version") or "").strip()
        if selected_bundle_version:
            from updater import resolve_verified_bundle

            executable, bundle_root = resolve_verified_bundle(selected_bundle_version)
            geoip_path = bundle_root / "data" / "geoip"
            geoip6_path = bundle_root / "data" / "geoip6"
        else:
            if not self.tor.path_set or not self.tor.tor_path:
                self.tor.update_path(CONFIG["tor_path"])
            if not self.tor.path_set or not self.tor.tor_path:
                raise TorManagerError(
                    "A compatible Tor Expert Bundle must be installed or selected for this Custom Tor profile."
                )
            executable = Path(self.tor.tor_path)
            geoip_path = Path(self.tor.geoip_path) if self.tor.geoip_path else None
            geoip6_path = Path(self.tor.geoip6_path) if self.tor.geoip6_path else None

        use_primary_bridges = bool(profile.get("use_primary_bridges", False))
        builtin_bridge_config = None
        builtin_bridge = "snowflake"
        if use_primary_bridges:
            primary_options = CONFIG.primary_bridge_options()
            bridge_mode = str(primary_options["bridge_mode"])
            bridges_enabled = bool(primary_options["bridges_enabled"])
            bridges = str(primary_options["bridges"] or "")
            builtin_bridge = str(primary_options["builtin_bridge"] or "snowflake")
            if bridge_mode == "builtin":
                from torproxy.builtin_bridges import BuiltinBridgeError, load_builtin_bridge
                try:
                    builtin_bridge_config = load_builtin_bridge(Path(executable), builtin_bridge)
                except BuiltinBridgeError as exc:
                    raise TorManagerError(str(exc)) from exc
        else:
            bridges_enabled = bool(profile.get("bridge_enabled", False))
            bridges = str(profile.get("bridges") or "")
            bridge_mode = "custom" if bridges_enabled else "direct"
        data_directory_value = profile.get("data_directory")
        dns_port_value = profile.get("dns_port")
        proxy_type = str(profile.get("upstream_proxy_type", "none"))
        credentials = (
            read_upstream_credentials(str(profile["id"]))
            if proxy_type != "none"
            else {"upstream_proxy_username": "", "upstream_proxy_password": ""}
        )
        return TorSettings(
            executable=Path(executable),
            socks_port=int(profile["socks_port"]),
            control_port=int(profile["control_port"]),
            dns_port=int(dns_port_value) if dns_port_value not in (None, 0, "") else None,
            data_directory=Path(data_directory_value).expanduser() if data_directory_value else None,
            geoip_path=geoip_path,
            geoip6_path=geoip6_path,
            bridges_enabled=bridges_enabled,
            bridges=bridges,
            bridge_mode=bridge_mode,
            builtin_bridge=builtin_bridge,
            builtin_bridge_config=builtin_bridge_config,
            bridge_source="main" if use_primary_bridges else ("custom" if bridges_enabled else "direct"),
            # Legacy custom profiles inherited these two values from Main Tor.
            max_circuit_dirtiness_seconds=int(profile.get("max_circuit_dirtiness_seconds", self.tor.MaxCircuitDirtiness)),
            new_circuit_period_seconds=int(profile.get("new_circuit_period_seconds", self.tor.NewCircuitPeriod)),
            startup_timeout_seconds=float(profile.get("startup_timeout_seconds", 180)),
            shutdown_timeout_seconds=float(profile.get("shutdown_timeout_seconds", 5)),
            client_use_ipv4=bool(profile.get("client_use_ipv4", True)),
            client_use_ipv6=bool(profile.get("client_use_ipv6", True)),
            upstream_proxy_type=proxy_type,
            upstream_proxy_host=str(profile.get("upstream_proxy_host") or ""),
            upstream_proxy_port=int(profile.get("upstream_proxy_port", 1080)),
            upstream_proxy_username=credentials["upstream_proxy_username"],
            upstream_proxy_password=credentials["upstream_proxy_password"],
            webtunnel_sni_imitation=str(CONFIG["webtunnel_sni_imitation"] or ""),
            webtunnel_use_default_tls=bool(CONFIG["webtunnel_use_default_tls"]),
        )

    def _register_tor_service_profile(self, profile: dict, *, pool=None):
        """Register one persisted profile in the application-owned service pool."""
        service_pool = pool or self._ensure_tor_service_pool()
        service_id = str(profile["id"])
        manager = service_pool.register(service_id, self._build_tor_service_settings(profile))
        self.tor_service_profile_errors.pop(service_id, None)
        return manager

    def _ensure_tor_service_pool(self) -> TorServicePool:
        """Create the pool once and restore saved profiles without failing app startup."""
        from torproxy.service_pool import TorServicePool
        from torproxy.tor_manager import TorManagerError

        with self._tor_service_pool_lock:
            configured_workers = max(1, min(8, int(CONFIG["tor_service_workers"] or 4)))
            if self.tor_service_pool is not None:
                self.tor_service_pool.set_max_workers(configured_workers)
                return self.tor_service_pool

            if not self.tor.path_set or not self.tor.tor_path:
                self.tor.update_path(CONFIG["tor_path"])
            if not self.tor.path_set or not self.tor.tor_path:
                raise TorManagerError(
                    "No compatible Tor executable is available. Install or select a Tor Expert Bundle first."
                )

            pool = TorServicePool(
                reserved_ports=self._tor_service_reserved_ports(),
                reserved_paths=self._tor_service_reserved_paths(),
                max_workers=configured_workers,
            )
            self.tor_service_pool = pool
            self.tor_service_profile_errors = {}
            for profile in CONFIG["tor_services"] or []:
                try:
                    self._register_tor_service_profile(profile, pool=pool)
                except Exception as exc:
                    service_id = str(profile.get("id", "unknown"))
                    self.tor_service_profile_errors[service_id] = f"{type(exc).__name__}: {exc}"
                    logger.warning(
                        "Could not restore isolated Tor service '%s': %s", service_id, exc
                    )
            return pool

    def _sync_bridge_editor(self, bridge_text: str):
        """Reflect automatically pruned bridge records in the editor and its cards."""
        owner = self._parent
        if owner is None:
            return
        editor = owner.findChild(QWidget, "bridgeRecordsInput")
        if editor is not None and hasattr(editor, "setPlainText"):
            if editor.toPlainText() != bridge_text:
                was_blocked = editor.blockSignals(True)
                try:
                    editor.setPlainText(bridge_text)
                finally:
                    editor.blockSignals(was_blocked)

        # The editor was changed with signals blocked to avoid an intermediate
        # write of stale/partial text. Now run the Settings transaction once so
        # its saved-record snapshot, copy/remove cards and status labels match
        # the bridge list that TorRunner actually retained.
        settings_page = getattr(owner, "settingWidget", None)
        refresh = getattr(settings_page, "set_bridges", None)
        if callable(refresh):
            refresh()

    def open_tor_log_dialog(self):
        """Open a live, paginated view of the actual managed Tor log file."""
        from ui_.window.tor_log_dialog import TorLogDialog

        manager = getattr(self.tor, "manager", None)
        path = getattr(manager, "log_path", None) or (self._user_directories().logs / "tor.log")
        dialog = TorLogDialog(self, path, manager=manager)
        dialog.exec()

    def change_data_usage(self):
        """Schedule a non-blocking refresh of this month's SQLite traffic total."""
        if self._monthly_traffic_worker is not None or not hasattr(self, "thread_pool"):
            return
        worker = Worker(self._read_monthly_traffic_worker)
        worker.signals.finished.connect(self._on_monthly_traffic_finished)
        worker.signals.error.connect(self._on_monthly_traffic_failed)
        self._monthly_traffic_worker = worker
        self.thread_pool.start(worker)

    @staticmethod
    def _read_monthly_traffic_worker() -> str:
        """Open and close the read-only traffic store on the worker's own thread."""
        from torproxy.traffic_history import TrafficHistoryStore

        history_store = TrafficHistoryStore(initialize=False)
        try:
            return str(_monthly_traffic_bytes(history_store))
        finally:
            history_store.close()

    def _on_monthly_traffic_finished(self, result: str) -> None:
        self._monthly_traffic_worker = None
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            return
        try:
            monthly_bytes = max(0, int(result or 0))
        except (TypeError, ValueError, OverflowError):
            logger.warning("The monthly traffic worker returned an invalid total: %r", result)
            return
        set_localized_text(
            self.lbl_data_usage,
            f"Monthly traffic  ·  {monthly_bytes / 1024**2:.2f} MiB",
        )

    def _on_monthly_traffic_failed(self, error: str) -> None:
        self._monthly_traffic_worker = None
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            return
        logger.debug("Could not refresh monthly proxy traffic history: %s", error)

    def traffic_direction_snapshot(self) -> dict[str, int]:
        """Return cumulative TorProxy traffic counters for the app-level sampler."""
        if not self._runtime_controllers_ready:
            return {"upload": 0, "download": 0}
        try:
            from proxy import get_traffic_direction_snapshot

            snapshot = get_traffic_direction_snapshot()
        except Exception:
            logger.debug("Could not read cumulative traffic counters.", exc_info=True)
            snapshot = {}
        result = {}
        for direction in ("upload", "download"):
            try:
                result[direction] = max(0, int(snapshot.get(direction, 0)))
            except (TypeError, ValueError, OverflowError):
                result[direction] = 0
        return result

    def open_statistics_page(self):
        owner = self._parent
        show_statistics = getattr(owner, "_show_statistics", None)
        if callable(show_statistics):
            show_statistics()

    def open_custom_tor_page(self):
        owner = self._parent
        show_custom_tor = getattr(owner, "_show_custom_tor", None)
        if callable(show_custom_tor):
            show_custom_tor()

    def open_developer_tor_page(self):
        owner = self._parent
        show_page = getattr(owner, "_show_developer_tor", None)
        if callable(show_page):
            show_page()

    def _build_developer_tor_settings(self) -> TorSettings:
        """Build an isolated Developer Tor configuration from its own saved preferences."""
        from torproxy.bridges import parse_bridge_text
        from torproxy.ports import ephemeral_loopback_port
        from torproxy.tor_manager import TorManagerError, TorSettings

        if not self.tor.path_set or not self.tor.tor_path:
            self.tor.update_path(CONFIG["tor_path"])
        if not self.tor.path_set or not self.tor.tor_path:
            raise TorManagerError(
                "Install or select a compatible Tor Expert Bundle before starting Developer Tor."
            )
        preferences = dict(CONFIG["developer_tor_settings"] or {})
        bridge_source = str(preferences.get("bridge_mode", "direct"))
        bridge_mode = "direct"
        builtin_bridge = "snowflake"
        builtin_bridge_config = None
        bridges = ""
        bridges_enabled = False
        if bridge_source == "main":
            primary_options = CONFIG.primary_bridge_options()
            if not primary_options["bridges_enabled"]:
                raise TorManagerError(
                    "Developer Tor is set to use Main Tor bridges, but bridge mode is disabled in Settings → Bridges."
                )
            bridge_mode = str(primary_options["bridge_mode"])
            bridges_enabled = bool(primary_options["bridges_enabled"])
            bridges = str(primary_options["bridges"] or "")
            builtin_bridge = str(primary_options["builtin_bridge"] or "snowflake")
            if bridge_mode == "builtin":
                from torproxy.builtin_bridges import BuiltinBridgeError, load_builtin_bridge
                try:
                    builtin_bridge_config = load_builtin_bridge(
                        Path(self.tor.tor_path),
                        builtin_bridge,
                    )
                except BuiltinBridgeError as exc:
                    raise TorManagerError(str(exc)) from exc
        elif bridge_source == "custom":
            bridge_mode = "custom"
            bridges = str(preferences.get("bridges") or "")
            bridges_enabled = True
        elif bridge_source != "direct":
            raise TorManagerError("Unknown Developer Tor bridge mode.")

        if bridge_mode == "custom":
            parsed = parse_bridge_text(bridges)
            if parsed.invalid_records or not parsed.records:
                details = " ".join(parsed.errors[:3]) or "No valid bridge records were found."
                raise TorManagerError("Developer Tor Bridge configuration is invalid: " + details)
            bridges = "\n".join(parsed.records)

        # Credentials are read from a separate, permission-restricted file;
        # they are never persisted in config.json or included in routine logs.
        proxy_type = str(preferences.get("upstream_proxy_type", "none"))
        credentials = (
            self._ensure_onion_hosting_manager().network_proxy_credentials()
            if proxy_type != "none"
            else {"upstream_proxy_username": "", "upstream_proxy_password": ""}
        )
        # Reuse the lazy per-user directory resolver shared with Custom Tor.
        # Calling user_directories() directly here leaves the name undefined in
        # this module and crashes Developer Tor before its manager can start.
        directories = self._user_directories()
        return TorSettings(
            executable=Path(self.tor.tor_path),
            socks_port=0,
            control_port=ephemeral_loopback_port(),
            dns_port=None,
            data_directory=directories.data / "developer-tor",
            geoip_path=Path(self.tor.geoip_path) if self.tor.geoip_path else None,
            geoip6_path=Path(self.tor.geoip6_path) if self.tor.geoip6_path else None,
            bridges_enabled=bridges_enabled,
            bridges=bridges,
            bridge_mode=bridge_mode,
            builtin_bridge=builtin_bridge,
            builtin_bridge_config=builtin_bridge_config,
            bridge_source=bridge_source,
            webtunnel_sni_imitation=str(preferences.get("webtunnel_sni_imitation") or ""),
            webtunnel_use_default_tls=bool(preferences.get("webtunnel_use_default_tls", True)),
            max_circuit_dirtiness_seconds=int(preferences.get("max_circuit_dirtiness_seconds", 600)),
            new_circuit_period_seconds=int(preferences.get("new_circuit_period_seconds", 60)),
            startup_timeout_seconds=float(preferences.get("startup_timeout_seconds", 180)),
            shutdown_timeout_seconds=float(preferences.get("shutdown_timeout_seconds", 5)),
            client_use_ipv4=bool(preferences.get("client_use_ipv4", True)),
            client_use_ipv6=bool(preferences.get("client_use_ipv6", True)),
            upstream_proxy_type=proxy_type,
            upstream_proxy_host=str(preferences.get("upstream_proxy_host") or ""),
            upstream_proxy_port=int(preferences.get("upstream_proxy_port", 1080)),
            upstream_proxy_username=credentials["upstream_proxy_username"],
            upstream_proxy_password=credentials["upstream_proxy_password"],
            log_path=directories.logs / "developer-tor" / "tor.log",
        )

    def _ensure_onion_hosting_manager(self) -> OnionHostingManager:
        """Keep Developer Tor owned by Home so hiding the window never stops hosting."""
        from torproxy.onion_hosting import OnionHostingManager

        manager = getattr(self, "onion_hosting_manager", None)
        if manager is None:
            manager = OnionHostingManager(self._build_developer_tor_settings)
            self.onion_hosting_manager = manager
        try:
            from proxy import set_local_onion_target_resolver

            set_local_onion_target_resolver(manager.resolve_local_public_target)
        except Exception:
            # Onion Hosting must remain usable even if the optional local shortcut
            # cannot be registered; requests then retain the normal Tor route.
            logger.exception("Could not register the local public Onion Service resolver.")
        return manager

    def open_browser_dialog(self):
        """Keep the Home action highlighted for exactly as long as its dialog is open."""
        button = self.btn_open_browser
        if (
            not self.running
            or not self.connected
            or not bool(CONFIG["http_proxy_enabled"])
            or not bool(getattr(self.proxy, "is_running", False))
        ):
            button.setChecked(False)
            self.logs_widget.update_log(
                "Open Browser is unavailable until Tor bootstrap and the local HTTP proxy are ready."
            )
            return
        try:
            from ui_.window.open_browser_dialog import OpenBrowserDialog

            dialog = OpenBrowserDialog(self, proxy_port=int(self.proxy.port))
            button.setChecked(True)
            dialog.exec()
        except Exception as exc:
            logger.exception("Could not open the browser chooser.")
            QMessageBox.warning(self, "Open Browser", str(exc))
        finally:
            button.setChecked(False)

    def whatismyip_clicked(self):
        if self._exit_ip_check_busy:
            return
        if not self.running or not self.connected:
            set_localized_text(self.tor_ip_label, "Unavailable · Tor is not ready")
            logger.info("Exit-IP check ignored because Tor is not in the verified connected state.")
            return
        if not bool(CONFIG["http_proxy_enabled"]) or not bool(getattr(self.proxy, "is_running", False)):
            set_localized_text(self.tor_ip_label, "Unavailable · HTTP proxy is disabled")
            return

        try:
            proxy_port = int(self.proxy.port)
            if not 1 <= proxy_port <= 65535:
                raise ValueError("The local HTTP proxy port is invalid.")
            proxy_url = f"http://127.0.0.1:{proxy_port}"
            self._exit_ip_check_busy = True
            set_localized_text(self.tor_ip_label, "Checking via Tor proxy…")
            worker = Worker(self._perform_exit_ip_check, proxy_url)
            worker.signals.finished.connect(self._on_exit_ip_checked)
            worker.signals.error.connect(self._on_exit_ip_failed)
            self._exit_ip_worker = worker
            self.thread_pool.start(worker)
            logger.debug("Started exit-IP verification through the local HTTP proxy.")
        except Exception as exc:
            logger.exception("Could not start the proxied exit-IP check.")
            self._on_exit_ip_failed(f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _perform_exit_ip_check(proxy_url: str) -> str:
        """Request an exit IP through the explicit local proxy, never directly."""
        from whatismyip import what_is_my_ip

        return what_is_my_ip(proxy=proxy_url, timeout=10)

    def _finish_exit_ip_check(self):
        self._exit_ip_check_busy = False
        self._exit_ip_worker = None

    def _on_exit_ip_checked(self, result):
        try:
            address = str(result or "").strip()
            if address and address.casefold() != "none":
                set_localized_text(self.tor_ip_label, address)
                logger.info("Exit-IP verification completed through the local proxy.")
            else:
                set_localized_text(self.tor_ip_label, "Unverified")
                logger.warning("Exit-IP endpoint returned an empty response.")
        except Exception:
            logger.exception("Could not display the verified exit-IP result.")
            try:
                set_localized_text(self.tor_ip_label, "Could not display result · See Event Log")
            except RuntimeError:
                pass
        finally:
            self._finish_exit_ip_check()

    def _on_exit_ip_failed(self, error):
        message = str(error or "Unknown exit-IP verification failure.")
        timed_out = message.startswith("ProxyCheckTimeout:")
        detail = message.partition(":")[2].strip() if timed_out else message
        try:
            if timed_out:
                logger.warning(
                    "Proxied exit-IP check timed out after its automatic retry: %s",
                    detail,
                )
                set_localized_text(
                    self.tor_ip_label, "Timed out · Retry the exit-IP check"
                )
                self.logs_widget.update_log(
                    "Exit-IP check timed out after one retry through the Tor proxy. "
                    "No direct fallback was attempted. " + detail,
                    level="warning",
                )
            else:
                logger.warning("Proxied exit-IP check failed: %s", message)
                set_localized_text(
                    self.tor_ip_label, "Check failed · no direct fallback used"
                )
                self.logs_widget.update_log(
                    f"Exit-IP verification failed: {message}", level="error"
                )
        except (RuntimeError, AttributeError):
            logger.exception("Could not display the exit-IP verification failure.")
        finally:
            self._finish_exit_ip_check()

    def show_logs(self):
        opening = not self.logs_open
        self.logs_open = opening
        self.btn_log.setChecked(opening)

        # The drawer may have remained closed across several theme changes.
        # Bring it up to date before its first visible frame, not during every
        # global theme switch while its document is hidden.
        if opening:
            self.logs_widget.apply_theme(CONFIG["mode"])

        # Opening at a narrow width starts as an overlay. Crossing the width
        # breakpoint while open is handled by resizeEvent using the same path.
        if self._sync_logs_overlay_mode():
            return

        if self._logs_overlay_mode:
            if opening:
                self._logs_overlay_width = (
                    self._logs_overlay_width
                    or self._logs_last_docked_width
                    or self._logs_drawer_width()
                )
                target_width = self._logs_overlay_width
                self.logs_widget.raise_()
            else:
                target_width = 0
        else:
            target_width = self._logs_drawer_width() if opening else 0
            if opening:
                self._logs_last_docked_width = target_width
        if self._logs_overlay_mode:
            self._start_logs_animation(
                b"geometry",
                QRect(0, 0, target_width, max(0, int(self.height()))),
            )
        else:
            self._start_logs_animation(b"maximumWidth", target_width)

    def apply_theme(self, mode):
        self._apply_home_theme(mode)
        if self.logs_open:
            self.logs_widget.apply_theme(mode)

    def _apply_home_theme(self, mode=None):
        mode = mode or CONFIG["mode"]
        p = desktop_palette(mode)
        dark = mode == "dark"
        self.connect_btn.set_appearance(mode)
        border, muted, accent, connected, surface = p.border, p.muted, p.accent, p.success, p.surface
        status_button = getattr(self, "home_status_button", None)
        if status_button is not None:
            status_button.setIcon(qta.icon("fa6s.diagram-project", color=accent))
        self.connection_status_frame.set_theme_mode(mode)
        self._refresh_startup_action_icon()
        self._update_home_connection_status_icon()
        self.system_proxy_mode.set_indicator_color(p.muted)
        field, hover, text = p.field, p.hover, p.text
        home_stylesheet = f"""
            /* Home is the primary canvas; other pages can remain transparent
               and reveal the shared central surface behind the page stack. */
            QWidget#homeContent {{
                background: {p.canvas}; border: none;
            }}
            QWidget#homeStatusRow {{ background: transparent; border: none; }}
            /* These layout hosts are geometry-only. The full-size Connect
               viewport must never paint a rectangular surface around the circle. */
            QWidget#connectButtonHost,
            QWidget#homeStatusLeftSlot,
            QWidget#homeStatusActionSlot {{
                background: transparent;
                border: none;
                outline: none;
            }}
            QPushButton#homeStatusFloatingButton {{
                color: {text}; background: {surface};
                border: 1px solid {border}; border-radius: 19px;
                padding: 0 12px; font-size: 9px; font-weight: 850;
            }}
            QPushButton#homeStatusFloatingButton:hover {{
                color: {accent}; background: {hover}; border-color: {accent};
            }}
            /* This custom-painted capsule must stay transparent to QSS. Its
               rounded surface is drawn in paintEvent and needs clean corners. */
            QWidget#connectionStatusFrame {{ background: transparent; border: none; }}
            QLabel#connectionStatusIcon {{
                background: transparent; border: none; padding: 0;
            }}
            QLabel#connectionStatusText {{
                color: {muted}; background: transparent; border: none;
                padding: 0; font-size: 12px; font-weight: 750;
                letter-spacing: 0.7px;
            }}
            QLabel#connectionStatusText[dense="true"] {{
                font-size: 10px; letter-spacing: 0.3px;
            }}
            QLabel#connectionStatusText[connectionState="connected"] {{
                color: {connected}; font-size: 13px; font-weight: 850;
                letter-spacing: 0.85px;
            }}
            QLabel#connectionStatusText[connectionState="connecting"] {{
                color: {accent};
            }}
            QLabel#connectionStatusText[connectionState="disconnected"] {{
                color: {muted};
            }}
            QToolButton#startupRecoveryButton,
            QToolButton#startupBundleButton {{
                background: {field}; border: 1px solid {border};
                border-radius: 18px; padding: 0px;
            }}
            QToolButton#startupRecoveryButton:hover,
            QToolButton#startupBundleButton:hover {{
                background: {hover}; border-color: {accent};
            }}
            QToolButton#startupRecoveryButton:pressed,
            QToolButton#startupBundleButton:pressed {{
                background: {surface};
            }}
            QToolButton#startupRecoveryButton:disabled,
            QToolButton#startupBundleButton:disabled {{
                background: {field}; border-color: {border};
            }}
            QLabel#connectionStatusText[compact="true"] {{
                font-size: 11px;
            }}
            QLabel#homeMetricCaption {{
                color: {muted}; background: transparent; border: none;
                font-size: 9px; font-weight: 600; letter-spacing: 0.55px;
            }}
            QLabel#bootstrapDetail {{
                color: {muted}; background: transparent; border: none;
                font-size: 10px; font-weight: 520; padding: 0;
            }}
            QLabel#bootstrapPercent {{
                color: {accent}; background: transparent; border: none;
                font-size: 15px; font-weight: 620; padding: 0 2px;
            }}
            QLabel#trafficUsage, QLabel#proxyStatusLabel {{
                color: {muted}; background: transparent; border: none;
                font-size: 10px; font-weight: 500; padding: 0 2px;
            }}
            QWidget#systemProxyControls {{
                background: transparent; border: none;
            }}
            QWidget#homeEndpointPanel, QWidget#homeMetricsLeft,
            QWidget#homeMetricsRight {{
                background: transparent; border: none;
            }}
            QFrame#homeMetricsPanel {{
                background: {surface}; border: 1px solid {border}; border-radius: 8px;
            }}
            QFrame#homeMetricsPanel[dense="true"] {{
                border-radius: 6px;
            }}
            QFrame#homeMetricsPanel[dense="true"] QLabel#homeMetricCaption {{
                font-size: 8px;
            }}
            QFrame#homeMetricsPanel[dense="true"] QLabel#bootstrapDetail,
            QFrame#homeMetricsPanel[dense="true"] QLabel#trafficUsage {{
                font-size: 9px;
            }}
            QFrame#homeEndpointCard, QFrame#homeExitIpCard {{
                background: {surface}; border: 1px solid {border};
                border-radius: 12px;
            }}
            QLabel#homeEndpointTitle, QLabel#homeExitIpTitle {{
                color: {muted}; background: transparent; border: none;
                font-size: 9px; font-weight: 800; letter-spacing: 0.8px;
            }}
            QLabel#homeEndpointFieldLabel {{
                color: {muted}; background: transparent; border: none;
                font-size: 8px; font-weight: 750; letter-spacing: 0.6px;
            }}
            QToolButton#homeEndpointPart {{
                color: {text}; background: transparent; border: none;
                padding: 0; font-size: 12px; font-weight: 720; text-align: left;
            }}
            QToolButton#homeEndpointPart:hover {{ color: {accent}; }}
            QToolButton#homeEndpointPart:disabled {{ color: {muted}; }}
            QPushButton#homeEndpointCopy {{
                min-width: 84px; min-height: 32px; color: {text};
                background: {hover}; border: 1px solid {border};
                border-radius: 8px; padding: 0 7px;
                font-size: 10px; font-weight: 750; text-align: center;
            }}
            QPushButton#homeEndpointCopy[compact="true"] {{
                min-width: 72px; min-height: 29px; padding: 0 4px;
                font-size: 9px; text-align: center;
            }}
            QFrame#homeEndpointCard[dense="true"] QLabel#homeEndpointTitle,
            QFrame#homeExitIpCard[dense="true"] QLabel#homeExitIpTitle {{
                font-size: 8px; letter-spacing: 0.4px;
            }}
            QFrame#homeEndpointCard[dense="true"] QLabel#homeEndpointFieldLabel {{
                font-size: 7px; letter-spacing: 0.3px;
            }}
            QFrame#homeEndpointCard[dense="true"] QToolButton#homeEndpointPart {{
                font-size: 10px;
            }}
            QFrame#homeEndpointCard[dense="true"] QPushButton#homeEndpointCopy {{
                min-width: 64px; max-width: 64px;
                min-height: 24px; max-height: 24px;
                padding: 0 4px; font-size: 8px;
            }}
            QFrame#homeExitIpCard[dense="true"] QLabel#exitIpLabel {{
                font-size: 10px;
            }}
            QPushButton#homeEndpointCopy:hover {{
                background: {p.selected}; border-color: {accent};
            }}
            QPushButton#homeEndpointCopy:disabled {{
                color: {muted}; background: transparent; border-color: {border};
            }}
            QLabel#exitIpLabel {{
                color: {text}; background: transparent; border: none;
                font-size: 13px; font-weight: 680; padding: 0;
            }}
            QPushButton#statisticsLink {{
                color: {accent}; background: transparent; border: none;
                border-radius: 7px; padding: 3px 6px;
                font-size: 10px; font-weight: 620;
            }}
            QPushButton#statisticsLink:hover {{
                color: {text}; background: {hover};
            }}
            QLabel#systemProxyTitle {{
                color: {muted}; background: transparent; border: none;
                font-size: 9px; font-weight: 800; letter-spacing: 0.9px;
            }}
            QFrame#homeMetricSeparator {{
                color: {border}; background: {border};
            }}
            QComboBox#systemProxyMode {{
                min-height: 32px; padding: 0 26px 0 8px; border: 1px solid {border};
                border-radius: 9px; background: transparent; color: {text};
            }}
            QComboBox#systemProxyMode[compact="true"] {{
                min-height: 28px; padding: 0 24px 0 6px; font-size: 9px;
            }}
            QComboBox#systemProxyMode[dense="true"] {{
                min-height: 24px; padding: 0 22px 0 6px; font-size: 8px;
            }}
            QComboBox#systemProxyMode::drop-down {{
                subcontrol-origin: padding; subcontrol-position: top right;
                width: 23px; background: transparent; border: none;
            }}
            QComboBox#systemProxyMode::down-arrow {{ image: none; width: 0; height: 0; }}
            QComboBox#systemProxyMode:hover {{ border-color: {accent}; }}
            QComboBox#systemProxyMode QAbstractItemView {{
                background: {surface}; color: {text};
                selection-background-color: {p.selected}; selection-color: {text};
                outline: none; border: 1px solid {border};
            }}
            QComboBox#systemProxyMode QAbstractItemView::item {{
                background: {surface}; color: {text};
                padding: 8px 10px; min-height: 22px;
            }}
            QComboBox#systemProxyMode QAbstractItemView::item:selected {{
                background: {p.selected}; color: {text};
            }}
            QPushButton#secondaryAction {{
                min-height: 38px; max-height: 46px; padding: 0 11px;
                border-radius: 10px; background: transparent; color: {text};
                border: 1px solid {border}; font-size: 10px;
                font-weight: 700; text-align: center;
            }}
            QPushButton#secondaryAction[compact="true"] {{
                min-height: 34px; max-height: 42px;
                padding: 0 8px; font-size: 9px; border-radius: 8px;
            }}
            QPushButton#secondaryAction[dense="true"] {{
                min-height: 28px; max-height: 32px;
                padding: 0 6px; font-size: 8px; border-radius: 7px;
            }}
            QPushButton#secondaryAction:hover {{
                background: {hover}; border-color: {accent};
            }}
            QPushButton#secondaryAction:pressed {{
                background: {p.pressed}; border-color: {accent};
            }}
            QPushButton#secondaryAction:checked {{
                background: {p.selected};
                border-color: {accent}; color: {accent};
            }}
            QPushButton#secondaryAction:disabled {{
                background: {field}; color: {muted}; border-color: {border};
            }}
            QComboBox#systemProxyMode:focus {{ border-color: {accent}; }}
            QFrame#systemTunnelHint {{
                background: {surface}; border: 1px solid {border}; border-radius: 9px;
            }}
            QLabel#systemTunnelHintLabel {{
                color: {muted}; background: transparent; border: none; font-size: 10px;
            }}
            QFrame#systemTunnelHint[dense="true"] QLabel#systemTunnelHintLabel {{
                font-size: 8px;
            }}
            QPushButton#systemTunnelAction {{
                min-height: 27px; padding: 0 11px; border-radius: 7px;
                background: {p.primary}; color: #ffffff; border: 1px solid {p.primary};
                font-size: 10px; font-weight: 750;
            }}
            QPushButton#systemTunnelAction:hover {{
                background: {hover}; color: {text}; border-color: {accent};
            }}
            QPushButton#systemTunnelAction:disabled {{
                background: {field}; color: {muted}; border-color: {border};
            }}
            QPushButton#systemTunnelManage {{
                min-height: 27px; padding: 0 9px; border-radius: 7px;
                background: {field}; color: {text}; border: 1px solid {border};
                font-size: 10px; font-weight: 700;
            }}
            QPushButton#systemTunnelManage:hover {{
                background: {hover}; border-color: {accent};
            }}
            QFrame#systemTunnelHint[dense="true"] QPushButton#systemTunnelAction,
            QFrame#systemTunnelHint[dense="true"] QPushButton#systemTunnelManage {{
                min-height: 22px; max-height: 24px;
                padding: 0 7px; font-size: 8px;
            }}
        """
        # The Home page owns a nested QSS scope. Inherited rules attached to
        # ProxyWindow cannot override this child stylesheet, so keep the cached
        # dynamic palette layer on the same root as the Home-specific rules.
        # Object-name selectors above remain more specific and preserve the
        # carefully tuned Home surfaces while generic controls follow changes.
        self.home_content.setStyleSheet(
            home_stylesheet + "\n" + desktop_theme_overrides(mode)
        )
        # Reassert the geometry-only viewport contract after the Home QSS is
        # repolished. It must not acquire a rectangular background, border or
        # focus frame from the broad QWidget theme rule.
        self._home_connect_host.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._home_connect_host.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, False
        )
        self._home_connect_host.setAutoFillBackground(False)
        self._home_connect_host.update()

        # PulseButton owns its circular paint surface; never let the parent
        # stylesheet enable a rectangular styled background behind the circle.
        self.connect_btn.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.connect_btn.setAutoFillBackground(False)
        proxy_mode_icons = {
            "set": "fa6s.link",
            "unchanged": "fa6s.circle-minus",
            "clear": "fa6s.link-slash",
        }
        proxy_mode_colors = {
            "set": "#43b982" if dark else "#168653",
            "unchanged": "#94a2b5" if dark else "#758397",
            "clear": "#ff667a" if dark else "#bd3d54",
        }
        for mode, icon_name in proxy_mode_icons.items():
            item_index = self.system_proxy_mode.findData(mode)
            if item_index >= 0:
                self.system_proxy_mode.setItemIcon(
                    item_index,
                    qta.icon(icon_name, color=proxy_mode_colors[mode]),
                )

        hint_popup = getattr(self, "_system_proxy_auto_hint_popup", None)
        if hint_popup is not None and hint_popup.isVisible():
            self._show_system_proxy_auto_hint()

        icon_color = "#eff1f4" if dark else "#202832"
        self.btn_change_identity.setIcon(qta.icon("fa6s.arrows-rotate", color=icon_color))
        self.btn_log.setIcon(qta.icon("fa6s.list-ul", color=icon_color))
        self.btn_whatismyip.setIcon(qta.icon("fa6s.globe", color=icon_color))
        self.btn_open_browser.setIcon(
            qta.icon("fa6s.arrow-up-right-from-square", color=icon_color)
        )
        self.btn_system_tunnel_action.set_theme_colors(text=text, muted=muted)
        self.btn_system_tunnel_manage.setIcon(
            qta.icon("fa6s.arrow-right", color=text)
        )
        self.btn_statistics.setIcon(qta.icon("fa6s.chart-line", color=accent))
        for controls in getattr(self, "_home_endpoint_controls", {}).values():
            controls["copy"].setIcon(qta.icon("fa6s.copy", color=muted))
        self._refresh_home_status_geometry()

    def _sync_system_proxy_control_state(self) -> None:
        """Keep manual controls disabled while automatic proxy management owns them."""
        automatic = bool(CONFIG.get("system_proxy_auto", True))
        busy = bool(getattr(self, "_system_proxy_action_busy", False))
        combo = getattr(self, "system_proxy_mode", None)
        if combo is not None:
            # Keep the control clickable in automatic mode so its popup can
            # explain the active policy and offer a Settings shortcut.
            combo.setEnabled(not busy)
            set_localized_tooltip(
                combo,
                "Automatic mode sets the proxy on Tor connection and restores it on disconnect."
                if automatic else
                "Manual mode: choose Set, Do not change, or Clear to select the system proxy policy."
            )

        sync_tray = getattr(self._parent, "_sync_tray_system_proxy_actions", None)
        if callable(sync_tray):
            sync_tray()

    def _toggle_system_proxy_auto_hint(self) -> None:
        """Toggle the Auto explanation only in response to an explicit user action."""
        if not bool(CONFIG.get("system_proxy_auto", True)):
            return
        popup = self._system_proxy_auto_hint_popup
        if popup is not None and popup.isVisible():
            self._hide_system_proxy_auto_hint()
            return
        self._show_system_proxy_auto_hint()

    def _hide_system_proxy_auto_hint(self) -> None:
        """Hide the Auto explanation and synchronize the indicator/timer."""
        self._system_proxy_auto_hint_timer.stop()
        popup = self._system_proxy_auto_hint_popup
        if popup is not None and popup.isVisible():
            popup.hide()
        else:
            self.system_proxy_mode.set_popup_open(False)

    def _show_system_proxy_auto_hint(self) -> None:
        """Display or refresh the temporary menu-style Auto explanation."""
        if not bool(CONFIG.get("system_proxy_auto", True)):
            self._hide_system_proxy_auto_hint()
            return
        popup = self._system_proxy_auto_hint_popup
        if popup is None:
            combo = self.system_proxy_mode
            popup = SystemProxyAutoHintPopup(self, combo)
            popup.visibility_changed.connect(combo.set_popup_open)
            popup.dismiss_requested.connect(self._hide_system_proxy_auto_hint)
            popup.setMinimumWidth(max(230, self.system_proxy_mode.width()))
            popup_layout = QVBoxLayout(popup)
            popup_layout.setContentsMargins(13, 10, 13, 10)
            popup_layout.setSpacing(5)

            message = QLabel("Automatic mode is on.", popup)
            message.setObjectName("systemProxyAutomaticHintText")
            message.setWordWrap(True)
            popup_layout.addWidget(message)

            settings_link = QPushButton("Go to Settings", popup)
            settings_link.setObjectName("systemProxySettingsLink")
            settings_link.setFlat(True)
            settings_link.setCursor(Qt.CursorShape.PointingHandCursor)
            settings_link.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            settings_link.setAutoFillBackground(False)
            settings_link.clicked.connect(self._open_system_proxy_automatic_settings)
            popup_layout.addWidget(
                settings_link, 0, Qt.AlignmentFlag.AlignLeft
            )

            self._system_proxy_auto_hint_popup = popup
            self._system_proxy_auto_hint_message = message
            self._system_proxy_auto_hint_link = settings_link

        palette = desktop_palette(CONFIG.get("mode", "dark"))
        popup.set_palette(palette)
        self._system_proxy_auto_hint_message.setStyleSheet(
            _system_proxy_auto_hint_stylesheet(palette)
        )
        self._system_proxy_auto_hint_link.setStyleSheet(
            _system_proxy_settings_link_stylesheet(palette)
        )
        set_localized_text(
            self._system_proxy_auto_hint_message,
            "Automatic mode is on."
        )
        set_localized_text(
            self._system_proxy_auto_hint_link,
            "Go to Settings"
        )
        popup.adjustSize()

        combo = self.system_proxy_mode
        anchor = combo.mapToGlobal(QPoint(0, combo.height() + 5))
        screen = combo.screen()
        available = (
            screen.availableGeometry()
            if screen is not None
            else QApplication.primaryScreen().availableGeometry()
            if QApplication.primaryScreen() is not None
            else QRect(anchor.x(), anchor.y(), popup.width(), popup.height())
        )
        x = min(
            max(anchor.x(), available.left()),
            max(available.left(), available.right() - popup.width() + 1),
        )
        y = anchor.y()
        if y + popup.height() > available.bottom() + 1:
            y = combo.mapToGlobal(QPoint(0, -popup.height() - 5)).y()
        y = min(
            max(y, available.top()),
            max(available.top(), available.bottom() - popup.height() + 1),
        )
        # The hint is a child of this ProxyWindow page, not QMainWindow.
        # Keeping it on the active page's surface prevents the central widget
        # from covering the popup on Linux while preserving global placement.
        popup_parent = popup.parentWidget()
        popup.move(popup_parent.mapFromGlobal(QPoint(x, y)))
        popup.show()
        popup.raise_()
        self._system_proxy_auto_hint_timer.start(3000)

    def _dismiss_system_proxy_auto_hint_if_unhovered(self) -> None:
        """Keep the hint open while the pointer is over it or its ComboBox."""
        popup = self._system_proxy_auto_hint_popup
        if popup is None or not popup.isVisible():
            return
        cursor_pos = QCursor.pos()
        combo = self.system_proxy_mode
        combo_rect = QRect(combo.mapToGlobal(QPoint(0, 0)), combo.size())
        popup_rect = QRect(popup.mapToGlobal(QPoint(0, 0)), popup.size())
        if popup_rect.contains(cursor_pos) or combo_rect.contains(cursor_pos):
            self._system_proxy_auto_hint_timer.start(250)
            return
        self._hide_system_proxy_auto_hint()

    def _open_system_proxy_automatic_settings(self) -> None:
        self._hide_system_proxy_auto_hint()
        if self._parent is None:
            return

        # Settings is lazily constructed. The main window keeps this request
        # until the page exists, then opens the Proxy section and focuses the
        # automatic-management switch after that section has been initialized.
        open_subpage = getattr(self._parent, "_show_settings_subpage", None)
        if callable(open_subpage):
            open_subpage(3, "chk_system_proxy_auto")
            return

        show_settings = getattr(self._parent, "_show_setting", None)
        if callable(show_settings):
            show_settings()
        settings_page = getattr(self._parent, "settingWidget", None)
        select_proxy = getattr(settings_page, "_set_settings_page", None)
        if callable(select_proxy):
            select_proxy(3)
        preference = getattr(settings_page, "chk_system_proxy_auto", None)
        if preference is not None:
            preference.setFocus(Qt.FocusReason.OtherFocusReason)

    def set_system_proxy_automatic(self, enabled: bool) -> None:
        """Apply a newly selected automatic/manual preference without surprise cleanup."""
        enabled = bool(enabled)
        if not enabled:
            self._hide_system_proxy_auto_hint()
        unchanged_index = self.system_proxy_mode.findData("unchanged")
        if unchanged_index >= 0 and self.system_proxy_mode.currentIndex() != unchanged_index:
            self.system_proxy_mode.blockSignals(True)
            self.system_proxy_mode.setCurrentIndex(unchanged_index)
            self.system_proxy_mode.blockSignals(False)

        if enabled and self.proxy_set and (
            not self.running or not self.connected or self._stopping
        ):
            # Re-entering automatic mode while Tor is offline must not leave
            # Windows pointing at a stopped local listener.
            if not self._system_proxy_action_busy:
                self.clear_proxy_clicked(automatic=True)
            self._sync_system_proxy_control_state()
            return

        if enabled and self.proxy_set:
            # A proxy already configured by TorProxy becomes managed by the
            # automatic lifecycle; do not overwrite the saved original settings.
            self._system_proxy_set_automatic = True
        elif not enabled and not self._system_proxy_action_busy:
            # Manual mode takes ownership of the current OS state. Disabling
            # automation deliberately does not clear an already-active proxy.
            self._system_proxy_set_automatic = False

        self._sync_system_proxy_control_state()
        if enabled and self.running and self.connected and not self._stopping:
            self.set_proxy_clicked(automatic=True)
        else:
            self._update_proxy_mode_status()

    def _on_system_proxy_mode_changed(self, index):
        """Apply an immediate manual Set/Clear action when automatic mode is off."""
        mode = self.system_proxy_mode.itemData(index)
        if mode not in {"set", "unchanged", "clear"}:
            return
        if bool(CONFIG.get("system_proxy_auto", True)):
            saved_mode = str(CONFIG.get("system_proxy_mode", "unchanged"))
            saved_index = self.system_proxy_mode.findData(saved_mode)
            if saved_index >= 0 and self.system_proxy_mode.currentIndex() != saved_index:
                self.system_proxy_mode.blockSignals(True)
                self.system_proxy_mode.setCurrentIndex(saved_index)
                self.system_proxy_mode.blockSignals(False)
            self._sync_system_proxy_control_state()
            self._show_system_proxy_auto_hint()
            return

        previous_mode = str(CONFIG.get("system_proxy_mode", "unchanged"))
        try:
            CONFIG["system_proxy_mode"] = mode
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save system proxy mode.")
            previous_index = self.system_proxy_mode.findData(previous_mode)
            if previous_index >= 0:
                self.system_proxy_mode.blockSignals(True)
                self.system_proxy_mode.setCurrentIndex(previous_index)
                self.system_proxy_mode.blockSignals(False)
            QMessageBox.warning(self, "System proxy setting", str(exc))
            return

        # Manual selections are durable policy choices. While Tor is offline,
        # do not touch operating-system settings or reject the selected item;
        # the policy is evaluated when verified connectivity is established.
        connected = bool(self.running and self.connected and not self._stopping)
        if not connected:
            if mode in {"set", "clear"}:
                self.logs_widget.update_log(
                    "Saved manual system proxy policy '%s'; it will be applied when Tor reaches the verified connected state."
                    % mode
                )
            else:
                self.logs_widget.update_log(
                    "Manual system proxy mode selected; the operating-system setting was left unchanged."
                )
            self._update_proxy_mode_status()
            return

        if mode == "set":
            self.logs_widget.update_log("Manually setting the system proxy.")
            self.set_proxy_clicked(automatic=False)
        elif mode == "clear":
            self.logs_widget.update_log("Manually restoring the previous system proxy settings.")
            if self.proxy_set:
                self.clear_proxy_clicked(automatic=False)
            else:
                set_localized_text(
                    self.proxy_status_label,
                    "TorProxy has no active system proxy to restore; existing external settings were left untouched."
                )
                self._update_proxy_mode_status()
        else:
            self.logs_widget.update_log(
                "Manual system proxy mode selected; the operating-system setting was left unchanged."
            )
            self._update_proxy_mode_status()

    def _update_proxy_mode_status(self):
        mode = CONFIG.get("system_proxy_mode", "unchanged")
        automatic = bool(CONFIG.get("system_proxy_auto", True))
        if automatic:
            if self._system_proxy_action_busy:
                status = (
                    "Applying the automatic system proxy…"
                    if self._system_proxy_set_automatic else
                    "Restoring the previous system proxy settings…"
                )
            elif self.proxy_set and self.running and self.connected:
                status = "System proxy is active at 127.0.0.1:{}.".format(self.proxy.port)
            elif not bool(CONFIG.get("http_proxy_enabled", True)):
                status = (
                    "Automatic system proxy unavailable · enable the local HTTP proxy in Settings → Ports."
                )
            else:
                status = (
                    "System proxy will be set when Tor connects and restored when Tor disconnects."
                )
        elif mode == "set":
            status = (
                "System proxy is active at 127.0.0.1:{}.".format(self.proxy.port)
                if self.proxy_set else
                "Manual mode · Set system proxy will be applied when Tor connects."
            )
        elif mode == "clear":
            if self._system_proxy_action_busy:
                status = "Restoring the previous system proxy settings…"
            elif not self.running or not self.connected or self._stopping:
                status = "Manual mode · Clear system proxy will be applied when Tor connects."
            elif self._system_proxy_clear_failed:
                status = "Could not restore the previous system proxy settings."
            elif not self.proxy_set:
                status = "No TorProxy-managed system proxy is active."
            else:
                status = (
                    "Manual mode · choose Clear system proxy to restore the previous settings."
                )
        else:
            status = (
                "System proxy remains active; choose Clear to restore it manually."
                if self.proxy_set else
                "Manual mode · System proxy will be left unchanged."
            )
        set_localized_text(self.proxy_status_label, status)

    def change_identity_(self):
        if self._identity_busy or not self.connected:
            return
        self._identity_busy = True
        self.btn_change_identity.setEnabled(False)
        worker = Worker(self.change_identity)
        worker.signals.finished.connect(self._on_identity_finished)
        worker.signals.error.connect(self._on_identity_error)
        self.thread_pool.start(worker)

    def _on_identity_finished(self, result):
        self._identity_busy = False
        self.btn_change_identity.setEnabled(True)
        try:
            report = json.loads(str(result))
        except (TypeError, ValueError, json.JSONDecodeError):
            # Accept a legacy worker result during mixed-version upgrades.
            if str(result).strip().lower() == "true":
                report = {"attempted": 1, "accepted": 1, "rate_limited": [], "failed": []}
            else:
                report = {"attempted": 1, "accepted": 0, "rate_limited": [], "failed": []}

        attempted = max(0, int(report.get("attempted", 0) or 0))
        accepted = max(0, int(report.get("accepted", 0) or 0))
        rate_limited = report.get("rate_limited", [])
        failed = report.get("failed", [])
        details = []
        for item in rate_limited:
            try:
                instance = int(item.get("instance", 0))
                wait = max(0.0, float(item.get("retry_after", 0.0)))
            except (AttributeError, TypeError, ValueError, OverflowError):
                continue
            label = f"instance {instance}" if instance else "an instance"
            details.append(f"{label} rate-limited NEWNYM for about {wait:.0f}s")
        for item in failed:
            try:
                instance = int(item.get("instance", 0))
                error = str(item.get("error", "unknown error")).strip()
            except (AttributeError, TypeError, ValueError):
                continue
            label = f"instance {instance}" if instance else "an instance"
            details.append(f"{label} failed: {error[:240]}")

        if accepted:
            message = (
                f"Tor accepted NEWNYM on {accepted} of {attempted} active instance(s). "
                "Existing connections may retain their circuits; a different exit IP is not guaranteed."
            )
            if details:
                message += " " + " | ".join(details)
            self.logs_widget.update_log(message, level="success" if accepted == attempted else "warning")
            logger.info(message)
        else:
            message = f"NEWNYM was not accepted by any of the {attempted} active Tor instance(s)."
            if details:
                message += " " + " | ".join(details)
            elif report.get("error"):
                message += " " + str(report["error"])
            self.logs_widget.update_log(message, level="warning")
            logger.info(message)

    def _on_identity_error(self, error):
        self._identity_busy = False
        self.btn_change_identity.setEnabled(True)
        self.logs_widget.update_log(f"Identity request failed: {error}")
        logger.warning("Identity request failed: %s", error)

    def change_identity(self):
        if not self.connected:
            logger.warning("Identity change requested while Tor is not connected.")
            return json.dumps({
                "attempted": 0,
                "accepted": 0,
                "rate_limited": [],
                "failed": [],
                "error": "Tor is not connected.",
            })

        try:
            request_all = getattr(self.tor, "request_new_identity_report", None)
            if callable(request_all):
                report = request_all()
            else:
                # Compatibility for an older Tor adapter used by downstream code.
                wait = float(self.tor.request_new_identity())
                report = {
                    "attempted": 1,
                    "accepted": 0 if wait > 0 else 1,
                    "rate_limited": (
                        [{"instance": 1, "retry_after": wait, "status": "rate_limited"}]
                        if wait > 0 else []
                    ),
                    "failed": [],
                    "results": [],
                }
            return json.dumps(report, ensure_ascii=False)
        except Exception as exc:
            logger.warning("Tor identity request failed: %s", exc)
            raise

    def _notify_in_app(self, title: str, message: str, level: str = "info") -> bool:
        """Store a connection notification in the main window's notification bell."""
        parent = getattr(self, "_parent", None)
        notify = getattr(parent, "notify_user", None) if parent is not None else None
        if not callable(notify):
            return False
        try:
            notify(title, message, level=level)
        except Exception:
            logger.debug("Could not add an in-app notification: %s", title, exc_info=True)
            return False
        return True

    def _set_home_connected_feedback(self, connected: bool) -> bool:
        """Update Home and notify only when aggregate verified connectivity changes."""
        connected = bool(connected)
        if bool(self.connected) == connected:
            return False
        self.connected = connected
        if connected:
            self.connect_btn.set_connected(True)
            self._notify_in_app(
                "Connected to Tor",
                "Tor is connected and ready.",
            )
            # Apply the selected proxy policy on every verified transition
            # into Connected, including recoveries reported by the pool health
            # monitor (not only the bootstrap-progress callback).
            self._apply_system_proxy_mode()
        elif bool(getattr(self, "running", False)) and not bool(
            getattr(self, "_stopping", False)
        ):
            # Losing egress is not a stopped service. Keep the primary action
            # in an explicit reconnecting state so its click still means Stop.
            self.connect_btn.set_reconnecting()
        else:
            self.connect_btn.set_connected(False)
        parent = getattr(self, "_parent", None)
        if connected and parent is not None:
            is_hidden = bool(parent.isHidden() or parent.isMinimized())
            notify = getattr(parent, "_notify", None)
            if is_hidden and callable(notify):
                notify("Connection established", "Tor is connected")
        return True

    def _refresh_bootstrap_text(self) -> None:
        """Elide the live bootstrap detail to the width available in Home metrics."""
        label = getattr(self, "lbl_bootstrap_text", None)
        if label is None:
            return
        full_text = str(getattr(self, "_bootstrap_full_text", "") or "")
        display_text = (
            translate_text(full_text, str(CONFIG.get("language", "en")))
            if full_text else ""
        )
        available = max(0, label.contentsRect().width())
        if available <= 0:
            rendered = display_text
        else:
            rendered = QFontMetrics(label.font()).elidedText(
                display_text, Qt.TextElideMode.ElideRight, available
            )
        if label.text() != rendered:
            label.setText(rendered)
        # The Persian runtime translator repaints managed labels from their
        # stored source text. Keep that source synchronized with the current
        # Tor phase; otherwise every Paint event restores the constructor's
        # stale "Not connected" caption over live bridge/bootstrap updates.
        setattr(label, "_torproxy_i18n_managed_text", True)
        setattr(label, "_torproxy_i18n_source_text", full_text)
        setattr(label, "_torproxy_i18n_rendered_text", rendered)
        label.setToolTip(display_text)
        setattr(label, "_torproxy_i18n_source_toolTip", full_text)
        setattr(label, "_torproxy_i18n_rendered_toolTip", display_text)

    def dataValueChanged(self, v):
        raw_value = str(v or "").strip()
        detail, separator, percentage = raw_value.rpartition(" ")
        if not separator:
            detail, percentage = "", raw_value
        is_progress = percentage.endswith("%") and percentage[:-1].isdigit()
        if not is_progress:
            # Phase messages (for example bridge health or instance retries)
            # update the description only. Keep the last real bootstrap
            # percentage visible so the progress indicator never blinks away.
            if raw_value:
                self._bootstrap_full_text = raw_value
                self._refresh_bootstrap_text()
                self.logs_widget.update_log(raw_value, level="info")
            return
        progress = max(0, min(100, int(percentage[:-1])))
        # Primary Tor workers report independently, and their callbacks can
        # arrive out of order. Keep the highest numeric percentage for this
        # connection attempt so a slower worker cannot move Home backwards.
        displayed_percentage = str(self.lbl_percent.text() or "").strip()
        displayed_number = (
            displayed_percentage[:-1]
            if displayed_percentage.endswith("%")
            else ""
        )
        if displayed_number.isdigit() and progress < int(displayed_number):
            return

        self._bootstrap_full_text = detail.strip() or (
            "Bootstrap complete" if progress >= 100 else "Connecting to Tor…"
        )
        self._refresh_bootstrap_text()
        self.lbl_percent.setText(f"{progress}%")
        if progress == 100:
            manager = getattr(self.tor, "manager", None)
            manager_state = getattr(manager, "state", None) if manager is not None else None
            manager_state = str(getattr(manager_state, "value", manager_state)).lower()
            if getattr(self.tor, "state", "") != "READY" or manager_state != "ready":
                # TorManager already verifies its authenticated ControlPort and
                # SOCKS listener before emitting READY. Ignore stale/early 100%
                # updates rather than opening a second ControlPort session whose
                # transient authentication failure could tear down a healthy Tor.
                self.logs_widget.update_log(
                    "Ignored a stale 100% bootstrap update because Tor's verified READY state is not active.",
                    level="warning",
                )
                self.lbl_percent.setText(f"{progress}%")
                return

            self._set_home_connected_feedback(True)
            self._set_home_status_text("CONNECTED TO TOR")
            self.set_btn_status_style("connected")
            self._update_proxy_buttons()
            self._update_tunnel_hint()
            tunnel_page = getattr(self._parent, "tunnel_window", None)
            refresh_tunnel_page = getattr(tunnel_page, "_refresh_state", None)
            if callable(refresh_tunnel_page):
                refresh_tunnel_page()
            self._refresh_http_proxy_settings()
            self.timer_data_usage.start()

    def _on_tor_pool_health_changed(self, health):
        """Reflect the number of verified primary Tor backends on the Home page."""
        if not isinstance(health, dict) or not self.running or self._stopping:
            return
        try:
            ready = max(0, int(health.get("ready_instances", 0)))
            total = max(0, int(health.get("total_instances", 0)))
        except (TypeError, ValueError):
            return

        if ready:
            # The health signal can fire for each worker and each quality update.
            # Only a 0 -> 1+ transition should replay the Connected acknowledgement;
            # losing/recovering one backend while another is healthy must not flash it.
            self._set_home_connected_feedback(True)
            self.failed = False
            if total > 0 and ready < total:
                self._set_home_status_text(f"CONNECTED · {ready}/{total} TOR INSTANCES READY")
            else:
                self._set_home_status_text("CONNECTED TO TOR")
            self.set_btn_status_style("connected")
        elif self.connected:
            # A complete backend outage may be temporary while the supervisor
            # restarts an instance. Keep the gateway alive and show reconnecting
            # instead of tearing the whole pool down immediately.
            self._set_home_connected_feedback(False)
            self._set_home_status_text("TOR INSTANCES RECONNECTING…")
            self.set_btn_status_style("connecting")

        self._update_proxy_buttons()
        self._refresh_http_proxy_settings()
        self._update_tunnel_hint()
        tunnel_page = getattr(self._parent, "tunnel_window", None)
        refresh_tunnel_page = getattr(tunnel_page, "_refresh_state", None)
        if callable(refresh_tunnel_page):
            refresh_tunnel_page()

    def _on_tor_failed(self, message):
        self.failed = True
        self.logs_widget.update_log(f"Tor supervisor reported a failure: {message}")
        logger.error("Tor supervisor failed: %s", message)
        if self._parent is not None and hasattr(self._parent, "notify_user"):
            self._parent.notify_user("Tor startup failed", str(message), level="warning")

        runner = self.tor
        backend_managers = tuple(getattr(runner, "_backend_managers", ()) or ())
        gateway = getattr(runner, "_gateway", None)
        supervisor = getattr(runner, "thread", None)
        backend_workers = tuple(getattr(runner, "_backend_threads", ()) or ())
        tor_resources_owned = bool(
            backend_managers
            or gateway is not None
            or (supervisor is not None and supervisor.is_alive())
            or any(
                getattr(worker, "ident", None) is not None
                and worker.is_alive()
                for worker in backend_workers
            )
        )
        if self.running or tor_resources_owned:
            self._request_stop_services(final_status="TOR STARTUP FAILED · SEE EVENT LOG")
        else:
            self.connect_btn.set_connected(False)
            self._set_home_status_text("TOR STARTUP FAILED · SEE EVENT LOG")
            self.set_btn_status_style("disconnected")

        self._update_proxy_buttons()
        self._update_tunnel_hint()
        tunnel_page = getattr(self._parent, "tunnel_window", None)
        refresh_tunnel_page = getattr(tunnel_page, "_refresh_state", None)
        if callable(refresh_tunnel_page):
            refresh_tunnel_page()
        if self._parent is not None and hasattr(self._parent, "_show_home"):
            self._parent._show_home()
        if not self.logs_open:
            self.show_logs()
    def _reset_bootstrap_display(self) -> None:
        """Restore the idle Home metric and clear the previous session's progress value."""
        self._bootstrap_full_text = "Not connected"
        data = getattr(self, "data", None)
        if data is not None and data.value:
            data.value = ""
        if hasattr(self, "lbl_percent"):
            self.lbl_percent.setText("")
        self._refresh_bootstrap_text()

    def _on_services_stopped(self, result: str) -> None:
        payload = {}
        try:
            payload = json.loads(result)
            messages = payload.get("messages", []) if isinstance(payload, dict) else []
        except (TypeError, ValueError):
            messages = [str(result)]
        for message in messages:
            self.logs_widget.update_log(str(message))

        proxy_restore = payload.get("proxy_restore") if isinstance(payload, dict) else None
        if isinstance(proxy_restore, dict) and (
            proxy_restore.get("success")
            or proxy_restore.get("proxy_still_points_to_torproxy") is False
        ):
            self.proxy_set = False
            self._system_proxy_route_may_use_local_listener = False
            self._system_proxy_clear_failed = False
            self._system_proxy_is_cleared = not bool(proxy_restore.get("success"))

        self.running = False
        self.connected = False
        self._stopping = False
        self._disconnect_worker = None
        self._apply_pending_listener_ports()
        self._reset_bootstrap_display()
        self._set_home_status_text(self._disconnect_final_status)
        self.set_btn_status_style("disconnected")
        self.connect_btn.set_connected(False)
        self._set_connect_enabled(True)
        self.timer_data_usage.stop()
        self._update_proxy_buttons()
        self._update_proxy_mode_status()
        self._refresh_http_proxy_settings()
        self._update_tunnel_hint()

        shutdown_requested = bool(
            self._parent is not None
            and getattr(self._parent, "_shutdown_in_progress", False)
        )
        if shutdown_requested and (
            self.proxy_set or self._system_proxy_action_busy
        ):
            # Exit always restores a proxy snapshot, regardless of Auto/Manual
            # mode. This also covers Exit arriving after the main disconnect
            # worker already passed its earlier restore-proxy checkpoint.
            self._proxy_clear_waiting_for_shutdown = True
            if self.proxy_set and not self._system_proxy_action_busy:
                self.clear_proxy_clicked(automatic=True)
            # If Set/Clear is already in flight, its completion callback owns
            # cleanup and starts the final independent Tor shutdown stage.
            return

        if bool(CONFIG.get("system_proxy_auto", True)) and (
            self.proxy_set or self._system_proxy_action_busy
        ):
            if self.proxy_set and not self._system_proxy_action_busy:
                self.clear_proxy_clicked(automatic=True)

        if shutdown_requested:
            self._start_application_exit_tor_cleanup()

    def _on_services_stop_cancelled(self, reason: str) -> None:
        """Restore the connected UI when the user declines the elevated cleanup prompt."""
        self._stopping = False
        self._disconnect_worker = None
        self.connect_btn.set_connected(bool(self.connected))
        self._set_connect_enabled(True)
        self._set_home_status_text(
            "DISCONNECT CANCELLED · SERVICES STILL RUNNING"
            if self.running else "DISCONNECT CANCELLED"
        )
        self.set_btn_status_style("connected" if self.connected else "disconnected")
        self.logs_widget.update_log(
            "Disconnect cancelled; the services and system-tunnel state were left unchanged. "
            + str(reason or ""),
            level="info",
        )
        self._update_proxy_buttons()
        self._update_tunnel_hint()

        if self._parent is not None and getattr(self._parent, "_shutdown_in_progress", False):
            self._parent._on_proxy_shutdown_complete(
                False,
                "Administrator approval was cancelled. TorProxy remains open and running.",
            )

    def _on_services_stop_failed(self, error: str) -> None:
        detail = str(error or "Unknown disconnect error.")
        manager = getattr(self.tor, "manager", None)
        backend_managers = tuple(getattr(self.tor, "_backend_managers", ()) or ())
        if not backend_managers and manager is not None:
            backend_managers = (manager,)

        tor_process_active = False
        tor_ready = False
        for current in backend_managers:
            process = getattr(current, "process", None)
            identity_getter = getattr(current, "process_identity_snapshot", None)
            identity_available = callable(identity_getter)
            process_verified = False
            if identity_available:
                try:
                    identity = identity_getter()
                    if identity:
                        process_alive = bool(identity.get("alive"))
                        process_verified = bool(identity.get("verified"))
                    else:
                        process_alive = False
                except Exception:
                    # An OS inspection error is not evidence that Tor exited.
                    process_alive = True
            elif process is not None:
                # Legacy adapters own this Popen handle directly.
                try:
                    process_alive = process.poll() is None
                    process_verified = process_alive
                except Exception:
                    process_alive = True
            else:
                process_alive = False
            tor_process_active = tor_process_active or process_alive

            manager_state = getattr(current, "state", None)
            manager_state = str(getattr(manager_state, "value", manager_state)).lower().split(".")[-1]
            tor_ready = tor_ready or (
                process_alive and process_verified and manager_state == "ready"
            )

        tor_supervisor = getattr(self.tor, "thread", None)
        tor_supervisor_active = bool(tor_supervisor is not None and tor_supervisor.is_alive())
        backend_threads_active = any(
            getattr(worker, "is_alive", lambda: False)()
            for worker in tuple(getattr(self.tor, "_backend_threads", ()) or ())
        )
        monitors_active = bool(getattr(self.tor, "_backend_event_monitors", {}))

        gateway = getattr(self.tor, "_gateway", None)
        gateway_thread = getattr(gateway, "_thread", None) if gateway is not None else None
        gateway_sessions = tuple(getattr(gateway, "_session_threads", ()) or ()) if gateway is not None else ()
        gateway_active = bool(
            gateway is not None
            and (
                getattr(gateway, "running", False)
                or (gateway_thread is not None and gateway_thread.is_alive())
                or any(worker.is_alive() for worker in gateway_sessions)
            )
        )
        tor_active = (
            tor_process_active or tor_supervisor_active or backend_threads_active
            or monitors_active or gateway_active
        )

        proxy_server = getattr(self.proxy, "server", None)
        proxy_thread = getattr(self.proxy, "thread", None)
        proxy_active = bool(
            proxy_server is not None
            or (proxy_thread is not None and proxy_thread.is_alive())
        )
        if proxy_server is not None:
            metrics = getattr(proxy_server, "client_metrics", None)
            if callable(metrics):
                try:
                    metrics = metrics()
                except Exception:
                    metrics = {"active_clients": 1}
            if isinstance(metrics, dict):
                proxy_active = proxy_active or bool(
                    metrics.get("active_clients") or metrics.get("active_operations")
                )
        self.running = tor_active or proxy_active
        self.connected = bool(tor_ready and proxy_active)
        self._stopping = False
        self._disconnect_worker = None
        if self.running:
            self.connect_btn.set_disconnect_available()
        else:
            self.connect_btn.set_connected(False)
        self._set_connect_enabled(True)

        if tor_active and proxy_active:
            status = "DISCONNECT BLOCKED · SERVICES STILL RUNNING"
        elif tor_active:
            status = "PARTIAL DISCONNECT · TOR STILL RUNNING"
        elif proxy_active:
            status = "PARTIAL DISCONNECT · LOCAL PROXY STILL RUNNING"
        else:
            status = "DISCONNECTED · CLEANUP WARNING"
        self._set_home_status_text(status)
        self.set_btn_status_style("connected" if self.connected else "disconnected")
        if not self.connected:
            self.timer_data_usage.stop()
        self.logs_widget.update_log(detail, level="error")
        self._update_proxy_buttons()
        self._update_tunnel_hint()

        if self._parent is not None and getattr(self._parent, "_shutdown_in_progress", False):
            self._parent._on_proxy_shutdown_complete(False, detail)
            return
        self._present_connection_failure(
            "Disconnect did not complete",
            detail,
            notification_message=(
                "TorProxy could not fully disconnect. Some Tor or proxy services may still be running. "
                "Open Home and the Event Log to inspect the remaining state."
            ),
        )

    def _refresh_home_status_geometry(self) -> None:
        """Reflow the status pill only when text/font changes or it no longer fits."""
        if not hasattr(self, "btn_status") or not hasattr(self, "connection_status_frame"):
            return

        home_width = max(0, self.home_content.width() or self.width())
        # The row reserves 36px on each side of the centered capsule plus two
        # 8px gaps, keeping the right-hand action outside the capsule.
        max_frame_width = 900 if home_width <= 0 else min(900, max(96, home_width - 128))
        full_text = getattr(self, "_home_status_full_text", self.btn_status.text())
        font_key = "{}|{}".format(
            self.btn_status.font().toString(), CONFIG.get("language", "en")
        )
        text_or_font_changed = (
            full_text != getattr(self, "_home_status_rendered_text", None)
            or font_key != getattr(self, "_home_status_rendered_font", None)
        )
        currently_elided = bool(
            full_text
            and getattr(self.btn_status, "_torproxy_status_text_elided", False)
        )
        must_shrink = max_frame_width < self.connection_status_frame.width()
        can_expand = (
            currently_elided
            and max_frame_width > self.connection_status_frame.width() + 16
        )
        if not (text_or_font_changed or must_shrink or can_expand):
            return

        if self.connection_status_frame.maximumWidth() != max_frame_width:
            self.connection_status_frame.setMaximumWidth(max_frame_width)
        self.connection_status_frame.set_status_text(
            self.btn_status, full_text, max_frame_width
        )
        self._home_status_rendered_text = full_text
        self._home_status_rendered_font = font_key

    def refresh_localized_geometry(self) -> None:
        """Reapply Home metric and status text after the language changes."""
        self._refresh_home_status_geometry()
        self._refresh_bootstrap_text()

    def _set_home_status_text(self, text: str) -> None:
        self._home_status_full_text = str(text or "")
        self._refresh_home_status_geometry()

    def _refresh_startup_action_icon(self) -> None:
        """Refresh both independent recovery icons using the active palette."""
        palette = desktop_palette(CONFIG.get("mode", "dark"))
        retry_button = getattr(self, "btn_retry_startup", None)
        if retry_button is not None:
            retry_button.setIcon(qta.icon("fa6s.rotate", color=palette.muted))
        bundle_button = getattr(self, "btn_install_bundle", None)
        if bundle_button is not None:
            bundle_button.setIcon(qta.icon("fa6s.download", color=palette.accent))

    def _set_startup_action_mode(self, mode: str, reason: str = "") -> None:
        """Show Retry on the left and, when needed, Install Bundle on the right."""
        mode = "install_bundle" if mode == "install_bundle" else "retry"
        self._startup_action_mode = mode
        set_localized_tooltip(self.btn_retry_startup, "Retry startup checks")
        set_localized_tooltip(
            self.btn_install_bundle, "Install a Tor Expert Bundle from Updates"
        )
        self._refresh_startup_action_icon()
        # The full diagnostic remains in Event Log. The small round controls
        # expose independent actions instead of one button changing meaning.
        self.btn_retry_startup.setVisible(bool(str(reason or "").strip()))
        self.btn_install_bundle.setVisible(mode == "install_bundle")

    def _on_startup_action_clicked(self) -> None:
        """Open the Tor Expert Bundle manager from the right-hand download action."""
        open_updates = getattr(self._parent, "_show_updater", None)
        if callable(open_updates):
            open_updates()
            return
        logger.warning("Could not open Updates from the missing Tor bundle action.")

    def _on_startup_retry_clicked(self) -> None:
        """Retry the deferred core checks from the left-hand recovery action."""
        self._start_core_preparation_async()

    def _update_home_connection_status_icon(self) -> None:
        """Show a compact, theme-aware check only for verified Tor connectivity."""
        icon_label = getattr(self, "btn_status_icon", None)
        if icon_label is None:
            return

        connected = (
            getattr(self.connection_status_frame, "_state", "disconnected")
            == "connected"
        )
        icon_label.setVisible(connected)
        if connected:
            dark = CONFIG.get("mode", "dark") == "dark"
            color = "#5bd69a" if dark else "#16834f"
            icon_label.setPixmap(
                qta.icon("fa6s.circle-check", color=color).pixmap(QSize(16, 16))
            )
        else:
            icon_label.clear()

    def set_btn_status_style(self, stmt):
        self.connection_status_frame.set_connection_state(stmt)
        self._update_home_connection_status_icon()
        self.btn_status.setProperty("connectionState", stmt)
        self.btn_status.style().unpolish(self.btn_status)
        self.btn_status.style().polish(self.btn_status)
        self.btn_status.update()
        self._refresh_home_status_geometry()
        # The status label above is the only connection guidance on Home.

    def _apply_system_proxy_mode(self):
        """Apply the saved proxy policy after verified Tor connectivity."""
        if bool(CONFIG.get("system_proxy_auto", True)):
            self.set_proxy_clicked(automatic=True)
            return

        mode = str(CONFIG.get("system_proxy_mode", "unchanged"))
        if mode == "set":
            # Manual mode still asks before replacing a different active proxy.
            self.set_proxy_clicked(automatic=False)
        elif mode == "clear":
            # Clear only a TorProxy-owned route; external proxy settings are
            # never removed just because the user selected this policy.
            if self.proxy_set:
                self.clear_proxy_clicked(automatic=False)
            else:
                self._update_proxy_mode_status()
        else:
            # "Do not change" deliberately leaves the current OS settings alone.
            self._update_proxy_mode_status()

    def _set_connect_enabled(self, enabled: bool = True) -> None:
        """Never enable Connect before every startup prerequisite has passed."""
        button = getattr(self, "connect_btn", None)
        if button is not None:
            button.setEnabled(bool(
                enabled
                and self._connect_prerequisites_ready
                and not self._connect_operation_busy
                and not self._stopping
            ))

    def _toggle(self):
        if not self._connect_prerequisites_ready:
            return
        if getattr(self, "_system_tunnel_busy", False):
            self.logs_widget.update_log(
                "Tor connect/disconnect is temporarily disabled while the system tunnel changes."
            )
            return
        with self._operation_lock:
            if self.running:
                self._request_stop_services()
                return
            if self._connect_operation_busy or self._stopping:
                return
            self._connect_operation_busy = True

        self.failed = False
        self._notify_in_app(
            "Connecting to Tor",
            "TorProxy is preparing the Tor connection.",
        )
        # A previous session may have ended at 100%; clear the source value too
        # so a later identical progress update still emits a fresh signal.
        if self.data.value:
            self.data.value = ""
        self._bootstrap_full_text = "Checking ports…"
        self.lbl_percent.setText("")
        self._refresh_bootstrap_text()
        self.connect_btn.set_connecting()
        self.connect_btn.setEnabled(False)
        self._set_home_status_text("CHECKING PORTS…")
        self.set_btn_status_style("connecting")

        worker = Worker(self._check_ports_worker)
        worker.signals.finished.connect(self._on_ports_checked)
        worker.signals.cancelled.connect(self._on_port_check_cancelled)
        worker.signals.error.connect(self._on_port_check_error)
        self.thread_pool.start(worker)
    def _on_port_check_cancelled(self, reason: str) -> None:
        """Return Home to its idle state when stale-tunnel recovery is declined."""
        with self._operation_lock:
            self._connect_operation_busy = False
        self.failed = False
        self.running = False
        self.connected = False
        self._reset_bootstrap_display()
        self.connect_btn.set_connected(False)
        self._set_connect_enabled(True)
        self._set_home_status_text("CONNECTION CANCELLED")
        self.set_btn_status_style("disconnected")
        self.logs_widget.update_log(
            "Connection cancelled; the previous system tunnel was not changed. "
            + str(reason or ""),
            level="info",
        )
        self._apply_pending_listener_ports()
        self._update_proxy_buttons()
        self._update_tunnel_hint()

    def _record_connection_failure(self, operation: str, detail) -> None:
        """Keep actionable connection errors in Event Log after dialogs close."""
        message = str(detail or "Unknown error.").strip()
        entry = f"{operation}: {message}"
        logger.error("%s", entry)
        log_widget = getattr(self, "logs_widget", None)
        if log_widget is not None:
            try:
                log_widget.update_log(entry, level="error")
            except (RuntimeError, AttributeError):
                logger.debug("Could not append a connection failure to Event Log.", exc_info=True)

    def _present_connection_failure(
        self,
        title: str,
        detail,
        *,
        critical: bool = False,
        notification_message: str | None = None,
    ) -> None:
        """Keep modal Home errors on Home; notify instead after navigation."""
        from ui_.window.feedback import notify_if_page_inactive

        message = str(detail or "Unknown connection error.")
        if notify_if_page_inactive(
            self,
            self._parent,
            title,
            notification_message or (
                "The connection attempt failed. Open Home and the Event Log to review the details."
            ),
            "warning",
        ):
            return
        if critical:
            QMessageBox.critical(self, title, message)
        else:
            QMessageBox.warning(self, title, message)

    def _on_port_check_error(self, error):
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            with self._operation_lock:
                self._connect_operation_busy = False
            return
        with self._operation_lock:
            self._connect_operation_busy = False
        self.failed = True
        self.running = False
        self.connected = False
        self._reset_bootstrap_display()
        self.connect_btn.set_connected(False)
        self._set_connect_enabled(True)
        self._set_home_status_text("CONNECTION PREFLIGHT FAILED")
        self.set_btn_status_style("disconnected")
        self._apply_pending_listener_ports()
        self._update_proxy_buttons()
        self._record_connection_failure("Connection preflight failed", error)
        self._present_connection_failure("Connection preflight", error)

    # ===== slot that runs on main thread with the result =====
    def _on_ports_checked(self, result):
        """
        result == (ok, ports, messages)
        This runs in the GUI thread so it's safe to touch UI and self.proxy/self.tor.
        """

        # An explicit Exit may start async cleanup while the preflight worker is
        # still resolving ports. Never start Tor after shutdown has been requested.
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            with self._operation_lock:
                self._connect_operation_busy = False
            return

        try:
            ok, ports, messages = json.loads(result)
        except Exception:
            ok = False
            ports = {}
            messages = [f"Invalid result from port checker: {result!r}"]

        # log messages to widget (safe in main thread)
        for m in messages:
            try:
                self.logs_widget.update_log(m)
            except Exception:
                logger.info("log: %s", m)

        if not ok:
            self._reset_bootstrap_display()
            with self._operation_lock:
                self._connect_operation_busy = False
            self.failed = True
            self.connect_btn.set_connected(False)
            self.set_btn_status_style("disconnected")
            self._set_home_status_text("PORT CHECK FAILED")
            self._set_connect_enabled(True)
            self._apply_pending_listener_ports()
            self._present_connection_failure(
                "Connection preflight",
                "\n".join(messages[-5:]) if messages else "Listener port validation failed.",
            )
            self._update_proxy_buttons()
            return

        # ok==True -> attempt to set ports and start services (on main thread)
        try:
            # Publish the exact ports that passed preflight to every runtime
            # adapter before starting either local listener or Tor.
            self.listener_ports = dict(ports)
            if "proxy_port" in ports:
                self.proxy_port = int(ports["proxy_port"])
                self.proxy.port = self.proxy_port
            if "tor_port" in ports:
                self.tor_socks_port = int(ports["tor_port"])
                self.tor.socks_port = self.tor_socks_port
                self.proxy.tor_socks_port = self.tor_socks_port
            if "control_port" in ports:
                self.tor_control_port = int(ports["control_port"])
                self.tor.contorl_port = self.tor_control_port
                self.tor.control_port = self.tor_control_port
            if "dns_port" in ports:
                self.tor_dns_port = int(ports["dns_port"])
                self.tor.dns_port = self.tor_dns_port
            # Keep any edits made after the worker's port snapshot. They are
            # intentionally applied after this connection stops, not discarded.
            self._refresh_home_endpoint_display(
                resolve_lan_ip=False, lan_ip=self._home_lan_ipv4
            )
            settings_page = getattr(self._parent, "settingWidget", None)
            sync_listener_ports = getattr(settings_page, "sync_listener_ports", None)
            if callable(sync_listener_ports):
                sync_listener_ports(ports)

            # start services (wrap try/except)
            self._set_home_status_text("CONNECTING TO TOR")
            self.set_btn_status_style("connecting")

            try:
                self.proxy.start()
            except Exception as e:
                logger.exception("proxy.start() failed: %s", e)
                raise

            try:
                self.tor.start()

            except Exception as e:
                logger.exception("tor.start() failed: %s", e)
                # if tor fails, try to stop proxy to avoid half-start
                try:
                    self.proxy.stop()
                except Exception:
                    logger.exception("Stopping proxy after tor.start failure also failed.")
                raise

            self.running = True
            self.failed = False
            # The Home action must switch to its waiting state while Tor bootstraps.
            self._update_proxy_buttons()
            self._update_tunnel_hint()
            # Don't mark connected True until your Data signals 100% (existing logic)
            self.logs_widget.update_log("Local proxy started; Tor bootstrap is in progress. Wait for the verified CONNECTED state.")
        except Exception as e:
            self._record_connection_failure("Connection start failed", e)
            self._present_connection_failure(
                "Connection start failed", f"Start failed: {e}", critical=True
            )
            self._reset_bootstrap_display()
            self.running = False
            self.connected = False
            self.failed = True
            self._set_home_status_text("CONNECTION FAILED")
            self.set_btn_status_style("disconnected")
            self.connect_btn.set_connected(False)
        finally:
            with self._operation_lock:
                self._connect_operation_busy = False
            # Recompute Home and Tunnel actions now that preflight has ended.
            self._update_proxy_buttons()
            # always re-enable the button
            self._set_connect_enabled(True)

    # ===== helper worker (runs in background) =====
    def _check_ports_worker(self):
        """Reconcile any previous TorProxy TUN session before starting Tor."""
        from torproxy.system_tunnel import SystemTunnelCancelled
        from torproxy.tor_manager import TorManagerError

        messages = []
        try:
            recovery = self.system_tunnel_manager.cleanup_previous_session()
            if recovery and "No previous TorProxy tunnel state needs cleanup" not in recovery:
                messages.append(recovery)
        except SystemTunnelCancelled:
            raise
        except Exception as exc:
            return json.dumps([
                False,
                {},
                [
                    "The previous sing-box tunnel could not be safely reconciled. "
                    "Tor was not started to avoid connecting while stale system routes may remain.",
                    str(exc),
                ],
            ])

        from torproxy.ports import PortAllocationError, resolve_listener_ports

        try:
            ports, port_messages = resolve_listener_ports(CONFIG, strict_manual=True)
        except PortAllocationError as exc:
            return json.dumps([False, {}, [*messages, str(exc)]])

        messages.extend(port_messages)
        messages.append("All four persistent listener ports are available.")

        # Verify the complete managed-bundle archive digest off the GUI thread.
        # TorRunner.start() also guards alternative launch paths, but this is the
        # normal Home preflight so the main thread never hashes a large archive.
        try:
            if not self.tor.update_path(CONFIG["tor_path"], verify=True):
                raise TorManagerError(
                    "No compatible Tor Expert Bundle passed integrity and platform validation."
                )
        except Exception as exc:
            messages.append(f"Tor Expert Bundle validation failed: {exc}")
            return json.dumps([False, {}, messages])
        messages.append("Tor Expert Bundle integrity and platform checks passed.")
        return json.dumps([True, ports, messages])

    def _request_stop_services(self, *, final_status: str = "NOT CONNECTED") -> bool:
        """Queue disconnect work; never wait for OS helpers or child processes on the GUI thread."""
        if self._stopping:
            return bool(self._parent is not None and getattr(self._parent, "_shutdown_in_progress", False))
        if getattr(self, "_system_tunnel_busy", False):
            message = "Disconnect was blocked because the system tunnel operation is still running."
            self.logs_widget.update_log(message)
            return False

        self._stopping = True
        self._disconnect_final_status = final_status
        self.connect_btn.set_disconnecting()
        self.connect_btn.setEnabled(False)
        self._set_home_status_text("DISCONNECTING…")
        self.set_btn_status_style("disconnecting")
        self._update_proxy_buttons()
        self._update_tunnel_hint()

        worker = Worker(self._stop_services_worker)
        worker.signals.finished.connect(self._on_services_stopped)
        worker.signals.cancelled.connect(self._on_services_stop_cancelled)
        worker.signals.error.connect(self._on_services_stop_failed)
        self._disconnect_worker = worker
        self.thread_pool.start(worker)
        return True

    def _stop_services_worker(self) -> str:
        """Perform blocking OS cleanup away from Qt's GUI thread; never touch widgets."""
        from torproxy.system_tunnel import SystemTunnelCancelled, SystemTunnelManager

        if self._system_proxy_action_busy:
            raise RuntimeError(
                "A system-proxy Set/Clear operation is still in progress. "
                "TorProxy left its local listeners running; retry disconnect or Exit after that operation finishes."
            )
        if (
            not self.proxy_set
            and self._system_proxy_route_may_use_local_listener
        ):
            raise RuntimeError(
                "The operating-system proxy was changed externally, but at least one active "
                "route still points to TorProxy's saved local endpoint. TorProxy did not modify "
                "those external settings and kept its local listeners running. Remove or change "
                "that OS proxy route before disconnecting or exiting."
            )

        messages: list[str] = []
        # The user may close the app while first-run preparation is still loading.
        # Reconstruct the manager on this shutdown worker so stale routes are still
        # reconciled safely instead of dereferencing an uninitialized Home field.
        tunnel_manager = self.system_tunnel_manager or SystemTunnelManager()
        tunnel_status = tunnel_manager.status()
        tunnel_record_exists = tunnel_manager.process_state_path.exists()
        if tunnel_record_exists or tunnel_status.get("active") or not tunnel_status.get("verified", True):
            try:
                messages.append(tunnel_manager.cleanup_previous_session())
            except SystemTunnelCancelled:
                raise
            except Exception as exc:
                raise RuntimeError(
                    "System tunnel cleanup failed; Tor and its SOCKS listener were kept running: "
                    + str(exc)
                ) from exc

        should_restore_proxy = (
            bool(CONFIG.get("system_proxy_auto", True))
            or CONFIG["system_proxy_mode"] == "set"
            or bool(getattr(self._parent, "_closing", False))
        )
        proxy_restore_result = None
        if self.proxy_set and should_restore_proxy and not self._system_proxy_action_busy:
            try:
                proxy_restore_result = self._manage_system_proxy_detailed(
                    "127.0.0.1", self.proxy.port
                )
                if proxy_restore_result.get("success"):
                    messages.append(str(proxy_restore_result.get("detail") or "Previous system proxy settings restored."))
                elif proxy_restore_result.get("proxy_still_points_to_torproxy") is False:
                    # An external actor has already moved the OS away from this
                    # local listener. Preserve their current settings and allow
                    # Tor to stop, but keep the snapshot for later inspection.
                    messages.append(str(proxy_restore_result.get("detail") or "System proxy was changed externally; its current values were left untouched."))
                else:
                    # Never stop Tor's local listeners while the OS may still
                    # route through them. Unknown ownership is treated as active.
                    raise RuntimeError(
                        str(proxy_restore_result.get("detail") or
                            "System proxy restoration could not be verified; TorProxy's local endpoint may still be active.")
                    )
            except Exception as exc:
                logger.exception("Error restoring system proxy during stop.")
                raise RuntimeError(
                    "TorProxy shutdown was paused because the system proxy could not be safely restored: "
                    + str(exc)
                ) from exc

        stop_errors: list[str] = []
        http_proxy_blocks_tor_shutdown = False
        if self.proxy:
            try:
                self.proxy.stop()
                messages.append("Local HTTP proxy stopped.")
            except Exception as exc:
                logger.exception("Error stopping the local HTTP proxy.")
                stop_errors.append(f"HTTP proxy shutdown failed: {exc}")
                # Never tear down the Tor SOCKS backends while an HTTP handler
                # still owns an upstream tunnel. Keep both service references
                # alive so a retry can finish cleanup without stranding clients.
                listener = getattr(self.proxy, "server", None)
                listener_thread = getattr(self.proxy, "thread", None)
                http_proxy_blocks_tor_shutdown = (
                    listener is not None
                    or bool(listener_thread is not None and listener_thread.is_alive())
                )
                if http_proxy_blocks_tor_shutdown:
                    stop_errors.append(
                        "Tor was deliberately kept running because the local HTTP proxy "
                        "still owns active client handlers."
                    )

        if self.tor and not http_proxy_blocks_tor_shutdown:
            try:
                self.tor.stop()
                messages.append("Tor stopped.")
            except Exception as exc:
                logger.exception("Error stopping Tor.")
                stop_errors.append(f"Tor shutdown failed: {exc}")

        # Independent Developer Tor and Custom Tor profiles are shut down in
        # a dedicated final Exit worker after this main disconnect worker has
        # completed. That sequencing also covers Exit arriving mid-disconnect.

        if stop_errors:
            raise RuntimeError(
                "Disconnect was incomplete; TorProxy will keep the remaining service state visible. "
                + " | ".join(stop_errors)
            )

        return json.dumps({
            "messages": messages,
            "proxy_restore": proxy_restore_result,
        })
    def _start_application_exit_tor_cleanup(self) -> None:
        """Stop the independent Developer and Custom Tor runtimes after disconnect."""
        if (
            self._parent is None
            or not getattr(self._parent, "_shutdown_in_progress", False)
            or getattr(self, "_application_exit_tor_cleanup_worker", None) is not None
        ):
            return
        worker = Worker(self._stop_independent_tor_runtimes_worker)
        worker.signals.finished.connect(self._on_application_exit_tor_cleanup_finished)
        worker.signals.error.connect(self._on_application_exit_tor_cleanup_failed)
        worker.signals.cancelled.connect(self._on_application_exit_tor_cleanup_cancelled)
        self._application_exit_tor_cleanup_worker = worker
        self.thread_pool.start(worker)

    def _stop_independent_tor_runtimes_worker(self) -> str:
        """Stop Developer Tor and Custom Tor profiles concurrently off the GUI thread."""
        messages: list[str] = []
        errors: list[str] = []

        onion_manager = getattr(self, "onion_hosting_manager", None)
        pool = getattr(self, "tor_service_pool", None)

        def stop_developer_tor():
            if onion_manager is None:
                return [], []
            try:
                onion_manager.shutdown_runtime()
                return ["Developer Tor and its Onion Services stopped."], []
            except Exception as exc:
                logger.exception("Error stopping Developer Tor during application exit.")
                return [], [f"Developer Tor shutdown failed: {exc}"]

        def stop_custom_tor():
            if pool is None:
                return [], [], True
            try:
                service_ids = tuple(pool.service_ids)
            except Exception as exc:
                return [], [f"Could not inspect isolated Tor services: {exc}"], False

            if not service_ids:
                return [], [], True
            try:
                # TorServicePool.stop_all() already fans out with its configured,
                # bounded worker count and reports failures per service.
                service_results = pool.stop_all()
                service_failures = {
                    service_id: error
                    for service_id, error in service_results.items()
                    if error
                }
                if service_failures:
                    return [], [
                        "Isolated Tor service shutdown failed: "
                        + "; ".join(
                            f"{key}: {value}" for key, value in service_failures.items()
                        )
                    ], False
                return [f"Stopped {len(service_ids)} isolated Tor service(s)."], [], True
            except Exception as exc:
                logger.exception(
                    "Error stopping isolated Tor services during application exit."
                )
                return [], [f"Isolated Tor service shutdown failed: {exc}"], False

        # Developer Tor and the independently managed profile pool do not share
        # a DataDirectory or listener. Stop both at the same time; do not make
        # one healthy runtime wait for the other to finish.
        with ThreadPoolExecutor(
            max_workers=2,
            thread_name_prefix="torproxy-exit-tor-runtimes",
        ) as executor:
            developer_future = executor.submit(stop_developer_tor)
            custom_future = executor.submit(stop_custom_tor)
            developer_messages, developer_errors = developer_future.result()
            custom_messages, custom_errors, services_stopped = custom_future.result()

        messages.extend(developer_messages)
        errors.extend(developer_errors)
        messages.extend(custom_messages)
        errors.extend(custom_errors)

        if pool is not None:
            # Close the health monitor even when the pool has no profiles. On
            # failure keep it alive so a later Exit attempt can retry cleanup.
            if services_stopped and not errors:
                # If another runtime failed, keep the Custom Tor monitor alive
                # while TorProxy remains open so shutdown can be retried safely.
                try:
                    pool.close()
                except Exception as exc:
                    logger.exception(
                        "Error closing isolated Tor health monitor during application exit."
                    )
                    errors.append(
                        f"Isolated Tor health monitor shutdown failed: {exc}"
                    )

        if errors:
            raise RuntimeError(
                "Application Tor cleanup was incomplete. "
                + " | ".join(errors)
            )
        return json.dumps({"messages": messages})

    def _on_application_exit_tor_cleanup_finished(self, result: str) -> None:
        self._application_exit_tor_cleanup_worker = None
        try:
            payload = json.loads(result)
            messages = payload.get("messages", []) if isinstance(payload, dict) else []
        except (TypeError, ValueError):
            messages = [str(result)]
        for message in messages:
            self.logs_widget.update_log(str(message))
        callback = getattr(self._parent, "_on_proxy_shutdown_complete", None)
        if callable(callback):
            callback(True, "")

    def _on_application_exit_tor_cleanup_failed(self, error: str) -> None:
        self._application_exit_tor_cleanup_worker = None
        detail = str(error or "Could not stop the independent Tor runtimes.")
        self.logs_widget.update_log(detail, level="error")
        logger.error("Application Tor cleanup failed: %s", detail)
        callback = getattr(self._parent, "_on_proxy_shutdown_complete", None)
        if callable(callback):
            callback(False, detail)

    def _on_application_exit_tor_cleanup_cancelled(self, detail: str) -> None:
        self._application_exit_tor_cleanup_worker = None
        reason = str(detail or "Application Tor cleanup was cancelled.")
        callback = getattr(self._parent, "_on_proxy_shutdown_complete", None)
        if callable(callback):
            callback(False, reason)

    @staticmethod
    def _manage_system_proxy(host: str, port: int, mode: str) -> bool:
        """Import the OS proxy adapter only when a proxy change is requested."""
        from set_proxy import manage_proxy

        return bool(manage_proxy(host, port, mode))

    @staticmethod
    def _manage_system_proxy_detailed(
        host: str,
        port: int,
        action: str = "clear",
        *,
        force: bool = False,
    ) -> dict:
        """Apply or restore the OS proxy and retain platform-specific diagnostics."""
        from set_proxy import manage_proxy_detailed

        return manage_proxy_detailed(host, port, action, force=force)

    def _start_system_proxy_set_worker(
        self, *, automatic: bool, force: bool
    ) -> None:
        """Start the OS proxy worker; force is used only for automatic mode or explicit approval."""
        self._system_proxy_set_automatic = bool(automatic)
        self._system_proxy_action_busy = True
        self._system_proxy_last_error = ""
        self._sync_system_proxy_control_state()
        worker = Worker(
            lambda: json.dumps(
                self._manage_system_proxy_detailed(
                    "127.0.0.1",
                    self.proxy.port,
                    "set",
                    force=bool(force),
                )
            )
        )
        worker.signals.finished.connect(self._on_set_proxy_finished)
        worker.signals.error.connect(self._on_set_proxy_error)
        self.thread_pool.start(worker)

    def set_proxy_clicked(self, *, automatic: bool = False):
        """Set the operating-system proxy now, either automatically or manually."""
        automatic = bool(automatic)
        if not automatic and bool(CONFIG.get("system_proxy_auto", True)):
            self._sync_system_proxy_control_state()
            return
        if not self.running or not self.connected or self._stopping:
            message = (
                "The system proxy will be set after Tor reaches its verified connected state."
                if automatic else
                "Manual mode · Set system proxy will be applied when Tor connects."
            )
            set_localized_text(self.proxy_status_label, message)
            return
        # Do not trust the cached proxy_set flag as proof that the OS still
        # uses our endpoint. The worker verifies live settings; automatic mode
        # can then silently re-apply if another application changed them.
        if not bool(CONFIG["http_proxy_enabled"]) or not bool(getattr(self.proxy, "is_running", False)):
            self._system_proxy_last_error = (
                "The local HTTP proxy listener is disabled or unavailable."
            )
            set_localized_text(
                self.proxy_status_label,
                "System proxy was not applied because the local HTTP proxy listener is disabled or unavailable."
            )
            self.logs_widget.update_log(
                "System proxy was not applied: the local HTTP proxy listener is disabled or unavailable.",
                level="warning",
            )
            return
        if getattr(self, "_system_proxy_action_busy", False):
            return

        # Automatic mode always replaces a different active proxy without a
        # dialog. Manual mode lets the OS adapter request explicit approval.
        self._start_system_proxy_set_worker(
            automatic=automatic,
            force=automatic,
        )

    def _on_set_proxy_finished(self, result):
        automatic = bool(self._system_proxy_set_automatic)
        try:
            payload = json.loads(str(result))
        except (TypeError, ValueError, json.JSONDecodeError):
            payload = None

        if isinstance(payload, dict) and payload.get("confirmation_required"):
            current_proxy = str(payload.get("current_proxy") or payload.get("detail") or "an existing system proxy")
            target_proxy = str(payload.get("target_proxy") or "127.0.0.1:{}".format(self.proxy.port))
            if automatic:
                # The automatic path should already be force-enabled. Keep this
                # defensive branch silent if a backend/provider reports otherwise.
                self.logs_widget.update_log(
                    "Automatic system proxy replacement was retried without prompting.",
                    level="warning",
                )
                self._start_system_proxy_set_worker(automatic=True, force=True)
                return

            self._system_proxy_action_busy = False
            self._system_proxy_set_automatic = False
            self._sync_system_proxy_control_state()
            from ui_.window.feedback import is_page_active

            if not is_page_active(self, self._parent):
                from ui_.window.feedback import notify_if_page_inactive

                set_localized_text(
                    self.proxy_status_label,
                    "An existing system proxy was detected. Return to Home to review replacement.",
                )
                notify_if_page_inactive(
                    self,
                    self._parent,
                    "Existing system proxy detected",
                    "TorProxy left the current system proxy untouched. Return to Home and choose Set system proxy again to review replacement.",
                    "warning",
                )
                return
            language = str(CONFIG.get("language", "en"))
            title = translate_text("Replace existing system proxy?", language)
            template = translate_text(
                "The current system proxy ({current}) is active. TorProxy wants to use {target}. "
                "Replace it? The current settings will be restored when Tor disconnects.",
                language,
            )
            prompt = template.format(current=current_proxy, target=target_proxy)
            answer = QMessageBox.question(
                self,
                title,
                prompt,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.logs_widget.update_log(
                    "The user approved replacing the existing system proxy; preserving it for restoration."
                )
                self._start_system_proxy_set_worker(automatic=False, force=True)
            else:
                # Declining the replacement is a durable Manual-mode policy
                # decision, not just a one-time dismissal. Save it before
                # updating the controls so a later Tor reconnect does not ask
                # the same question again.
                try:
                    CONFIG["system_proxy_mode"] = "unchanged"
                except (ValueError, OSError, KeyError) as exc:
                    logger.exception(
                        "Could not save the manual system proxy policy after the user declined replacement."
                    )
                    failure_message = translate_text(
                        "Could not save the Do not change system proxy preference. "
                        "The existing system proxy was left untouched. TorProxy may ask again "
                        "on the next connection. Details: {error}",
                        language,
                    ).format(error=exc)
                    self.logs_widget.update_log(failure_message, level="error")
                    self._update_proxy_buttons()
                    QMessageBox.warning(
                        self,
                        translate_text("System proxy setting", language),
                        failure_message,
                    )
                    return

                combo = getattr(self, "system_proxy_mode", None)
                if combo is not None:
                    unchanged_index = combo.findData("unchanged")
                    if unchanged_index >= 0 and combo.currentIndex() != unchanged_index:
                        signals_were_blocked = combo.blockSignals(True)
                        try:
                            combo.setCurrentIndex(unchanged_index)
                        finally:
                            combo.blockSignals(signals_were_blocked)

                # This also refreshes the selected policy in the system-tray
                # menu. No OS proxy or restoration snapshot is changed here.
                self._sync_system_proxy_control_state()
                if payload.get("proxy_still_points_to_torproxy") is False:
                    # The external route is no longer ours. Release stale cached
                    # ownership without touching the user's current OS settings.
                    self.proxy_set = False
                    self._system_proxy_route_may_use_local_listener = False
                self.logs_widget.update_log(
                    "The user declined to replace the existing system proxy; "
                    "saved the Manual policy as 'unchanged'. Existing operating-system "
                    "settings and any restoration snapshot were left untouched.",
                    level="info",
                )
                self._update_proxy_buttons()
                self._update_proxy_mode_status()
                set_localized_text(
                    self.proxy_status_label,
                    "Existing system proxy was left unchanged.",
                )
            return

        self._system_proxy_action_busy = False
        self._system_proxy_set_automatic = False
        self._sync_system_proxy_control_state()

        if isinstance(payload, dict):
            success = bool(payload.get("success"))
            detail = str(
                payload.get("detail")
                or payload.get("reason")
                or "The operating system did not confirm the requested proxy settings."
            )
        else:
            # Compatibility with an older in-flight boolean worker result.
            success = str(result).strip().lower() == "true"
            detail = (
                "The system proxy was applied by a legacy worker."
                if success else
                "The proxy operation returned no diagnostic details. Retry once and inspect the Event Log."
            )
        if not success:
            self._on_set_proxy_error(detail)
            return

        managed = bool(payload.get("managed", True)) if isinstance(payload, dict) else True
        self.proxy_set = managed
        self._system_proxy_last_error = ""
        self._system_proxy_route_may_use_local_listener = True
        self._system_proxy_is_cleared = False
        self._system_proxy_clear_failed = False

        self._update_proxy_buttons()
        if not managed:
            # The exact endpoint was already active but no TorProxy snapshot
            # proves ownership. Keep the route guard enabled rather than risk
            # stopping the local listener underneath an un-restorable OS route.
            set_localized_text(
                self.proxy_status_label,
                "System proxy already points to TorProxy; no restoration snapshot is available.",
            )
            self.logs_widget.update_log(
                detail + " TorProxy did not claim ownership because it cannot safely restore an unknown previous value.",
                level="warning",
            )
            return

        still_connected = bool(self.running and self.connected and not self._stopping)
        automatic_still_enabled = bool(CONFIG.get("system_proxy_auto", True))
        manual_mode_still_owns_proxy = (
            not automatic_still_enabled
            and CONFIG.get("system_proxy_mode") != "clear"
        )
        should_keep = still_connected and (
            automatic_still_enabled or manual_mode_still_owns_proxy
        )
        if not should_keep:
            self.logs_widget.update_log(
                "Tor disconnected or proxy mode changed while the system proxy was being applied; restoring the previous settings."
            )
            self.clear_proxy_clicked(automatic=True)
            return

        self._system_proxy_set_automatic = automatic_still_enabled
        set_localized_text(
            self.proxy_status_label,
            "System proxy active at 127.0.0.1:{}".format(self.proxy.port)
        )
        self.logs_widget.update_log(
            "System proxy enabled automatically." if automatic_still_enabled
            else "System proxy enabled manually at 127.0.0.1:{}.".format(self.proxy.port)
        )

    def _on_set_proxy_error(self, err):
        self._system_proxy_action_busy = False
        self._system_proxy_set_automatic = False
        self._system_proxy_last_error = str(err or "System proxy operation failed.")
        self._sync_system_proxy_control_state()
        logger.error("Error setting proxy: %s", err)
        self.logs_widget.update_log(
            "Error setting proxy: {}".format(err),
            level="error",
        )
        self._update_proxy_buttons()
        set_localized_text(
            self.proxy_status_label,
            "System proxy could not be applied: {}".format(err),
        )
        if self._proxy_clear_waiting_for_shutdown:
            self._complete_proxy_shutdown_after_clear(False, str(err))
            return
        self._present_connection_failure(
            "System proxy setting failed",
            "Failed to set proxy: {}".format(err),
            notification_message=(
                "TorProxy could not apply the system proxy setting. Open Home and the Event Log to review the error."
            ),
        )

    def clear_proxy_clicked(self, *, automatic: bool = False):
        """Restore the pre-Tor operating-system proxy snapshot if TorProxy owns one."""
        if not self.proxy_set:
            self._update_proxy_mode_status()
            return
        if getattr(self, "_system_proxy_action_busy", False):
            return
        self._system_proxy_action_busy = True
        self._system_proxy_set_automatic = False
        self._sync_system_proxy_control_state()
        if automatic:
            set_localized_text(self.proxy_status_label, "Restoring the previous system proxy settings…")
        worker = Worker(
            lambda: json.dumps(
                self._manage_system_proxy_detailed("127.0.0.1", self.proxy.port)
            )
        )
        worker.signals.finished.connect(self._on_clear_proxy_finished)
        worker.signals.error.connect(self._on_clear_proxy_error)
        self.thread_pool.start(worker)

    def _complete_proxy_shutdown_after_clear(self, success: bool, detail: str = "") -> None:
        if not self._proxy_clear_waiting_for_shutdown:
            return
        self._proxy_clear_waiting_for_shutdown = False
        if success:
            self._start_application_exit_tor_cleanup()
            return
        callback = getattr(self._parent, "_on_proxy_shutdown_complete", None)
        if callable(callback):
            callback(False, str(detail or ""))

    def _on_clear_proxy_finished(self, result):
        self._system_proxy_action_busy = False
        try:
            payload = json.loads(str(result))
        except (TypeError, ValueError, json.JSONDecodeError):
            payload = None

        # Keep compatibility with workers from an earlier in-flight operation.
        if isinstance(payload, dict):
            success = bool(payload.get("success"))
            detail = str(payload.get("detail") or "System proxy restoration failed.")
            still_points_to_torproxy = payload.get(
                "proxy_still_points_to_torproxy"
            )
        else:
            success = str(result).strip().lower() == "true"
            detail = (
                "The original system proxy settings were restored."
                if success else
                "The system proxy restore operation returned no diagnostic details."
            )
            still_points_to_torproxy = None if not success else False

        if success:
            self.proxy_set = False
            self._system_proxy_route_may_use_local_listener = False
            self._system_proxy_is_cleared = False
            self._system_proxy_clear_failed = False
            self._sync_system_proxy_control_state()
            set_localized_text(self.proxy_status_label, "System proxy: original settings restored")
            self.logs_widget.update_log(detail)
            self._update_proxy_buttons()
            self._complete_proxy_shutdown_after_clear(True, "")
            return

        if still_points_to_torproxy is False:
            self._system_proxy_route_may_use_local_listener = False
            # The current OS proxy no longer references this TorProxy listener.
            # Do not overwrite another application's settings or retry a restore
            # after Tor has stopped. Retain the snapshot as a recovery record.
            self.proxy_set = False
            self._system_proxy_is_cleared = True
            self._system_proxy_clear_failed = False
            self._sync_system_proxy_control_state()
            set_localized_text(
                self.proxy_status_label,
                "System proxy was changed externally; current settings were left untouched.",
            )
            self.logs_widget.update_log(detail, level="warning")
            self._update_proxy_buttons()
            self._complete_proxy_shutdown_after_clear(True, "")
            return

        if still_points_to_torproxy is not False:
            # Unknown is treated as potentially active: never stop a local
            # listener until the OS route can be positively ruled out.
            self._system_proxy_route_may_use_local_listener = True
        self._sync_system_proxy_control_state()
        self._on_clear_proxy_error(detail)

    def _on_clear_proxy_error(self, err):
        self._system_proxy_action_busy = False
        self._system_proxy_clear_failed = True
        self._sync_system_proxy_control_state()
        logger.warning("Could not clear the system proxy: %s", err)
        self.logs_widget.update_log("Error clearing proxy: {}".format(err))
        shutdown_waiting = bool(self._proxy_clear_waiting_for_shutdown)
        if not shutdown_waiting:
            self._present_connection_failure(
                "System proxy restoration failed",
                "Failed to clear proxy: {}".format(err),
                notification_message=(
                    "TorProxy could not restore the previous system proxy. Open Home and the Event Log to review the error."
                ),
            )
        self._update_proxy_buttons()
        # During Exit, the main window presents one consolidated shutdown error.
        self._complete_proxy_shutdown_after_clear(False, str(err))


    def _refresh_http_proxy_settings(self):
        settings_page = getattr(self._parent, "settingWidget", None)
        refresh = getattr(settings_page, "_refresh_http_proxy_status", None)
        if callable(refresh):
            refresh()

    def _update_proxy_buttons(self):
        browser_button = getattr(self, "btn_open_browser", None)
        if browser_button is not None:
            http_ready = bool(
                CONFIG["http_proxy_enabled"] and getattr(self.proxy, "is_running", False)
            )
            ready = bool(
                self.running
                and self.connected
                and http_ready
                and not self._connect_operation_busy
                and not self._stopping
            )
            browser_button.setEnabled(ready)
            set_localized_tooltip(browser_button, 
                "Open an installed browser through the local TorProxy HTTP proxy."
                if ready else
                (
                    "Enable the local HTTP proxy in Settings → Ports."
                    if not http_ready else
                    "Connect to Tor and wait for the verified bootstrap to finish first."
                )
            )
        self._update_proxy_mode_status()
        self._update_tunnel_hint()
        tunnel_page = getattr(self._parent, "tunnel_window", None)
        refresh_tunnel_page = getattr(tunnel_page, "_refresh_state", None)
        if callable(refresh_tunnel_page):
            refresh_tunnel_page()


    def _set_titlebar_activity(self, key: str, message: str, priority: int) -> None:
        """Forward a worker phase to the owning Window without coupling to its UI."""
        owner = self._parent
        callback = getattr(owner, "set_activity_status", None)
        if callable(callback):
            callback(key, message, priority=priority)

    def _clear_titlebar_activity(self, key: str) -> None:
        owner = self._parent
        callback = getattr(owner, "clear_activity_status", None)
        if callable(callback):
            callback(key)

    def start_deferred_startup(self) -> None:
        """Start the backend import phase only after Home has painted."""
        if self._deferred_startup_enabled:
            return
        self._deferred_startup_enabled = True
        self._start_runtime_controller_import_async()
        self._update_tunnel_hint()

    @staticmethod
    def _load_runtime_controller_modules() -> str:
        """Import the optional Tor/process stack away from the GUI thread."""
        import tor  # noqa: F401
        import proxy  # noqa: F401

        return "loaded"

    def _start_runtime_controller_import_async(self) -> None:
        if (
            self._runtime_controllers_ready
            or self._runtime_initialization_started
            or self._stopping
            or bool(getattr(self._parent, "_closing", False))
        ):
            return
        self._runtime_initialization_started = True
        self._runtime_import_started_at = time.perf_counter()
        self.logs_widget.update_log(
            "Loading Tor and proxy components…", level="info"
        )
        self.set_btn_status_style("disconnected")
        self._set_titlebar_activity(
            "startup.runtime", "Loading Tor and proxy components…", 40
        )
        worker = Worker(self._load_runtime_controller_modules)
        worker.signals.finished.connect(self._on_runtime_controller_modules_loaded)
        worker.signals.error.connect(self._on_runtime_controller_modules_failed)
        self._runtime_import_worker = worker
        self._core_startup_pool.start(worker)

    @Slot(str)
    def _append_tor_log_message(self, message: str) -> None:
        """Deliver Tor worker log events to the lazy drawer on the GUI thread."""
        self.logs_widget.update_log(message)

    def _on_runtime_controller_modules_loaded(self, _result: str) -> None:
        self._runtime_import_worker = None
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            self._runtime_initialization_started = False
            return
        try:
            from tor import Runner, TorRunner

            construction_started = time.perf_counter()
            self.tor = TorRunner(
                self.tor_socks_port,
                self.tor_control_port,
                self.tor_dns_port,
                defer_path_discovery=True,
            )
            bridge_options = CONFIG.primary_bridge_options()
            self.tor.bridge_mode = str(bridge_options["bridge_mode"])
            self.tor.bridge = bool(bridge_options["bridges_enabled"])
            self.tor.bridges = str(bridge_options["bridges"] or "")
            self.tor.builtin_bridge = str(bridge_options["builtin_bridge"] or "snowflake")
            self.tor.app_window = self
            self.proxy = Runner(self.proxy_port, self.tor_socks_port, self)
            self.tor.log_message.connect(self._append_tor_log_message)
            self.tor.service_failed.connect(self._on_tor_failed)
            self.tor.bridge_usage_changed.connect(self._on_tor_pool_health_changed)
            self.tor.bridges_updated.connect(self._sync_bridge_editor)
            self._runtime_controllers_ready = True
            import_ms = max(
                0.0, (construction_started - self._runtime_import_started_at) * 1000.0
            )
            construction_ms = (time.perf_counter() - construction_started) * 1000.0
            logger.info(
                "Deferred runtime startup: Tor/proxy import worker %.1f ms; "
                "GUI-thread controller construction %.1f ms.",
                import_ms,
                construction_ms,
            )
        except Exception as exc:
            self._runtime_initialization_started = False
            self._on_core_preparation_failed(
                f"Tor runtime initialization failed: {type(exc).__name__}: {exc}"
            )
            return
        self._start_core_preparation_async()
        self._clear_titlebar_activity("startup.runtime")

    def _on_runtime_controller_modules_failed(self, error: str) -> None:
        self._runtime_import_worker = None
        self._runtime_initialization_started = False
        self._clear_titlebar_activity("startup.runtime")
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            return
        self._on_core_preparation_failed(
            f"Tor runtime modules could not be loaded: {error}"
        )

    def _start_core_preparation_async(self) -> None:
        """Run disk, socket, bundle-discovery and local-state checks off the GUI thread."""
        if not self._runtime_controllers_ready:
            self._start_runtime_controller_import_async()
            return
        if self._core_preparation_busy or self._stopping or getattr(self._parent, "_closing", False):
            return
        self._core_preparation_busy = True
        self._core_preparation_complete = False
        self._connect_prerequisites_ready = False
        owner = self._parent
        if owner is not None:
            page_load_timer = getattr(owner, "_page_load_timer", None)
            page_build_timer = getattr(owner, "_page_build_timer", None)
            page_construct_timer = getattr(owner, "_page_construct_timer", None)
            preload_start_timer = getattr(owner, "_page_preload_start_timer", None)
            if page_load_timer is not None:
                page_load_timer.stop()
            if page_build_timer is not None:
                page_build_timer.stop()
            if page_construct_timer is not None:
                page_construct_timer.stop()
            if preload_start_timer is not None:
                preload_start_timer.stop()
            loading_index = getattr(owner, "_page_loading_index", None)
            if loading_index is not None:
                if getattr(owner, "_page_loading_is_preload", False):
                    # Core retry pauses quiet warm-up without converting it into
                    # visible demand. Put the page back at the front of its
                    # background queue and let startup settle before resuming.
                    owner._page_states[loading_index] = "unloaded"
                    preload_queue = getattr(owner, "_page_preload_queue", None)
                    if preload_queue is not None and loading_index not in preload_queue:
                        preload_queue.appendleft(loading_index)
                else:
                    owner._page_states[loading_index] = "queued"
                    demand_queue = getattr(owner, "_page_load_queue", None)
                    if demand_queue is not None and loading_index not in demand_queue:
                        demand_queue.appendleft(loading_index)
                owner._page_loading_index = None
                owner._page_loading_is_preload = False
        self._startup_block_reason = ""
        self._core_preparation_started_at = time.monotonic()
        self._core_preparation_last_progress_at = self._core_preparation_started_at
        self._core_preparation_current_stage = "Starting startup checks"
        self._core_preparation_stall_logged = False
        self._core_preparation_watchdog.start()
        self._set_titlebar_activity(
            "startup.core", "Preparing connection services…", 55
        )
        self.logs_widget.update_log(
            "Preparing connection services…", level="info"
        )
        self.connect_btn.setEnabled(False)
        self.btn_retry_startup.setVisible(False)
        self.btn_install_bundle.setVisible(False)
        set_localized_tooltip(self.connect_btn, "TorProxy is preparing the connection services.")
        self._set_home_status_text("NOT CONNECTED")
        self.set_btn_status_style("disconnected")
        self._update_core_preparation_tooltip()
        worker = Worker(self._prepare_core_startup)
        worker.signals.finished.connect(self._on_core_preparation_finished)
        worker.signals.error.connect(self._on_core_preparation_failed)
        self._core_preparation_worker = worker
        self._core_startup_pool.start(worker)

    def _on_core_preparation_progress(self, stage: str) -> None:
        """Receive a worker phase change on the GUI thread."""
        stage = str(stage or "Preparing startup checks")
        if stage != self._core_preparation_current_stage:
            self._core_preparation_stall_logged = False
        self._core_preparation_current_stage = stage
        self.logs_widget.update_log(stage, level="info")
        self._set_titlebar_activity("startup.core", stage, 55)
        self._core_preparation_last_progress_at = time.monotonic()
        if self._core_preparation_stall_logged:
            self._core_preparation_stall_logged = False
        self._update_core_preparation_tooltip()

    def _update_core_preparation_tooltip(self) -> None:
        if not hasattr(self, "btn_status"):
            return
        elapsed = max(0.0, time.monotonic() - self._core_preparation_started_at)
        stage = translate_text(self._core_preparation_current_stage)
        tooltip = (
            f"{translate_text('Current stage')}: {stage}\n"
            f"{translate_text('Elapsed')}: {elapsed:.0f}s"
        )
        set_localized_tooltip(self.connect_btn, tooltip)
        set_localized_tooltip(self.connection_status_frame, tooltip)

    def _tick_core_preparation_watchdog(self) -> None:
        """Expose a stalled startup phase without abandoning a live worker thread."""
        if not self._core_preparation_busy:
            self._core_preparation_watchdog.stop()
            return
        self._update_core_preparation_tooltip()
        idle_seconds = time.monotonic() - self._core_preparation_last_progress_at
        if idle_seconds >= 20.0 and not self._core_preparation_stall_logged:
            self._core_preparation_stall_logged = True
            message = (
                f"Core startup has made no phase progress for {idle_seconds:.0f}s; "
                f"current stage: {self._core_preparation_current_stage}."
            )
            logger.warning(message)
            self.logs_widget.update_log(message, level="warning")

    def _stop_core_preparation_watchdog(self) -> None:
        watchdog = getattr(self, "_core_preparation_watchdog", None)
        if watchdog is not None:
            watchdog.stop()
        status = getattr(self, "btn_status", None)
        if status is not None:
            status.setToolTip("")

    def _prepare_core_startup(self) -> str:
        """Load only connection-critical local state; never touch Qt widgets here."""
        from proxy import load_blocked, load_exclude
        from set_proxy import inspect_proxy_ownership
        from tor import inspect_tor_installation
        from torproxy.ports import PortAllocationError, resolve_listener_ports

        started = time.perf_counter()
        diagnostics: dict[str, float] = {}
        errors: list[str] = []

        self._core_startup_progress.changed.emit("Loading host rules")
        phase = time.perf_counter()
        try:
            load_blocked()
            load_exclude()
            rules_ready = True
        except Exception as exc:
            rules_ready = False
            errors.append(f"Could not load host rules: {exc}")
        diagnostics["host_rules_ms"] = (time.perf_counter() - phase) * 1000.0

        self._core_startup_progress.changed.emit("Checking listener ports")
        phase = time.perf_counter()
        ports: dict[str, int] = {}
        port_messages: list[str] = []
        ports_ready = False
        port_error = ""
        try:
            selected, port_messages = resolve_listener_ports(CONFIG, strict_manual=True)
            ports = {key: int(value) for key, value in selected.items()}
            ports_ready = True
        except PortAllocationError as exc:
            port_error = str(exc)
            for key in ("proxy_port", "tor_port", "control_port", "dns_port"):
                ports[key] = _configured_listener_port(key)
        except Exception as exc:
            port_error = f"Listener port preparation failed: {exc}"
            for key in ("proxy_port", "tor_port", "control_port", "dns_port"):
                ports[key] = _configured_listener_port(key)
        diagnostics["listener_ports_ms"] = (time.perf_counter() - phase) * 1000.0

        self._core_startup_progress.changed.emit("Inspecting the Tor installation")
        phase = time.perf_counter()
        installation: dict[str, str | None] = {"tor_path": None, "bundle_root": None}
        tor_error = ""
        try:
            installation = inspect_tor_installation(CONFIG.get("tor_path"))
            if not installation.get("tor_path"):
                tor_error = "No compatible Tor Expert Bundle was found. Install one from Updates before connecting."
        except Exception as exc:
            tor_error = f"Tor bundle discovery failed: {exc}"
        diagnostics["tor_discovery_ms"] = (time.perf_counter() - phase) * 1000.0

        self._core_startup_progress.changed.emit("Checking the previous system-proxy state")
        proxy_ownership = {
            "owned": False,
            "snapshot_exists": False,
            "reason": "not_checked",
            "detail": "",
            "proxy_still_points_to_torproxy": False,
            "changed_fields": [],
        }
        phase = time.perf_counter()
        try:
            proxy_ownership = inspect_proxy_ownership()
        except Exception as exc:
            # Ownership must be positively verified before any automatic clear.
            # An inspection error is not permission to modify OS proxy settings.
            errors.append(
                "Could not verify ownership of the previous system-proxy settings; "
                f"automatic cleanup will be skipped: {exc}"
            )
        diagnostics["proxy_snapshot_ms"] = (time.perf_counter() - phase) * 1000.0

        self._core_startup_progress.changed.emit("Initializing the system-tunnel manager")
        manager_ready = False
        manager_error = ""
        prepared_manager = None
        phase = time.perf_counter()
        try:
            # Import the optional tunnel stack lazily after Home is visible.
            # This manager is a safety prerequisite: Connect must reconcile a
            # previous TorProxy TUN process before launching new Tor services.
            from torproxy.system_tunnel import SystemTunnelManager

            prepared_manager = SystemTunnelManager()
            manager_ready = True
        except Exception as exc:
            manager_error = f"System tunnel state could not be initialized: {exc}"
        diagnostics["tunnel_manager_init_ms"] = (time.perf_counter() - phase) * 1000.0
        diagnostics["local_state_ms"] = (
            diagnostics["proxy_snapshot_ms"] + diagnostics["tunnel_manager_init_ms"]
        )
        if prepared_manager is not None:
            # The queue transfers a plain Python manager instance to the GUI
            # callback without touching QWidget/QObject state from this worker.
            self._startup_prepared_objects.put(prepared_manager)
        self._core_startup_progress.changed.emit("Completing startup checks")
        diagnostics["total_ms"] = (time.perf_counter() - started) * 1000.0
        logger.info(
            "Core startup preparation: host rules %.1f ms; listener ports %.1f ms; "
            "Tor discovery %.1f ms; proxy snapshot %.1f ms; tunnel manager %.1f ms; "
            "total %.1f ms.",
            diagnostics["host_rules_ms"], diagnostics["listener_ports_ms"],
            diagnostics["tor_discovery_ms"], diagnostics["proxy_snapshot_ms"],
            diagnostics["tunnel_manager_init_ms"], diagnostics["total_ms"],
        )
        return json.dumps({
            "ports": ports,
            "ports_ready": ports_ready,
            "port_messages": port_messages,
            "port_error": port_error,
            "installation": installation,
            "tor_error": tor_error,
            "rules_ready": rules_ready,
            "errors": errors,
            "proxy_set": bool(proxy_ownership.get("owned", False)),
            "proxy_ownership": proxy_ownership,
            "manager_ready": manager_ready,
            "manager_error": manager_error,
            "diagnostics": diagnostics,
        })

    def _on_core_preparation_finished(self, result: str) -> None:
        """Apply immutable worker results on the GUI thread and unlock Connect safely."""
        self._core_preparation_worker = None
        self._core_preparation_busy = False
        self._stop_core_preparation_watchdog()
        self._clear_titlebar_activity("startup")
        self._clear_titlebar_activity("startup.core")
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            while True:
                try:
                    self._startup_prepared_objects.get_nowait()
                except Empty:
                    break
            return
        try:
            payload = json.loads(str(result))
            if not isinstance(payload, dict):
                raise ValueError("Core startup result is not an object.")
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            self._on_core_preparation_failed(str(exc))
            return

        ports = payload.get("ports") if isinstance(payload.get("ports"), dict) else {}
        self.listener_ports = {
            key: int(ports.get(key, 0) or 0)
            for key in ("proxy_port", "tor_port", "control_port", "dns_port")
        }
        self.proxy_port = self.listener_ports["proxy_port"]
        self.tor_socks_port = self.listener_ports["tor_port"]
        self.tor_control_port = self.listener_ports["control_port"]
        self.tor_dns_port = self.listener_ports["dns_port"]
        self.proxy.port = self.proxy_port
        self.proxy.tor_socks_port = self.tor_socks_port
        self.tor.socks_port = self.tor_socks_port
        self.tor.contorl_port = self.tor_control_port
        self.tor.control_port = self.tor_control_port
        self.tor.dns_port = self.tor_dns_port
        installation = payload.get("installation")
        if not isinstance(installation, dict):
            installation = {"tor_path": None, "bundle_root": None}
        self.tor.apply_prepared_installation(installation)
        proxy_ownership = payload.get("proxy_ownership")
        self.proxy_set = bool(
            isinstance(proxy_ownership, dict)
            and proxy_ownership.get("owned", False)
            and payload.get("proxy_set", False)
        )
        self._system_proxy_route_may_use_local_listener = bool(
            isinstance(proxy_ownership, dict)
            and proxy_ownership.get("snapshot_exists")
            and proxy_ownership.get("proxy_still_points_to_torproxy") is not False
        )
        if (
            isinstance(proxy_ownership, dict)
            and proxy_ownership.get("snapshot_exists")
            and not self.proxy_set
        ):
            detail = str(proxy_ownership.get("detail") or "").strip()
            if detail:
                self.logs_widget.update_log(
                    detail,
                    level="warning",
                )
        prepared_manager = None
        while True:
            try:
                prepared_manager = self._startup_prepared_objects.get_nowait()
            except Empty:
                break
        # Keep the most recent manager produced by this preparation attempt.
        self.system_tunnel_manager = prepared_manager
        # A Tunnel page may already exist after a recoverable preparation failure.
        tunnel_page = getattr(self._parent, "tunnel_window", None)
        if tunnel_page is not None:
            tunnel_page.manager = self.system_tunnel_manager
            if hasattr(tunnel_page, "_versions_populated"):
                tunnel_page._versions_populated = False
            refresh_tunnel = getattr(tunnel_page, "_refresh_state", None)
            if callable(refresh_tunnel):
                refresh_tunnel()

        # Publish the newly selected ports to Home immediately. A later
        # display-only worker may replace the unavailable LAN placeholder, but
        # port labels must not wait for SQLite or network-interface inspection.
        self._refresh_home_endpoint_display(
            resolve_lan_ip=False, lan_ip=self._home_lan_ipv4
        )
        self._apply_pending_listener_ports()
        self._core_preparation_complete = True

        blockers: list[str] = []
        if not bool(payload.get("rules_ready", False)):
            blockers.extend(str(item) for item in payload.get("errors", []) if item)
        if not bool(payload.get("ports_ready", False)):
            blockers.append(str(payload.get("port_error") or "Listener ports could not be validated."))
        if not self.tor.path_set:
            blockers.append(str(payload.get("tor_error") or "A compatible Tor Expert Bundle is required."))
        if not bool(payload.get("manager_ready", False)) or self.system_tunnel_manager is None:
            blockers.append(str(payload.get("manager_error") or "System tunnel state is unavailable."))
        self._connect_prerequisites_ready = not blockers
        # Tunnel status is optional for Tor connectivity, but the manager is
        # initialized here regardless so Home never reports a false missing state.
        if self.system_tunnel_manager is not None:
            self._refresh_system_tunnel_status_async()
        if self._connect_prerequisites_ready:
            self._reset_bootstrap_display()
            self._startup_block_reason = ""
            set_localized_tooltip(self.connect_btn, "Connect to the verified Tor service.")
            self._set_connect_enabled(True)
            self.btn_retry_startup.setVisible(False)
            self.btn_install_bundle.setVisible(False)
            self._set_home_status_text("NOT CONNECTED")
            self.set_btn_status_style("disconnected")
        else:
            self._startup_block_reason = "\n".join(blockers)
            self.connect_btn.setEnabled(False)
            set_localized_tooltip(
                self.connect_btn,
                "TorProxy reported a startup failure. Open the log for details.",
            )
            self._set_startup_action_mode(
                "install_bundle" if not self.tor.path_set else "retry",
                self._startup_block_reason,
            )
            self._set_home_status_text(
                "TOR BUNDLE REQUIRED" if not self.tor.path_set else "NOT CONNECTED"
            )
            self.set_btn_status_style("disconnected")
            for message in blockers:
                self.logs_widget.update_log(message, level="warning")
        for message in payload.get("port_messages", []) or []:
            self.logs_widget.update_log(str(message), level="info")
        for message in payload.get("errors", []) or []:
            self.logs_widget.update_log(str(message), level="warning")
        self._update_proxy_buttons()
        self._update_tunnel_hint()
        update_global_state = getattr(self._parent, "_update_global_state", None)
        if callable(update_global_state):
            update_global_state()
        owner = self._parent
        resume_pages = getattr(owner, "_resume_deferred_page_loading", None)
        if callable(resume_pages):
            resume_pages()
        else:
            schedule_pages = getattr(owner, "_schedule_deferred_page_load", None)
            if callable(schedule_pages):
                schedule_pages(0)
        self._start_optional_home_info_async()
        start_hotkeys = getattr(owner, "_start_hotkey_manager_async", None)
        if callable(start_hotkeys):
            start_hotkeys()

    def _on_core_preparation_failed(self, error: str) -> None:
        """Keep Connect fail-closed but leave Settings/Updates reachable for recovery."""
        self._core_preparation_worker = None
        self._core_preparation_busy = False
        self._stop_core_preparation_watchdog()
        self._clear_titlebar_activity("startup")
        self._clear_titlebar_activity("startup.runtime")
        self._clear_titlebar_activity("startup.core")
        while True:
            try:
                self._startup_prepared_objects.get_nowait()
            except Empty:
                break
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            return
        self._core_preparation_complete = True
        self._connect_prerequisites_ready = False
        self._reset_bootstrap_display()
        self._startup_block_reason = str(error or "Core startup preparation failed.")
        self.connect_btn.setEnabled(False)
        set_localized_tooltip(
            self.connect_btn,
            "TorProxy reported a startup failure. Open the log for details.",
        )
        self._set_startup_action_mode("retry", self._startup_block_reason)
        self._set_home_status_text("NOT CONNECTED")
        self.set_btn_status_style("disconnected")
        logger.error("Core startup preparation failed: %s", error)
        self.logs_widget.update_log(self._startup_block_reason, level="error")
        owner = self._parent
        resume_pages = getattr(owner, "_resume_deferred_page_loading", None)
        if callable(resume_pages):
            resume_pages()
        else:
            schedule_pages = getattr(owner, "_schedule_deferred_page_load", None)
            if callable(schedule_pages):
                schedule_pages(0)
        update_global_state = getattr(self._parent, "_update_global_state", None)
        if callable(update_global_state):
            update_global_state()
        self._start_optional_home_info_async()
        start_hotkeys = getattr(owner, "_start_hotkey_manager_async", None)
        if callable(start_hotkeys):
            start_hotkeys()
        self._update_tunnel_hint()

    def _start_optional_home_info_async(self) -> None:
        """Load display-only LAN and monthly traffic data without delaying Connect."""
        if self._home_info_worker is not None or self._stopping or getattr(self._parent, "_closing", False):
            return
        self._set_titlebar_activity(
            "home.optional-info", "Loading monthly traffic…", 20
        )
        worker = Worker(self._read_optional_home_info_worker)
        worker.signals.finished.connect(self._on_optional_home_info_finished)
        worker.signals.error.connect(self._on_optional_home_info_failed)
        self._home_info_worker = worker
        self.thread_pool.start(worker)

    def _read_optional_home_info_worker(self) -> str:
        """Resolve display-only information on a worker-owned SQLite/socket context."""
        started = time.perf_counter()
        monthly_bytes = 0
        from torproxy.traffic_history import TrafficHistoryStore

        history_store = TrafficHistoryStore(initialize=False)
        try:
            monthly_bytes = _monthly_traffic_bytes(history_store)
        except (OSError, RuntimeError, TypeError, ValueError):
            logger.debug("Could not read startup traffic totals.", exc_info=True)
        finally:
            history_store.close()

        lan_ip = None
        if bool(CONFIG.get("tor_socks_bind_all_interfaces", False)) or bool(
            CONFIG.get("http_proxy_bind_all_interfaces", False)
        ):
            try:
                lan_ip = self._resolve_lan_ipv4()
            except Exception:
                logger.debug("Could not resolve the local LAN address during startup.", exc_info=True)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        logger.info("Optional Home information loaded in %.1f ms.", elapsed_ms)
        return json.dumps({"monthly_bytes": monthly_bytes, "lan_ip": lan_ip})

    def _on_optional_home_info_finished(self, result: str) -> None:
        self._home_info_worker = None
        self._clear_titlebar_activity("home.optional-info")
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            return
        try:
            payload = json.loads(str(result))
            if not isinstance(payload, dict):
                raise ValueError("Optional Home information is not an object.")
            monthly_bytes = max(0, int(payload.get("monthly_bytes", 0) or 0))
        except (TypeError, ValueError, OverflowError, json.JSONDecodeError) as exc:
            self._on_optional_home_info_failed(str(exc))
            return
        self._home_lan_ipv4 = str(payload.get("lan_ip") or "") or None
        self._refresh_home_endpoint_display(
            resolve_lan_ip=False, lan_ip=self._home_lan_ipv4
        )
        set_localized_text(
            self.lbl_data_usage,
            f"Monthly traffic  ·  {monthly_bytes / 1024**2:.2f} MiB",
        )

    def _on_optional_home_info_failed(self, error: str) -> None:
        self._home_info_worker = None
        self._clear_titlebar_activity("home.optional-info")
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            return
        logger.debug("Optional Home information could not be loaded: %s", error)
        self._home_lan_ipv4 = None
        self._refresh_home_endpoint_display(resolve_lan_ip=False, lan_ip=None)
        set_localized_text(self.lbl_data_usage, "Monthly traffic unavailable")

    def _read_system_tunnel_home_snapshot(self) -> str:
        """Collect local Tunnel status off the GUI thread for the Home summary."""
        manager = self.system_tunnel_manager
        if manager is None:
            raise RuntimeError("The system tunnel manager is not initialized yet.")
        return json.dumps({
            "checked": True,
            "installed_version": manager.installed_version,
            "status": manager.status(),
        })

    def _refresh_system_tunnel_status_async(self) -> None:
        """Refresh cached Home status without blocking or racing a newer tunnel action."""
        if (
            not self._deferred_startup_enabled
            or self._stopping
            or bool(getattr(self._parent, "_closing", False))
            or self.system_tunnel_manager is None
            or self._system_tunnel_busy
            or self._system_tunnel_status_worker is not None
            or not hasattr(self, "thread_pool")
        ):
            return
        self._system_tunnel_status_generation += 1
        generation = self._system_tunnel_status_generation
        worker = Worker(self._read_system_tunnel_home_snapshot)
        worker.signals.finished.connect(self._on_system_tunnel_status_refreshed)
        worker.signals.error.connect(self._on_system_tunnel_status_failed)
        self._system_tunnel_status_worker = worker
        self._system_tunnel_status_worker_generation = generation
        self._system_tunnel_status_checked_at = time.monotonic()
        self.thread_pool.start(worker)

    def _on_system_tunnel_status_refreshed(self, result: str) -> None:
        request_generation = self._system_tunnel_status_worker_generation
        if request_generation != self._system_tunnel_status_generation:
            self._system_tunnel_status_worker = None
            self._system_tunnel_status_worker_generation = None
            return
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            self._system_tunnel_status_worker = None
            self._system_tunnel_status_worker_generation = None
            return
        try:
            snapshot = json.loads(str(result))
            if not isinstance(snapshot, dict) or not isinstance(snapshot.get("status"), dict):
                raise ValueError("The system tunnel status response is malformed.")
            snapshot["checked"] = True
            self._system_tunnel_home_snapshot = snapshot
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            self._on_system_tunnel_status_failed(str(exc))
            return
        self._system_tunnel_status_worker = None
        self._system_tunnel_status_worker_generation = None
        self._system_tunnel_status_checked_at = time.monotonic()
        self._update_tunnel_hint()

    def _on_system_tunnel_status_failed(self, error: str) -> None:
        request_generation = self._system_tunnel_status_worker_generation
        if request_generation != self._system_tunnel_status_generation:
            self._system_tunnel_status_worker = None
            self._system_tunnel_status_worker_generation = None
            return
        if self._stopping or bool(getattr(self._parent, "_closing", False)):
            self._system_tunnel_status_worker = None
            self._system_tunnel_status_worker_generation = None
            return
        self._system_tunnel_home_snapshot = {
            "checked": True,
            "installed_version": self._system_tunnel_home_snapshot.get("installed_version"),
            "status": {
                "active": False,
                "verified": False,
                "detail": str(error or "Could not verify system tunnel status."),
            },
        }
        self._system_tunnel_status_worker = None
        self._system_tunnel_status_worker_generation = None
        self._system_tunnel_status_checked_at = time.monotonic()
        self._update_tunnel_hint()

    def _update_tunnel_hint(self):
        """Refresh Home status and reflect in-flight tunnel transitions immediately."""
        label = getattr(self, "system_tunnel_hint_label", None)
        if label is None:
            return

        action_button = getattr(self, "btn_system_tunnel_action", None)
        manage_button = getattr(self, "btn_system_tunnel_manage", None)
        manager = getattr(self, "system_tunnel_manager", None)
        if (
            manager is not None
            and self._deferred_startup_enabled
            and not self._system_tunnel_busy
            and self._system_tunnel_status_worker is None
            and time.monotonic() - self._system_tunnel_status_checked_at >= 8.0
        ):
            self._refresh_system_tunnel_status_async()
        show_action = False
        show_manage = False
        action_text = "Start"
        action_icon = "fa6s.play"
        action_enabled = False
        action_tooltip = "Connect to Tor before starting the system tunnel."
        tunnel_page = getattr(self._parent, "tunnel_window", None)
        page_busy = bool(getattr(tunnel_page, "_busy", False))
        transition = str(getattr(self, "_system_tunnel_transition", "") or "").lower()
        tunnel_transition = transition in {"start", "stop"}
        home_preparing = bool(self._home_tunnel_preparing)
        self._home_tunnel_action = "toggle"

        if tunnel_transition:
            if transition == "start":
                message = "Starting system tunnel · creating and verifying the TUN interface…"
                action_text = "Starting…"
                action_tooltip = "The system tunnel is starting. The action will be available after the TUN interface is verified."
            else:
                message = "Stopping system tunnel · removing routes and verifying cleanup…"
                action_text = "Stopping…"
                action_tooltip = "The system tunnel is stopping. The action will be available after route cleanup is verified."
            action_icon = "fa6s.circle-notch"
            action_enabled = False
            show_action = True
        elif home_preparing:
            message = "Preparing the system tunnel action…"
            action_text = "Preparing…"
            action_icon = "fa6s.circle-notch"
            action_enabled = False
            action_tooltip = (
                "Preparing the hidden Tunnel controller and verifying the installed engine. "
                "The Home action will continue automatically."
            )
            show_action = True
        elif self._home_tunnel_action_error:
            message = self._home_tunnel_action_error
            action_text = "Open"
            action_icon = "fa6s.arrow-up-right-from-square"
            action_enabled = True
            action_tooltip = "Open Updates → Tunnel to inspect or repair the system tunnel."
            self._home_tunnel_action = "open"
            show_action = True
        elif manager is None and not self._core_preparation_complete:
            message = "Preparing system tunnel status…"
            action_text = "Preparing…"
            action_icon = "fa6s.arrows-rotate"
            action_tooltip = "System tunnel information is loading in the background."
            show_action = True
        elif manager is None:
            message = "System tunnel is unavailable · Open Updates → Tunnel"
            show_manage = True
        else:
            installed_version = None
            try:
                snapshot = self._system_tunnel_home_snapshot
                installed_version = snapshot.get("installed_version")
                state = snapshot.get("status", {"active": False, "verified": False})
                busy = bool(
                    getattr(self, "_system_tunnel_busy", False)
                    or page_busy
                    or self._stopping
                    or self._connect_operation_busy
                )
                tor_ready = bool(self.running and self.connected and not self._stopping)

                if not snapshot.get("checked"):
                    message = "Checking system tunnel status…"
                    action_text = "Checking…"
                    action_icon = "fa6s.arrows-rotate"
                    action_enabled = False
                    action_tooltip = "System tunnel status is being checked in the background."
                    show_action = True
                elif state.get("active"):
                    message = (
                        f"System tunnel active · sing-box v{installed_version or 'verified'}"
                    )
                    action_text = "Stop"
                    self._home_tunnel_action = "stop"
                    action_icon = "fa6s.stop"
                    action_enabled = not busy
                    action_tooltip = "Stop the system tunnel and remove its routes safely."
                    show_action = True
                elif not state.get("verified", True):
                    message = "System tunnel needs route reconciliation"
                    action_text = "Reconcile"
                    self._home_tunnel_action = "reconcile"
                    action_icon = "fa6s.arrows-rotate"
                    action_enabled = not busy
                    action_tooltip = "Stop the stale tunnel process and reconcile system routes."
                    show_action = True
                elif installed_version:
                    if self._connect_operation_busy:
                        message = f"sing-box v{installed_version} installed · preparing Tor connection"
                        action_text = "Preparing…"
                        action_tooltip = "TorProxy is checking for leftover sing-box routes before connecting."
                    elif self._stopping:
                        message = f"sing-box v{installed_version} installed · disconnecting Tor"
                        action_text = "Stopping…"
                        action_tooltip = "The system tunnel is stopped before Tor disconnects."
                    elif self.running and not self.connected:
                        message = f"sing-box v{installed_version} installed · Tor is connecting"
                        action_text = "Waiting for Tor"
                        action_tooltip = "The Start action becomes available after Tor bootstrap and ControlPort verification."
                    elif tor_ready:
                        message = f"System tunnel ready to start · sing-box v{installed_version}"
                        action_text = "Start"
                        self._home_tunnel_action = "start"
                        action_tooltip = "Start system-wide Tor routing."
                    else:
                        message = f"sing-box v{installed_version} installed · connect Tor to enable Start"
                        action_text = "Waiting for Tor"
                        action_tooltip = "Connect to Tor and wait for verified READY status before starting the tunnel."
                    action_icon = "fa6s.play"
                    action_enabled = tor_ready and not busy
                    show_action = True
                else:
                    message = "System tunnel is not installed · Install it from Updates → Tunnel"
                    show_manage = True
            except Exception as exc:
                logger.debug("Could not refresh system tunnel summary: %s", exc)
                if installed_version:
                    message = "System tunnel status is unavailable · Open its manager to inspect it"
                    action_text = "Open"
                    action_icon = "fa6s.arrow-up-right-from-square"
                    action_enabled = True
                    action_tooltip = "Open the Tunnel page to inspect the current system state."
                    self._home_tunnel_action = "open"
                    show_action = True
                else:
                    message = "System tunnel is not installed or unavailable · Open Updates → Tunnel"
                    show_manage = True

        set_localized_text(label, message)
        if action_button is not None:
            action_button.set_busy(tunnel_transition or home_preparing)
            if action_button.text() != action_text:
                set_localized_text(action_button, action_text)
            if action_button._icon_name != action_icon:
                action_button.set_icon_name(action_icon)
            if action_button.toolTip() != action_tooltip:
                set_localized_tooltip(action_button, action_tooltip)
            if action_button.isEnabled() != action_enabled:
                action_button.setEnabled(action_enabled)
            if action_button.isHidden() == show_action:
                action_button.setVisible(show_action)
        if manage_button is not None:
            manage_button.setVisible(show_manage)

    def toggle_system_tunnel(self):
        """Dispatch Home's exact Start/Stop action without navigating away."""
        action = str(getattr(self, "_home_tunnel_action", "toggle") or "toggle")
        if action == "open":
            self._home_tunnel_action_error = ""
            self.open_tunnel_manager()
            return
        if self._home_tunnel_preparing or self._system_tunnel_busy:
            return

        tunnel_page = getattr(self._parent, "tunnel_window", None)
        callback = getattr(tunnel_page, "toggle_tunnel_from_home", None)
        if callable(callback):
            self._home_tunnel_preparing = True
            self._home_tunnel_action_error = ""
            self._update_tunnel_hint()
            if action in {"start", "stop", "reconcile"}:
                callback(action)
            else:
                callback()
            return

        # The Tunnel page is intentionally lazy-loaded. Construct it off-screen
        # and keep Home selected; the first click must still perform its action,
        # not send the user to Updates just to initialize an internal controller.
        parent = self._parent
        page_index = getattr(parent, "PAGE_SYSTEM_TUNNEL", None)
        request_page = getattr(parent, "_request_deferred_page", None)
        if page_index is None or not callable(request_page):
            self._home_tunnel_action_error = (
                "The Tunnel controller could not be initialized. Open Updates → Tunnel to retry."
            )
            self._update_tunnel_hint()
            return

        self._home_tunnel_page_load_action = action
        self._home_tunnel_preparing = True
        self._home_tunnel_action_error = ""
        self._update_tunnel_hint()

        page_states = getattr(parent, "_page_states", {})
        if page_states.get(page_index) == "failed":
            retry = getattr(parent, "_retry_deferred_page", None)
            if callable(retry):
                retry(page_index)
            else:
                request_page(page_index, prioritize=True)
        else:
            request_page(page_index, prioritize=True)
        if not self._home_tunnel_page_wait_timer.isActive():
            self._home_tunnel_page_wait_timer.start()

    def _dispatch_home_tunnel_action_when_ready(self) -> None:
        """Continue a queued Home action as soon as the hidden page is ready."""
        action = self._home_tunnel_page_load_action
        if action is None:
            self._home_tunnel_page_wait_timer.stop()
            return

        parent = self._parent
        if parent is None or getattr(parent, "_closing", False):
            self._home_tunnel_page_wait_timer.stop()
            self._home_tunnel_page_load_action = None
            self._home_tunnel_preparing = False
            self._update_tunnel_hint()
            return

        page_index = getattr(parent, "PAGE_SYSTEM_TUNNEL", None)
        page_states = getattr(parent, "_page_states", {})
        state = page_states.get(page_index) if page_index is not None else None
        tunnel_page = getattr(parent, "tunnel_window", None)

        if state == "failed":
            self._home_tunnel_page_wait_timer.stop()
            self._home_tunnel_page_load_action = None
            self._home_tunnel_preparing = False
            self._home_tunnel_action_error = (
                "The Tunnel controller failed to initialize. Open Updates → Tunnel to inspect the error."
            )
            self._update_tunnel_hint()
            return

        if state != "ready" or tunnel_page is None:
            return

        self._home_tunnel_page_wait_timer.stop()
        self._home_tunnel_page_load_action = None
        callback = getattr(tunnel_page, "toggle_tunnel_from_home", None)
        if not callable(callback):
            self._home_tunnel_preparing = False
            self._home_tunnel_action_error = (
                "The Tunnel action is unavailable. Open Updates → Tunnel to inspect the page."
            )
            self._update_tunnel_hint()
            return

        if action in {"start", "stop", "reconcile"}:
            callback(action)
        else:
            callback()
        self._update_tunnel_hint()

    def open_tunnel_manager(self):
        """Navigate to the dedicated engine and tunnel management page."""
        callback = getattr(self._parent, "_show_tunnel_page", None)
        if callable(callback):
            callback()
