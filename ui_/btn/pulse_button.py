from math import cos, pi, sin

from config import CONFIG
from ui_.window.button_focus import has_keyboard_focus
from ui_.window.design import VISUAL_THEMES, desktop_palette, visual_theme_key
from ui_.window.i18n import set_localized_text, set_localized_tooltip
from ui_.window.theme import system_animations_enabled
from PySide6.QtWidgets import QPushButton, QWidget, QSizePolicy
from PySide6.QtCore import (
    Qt, QEvent, QPoint, QPointF, QRectF, QEasingCurve, QAbstractAnimation,
    QPropertyAnimation, Property, QTimer
)
from PySide6.QtGui import QPainter, QColor, QPen


class PulseButtonHost(QWidget):
    """Transparent expanding viewport that sizes Connect independently of page layouts."""

    def __init__(self, button, parent=None):
        super().__init__(parent)
        self.setObjectName("connectButtonHost")
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet("QWidget#connectButtonHost { background: transparent; border: none; }")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)

        self.button = button
        self.button.setParent(self)
        self.button.show()

    @staticmethod
    def diameter_for_size(width: int, height: int) -> int | None:
        width = int(width)
        height = int(height)
        if width < 96 or height < 96:
            return None
        return min(420, max(96, width - 48), max(96, height - 20))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_button_geometry()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_button_geometry()

    def _sync_button_geometry(self):
        available = self.contentsRect()
        diameter = self.diameter_for_size(available.width(), available.height())
        if diameter is None:
            return

        x = available.x() + (available.width() - diameter) // 2
        y = available.y() + (available.height() - diameter) // 2
        if self.button.diameter != diameter:
            self.button.set_diameter(diameter)
        target_position = QPoint(x, y)
        if self.button.pos() != target_position:
            self.button.move(target_position)


class PulseButton(QPushButton):
    """Circular, animated Connect button synchronized with Tor's actual lifecycle."""

    _STATE_TIMING = {
        "disconnected": (1800, 2600),
        "connecting": (760, 1280),
        "connected": (1350, 2100),
        "disconnect": (2050, 2900),
        "stopping": (980, 1550),
    }
    _MOTION_TEMPO = {"ripple": 1.0, "orbit": 1.25, "sparks": 0.85, "breathe": 1.65}

    def __init__(self, text="CONNECT"):
        super().__init__(text)
        self._diameter = 264
        self.setFixedSize(self._diameter, self._diameter)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setProperty("buttonOwnsFocusRing", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = "disconnected"
        self.connected = False
        self.hovered = False
        self._pulse_radius = 103.0
        self._halo_radius = 115.0

        self.outer_anim = QPropertyAnimation(self, b"pulseRadius", self)
        self.outer_anim.setStartValue(101)
        self.outer_anim.setEndValue(124)
        self.outer_anim.setLoopCount(-1)
        self.outer_anim.setEasingCurve(QEasingCurve.Type.Linear)

        self.halo_anim = QPropertyAnimation(self, b"haloRadius", self)
        self.halo_anim.setStartValue(108)
        self.halo_anim.setEndValue(127)
        self.halo_anim.setLoopCount(-1)
        self.halo_anim.setEasingCurve(QEasingCurve.Type.Linear)

        self._connected_feedback_timer = QTimer(self)
        self._connected_feedback_timer.setSingleShot(True)
        self._connected_feedback_timer.timeout.connect(self._finish_connected_feedback)
        self._live_resize_active = False
        self.set_appearance(CONFIG.get("mode", "dark"))

    @property
    def motion(self):
        return self._motion

    def set_appearance(self, mode):
        theme = visual_theme_key()
        self._motion = VISUAL_THEMES[theme].motion
        self._palette = desktop_palette(mode, theme)
        self._animations_enabled = system_animations_enabled()
        self._apply_motion_timing()
        self._sync_animations()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_animations()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._sync_animations()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and hasattr(self, "_animations_enabled"):
            self._sync_animations()

    def _sync_animations(self):
        """Avoid decorative repaint work while hidden, disabled or resizing."""
        animate = self.isVisible() and self.isEnabled() and self._animations_enabled
        for animation in (self.outer_anim, self.halo_anim):
            if not animate or (animation is self.halo_anim and self._motion != "ripple"):
                animation.stop()
            elif self._live_resize_active:
                if animation.state() == QAbstractAnimation.State.Running:
                    animation.pause()
            elif animation.state() == QAbstractAnimation.State.Paused:
                animation.resume()
            elif animation.state() == QAbstractAnimation.State.Stopped:
                animation.start()

    @property
    def state(self):
        return self._state

    @property
    def diameter(self) -> int:
        return self._diameter

    def set_diameter(self, diameter: int) -> None:
        """Resize the animated Connect control while preserving its circular proportions."""
        diameter = max(96, min(420, int(diameter)))
        if diameter == self._diameter:
            return
        self._diameter = diameter
        # Only update the layout constraint when the computed target changes.
        self.setFixedSize(diameter, diameter)
        # PulseButtonHost positions this child directly; it is not a layout item.
        # Avoid a parent layout negotiation every time the circle changes size.
        self.update()

    def set_live_resize_active(self, active: bool) -> None:
        """Pause decorative pulses during live resizing without resetting their phase."""
        if self._live_resize_active != active:
            self._live_resize_active = active
            self._sync_animations()
            self.update()

    def _apply_motion_timing(self):
        # Bootstrap stays more energetic than idle, at each theme's own tempo.
        duration, halo_duration = self._STATE_TIMING[self._state]
        tempo = self._MOTION_TEMPO[self._motion]
        for animation, base in ((self.outer_anim, duration), (self.halo_anim, halo_duration)):
            target = round(base * tempo)
            if animation.duration() != target:
                animation.setDuration(target)

    def _set_state(self, state, text):
        self._connected_feedback_timer.stop()
        self._state = state
        self.connected = state in {"connected", "disconnect", "stopping"}
        self._apply_motion_timing()
        set_localized_text(self, text)
        self.update()

    def set_connecting(self):
        self._set_state("connecting", "CONNECTING…")
        set_localized_tooltip(self, "Starting Tor and waiting for bootstrap to complete.")

    def set_connected(self, connected):
        """Show a brief success acknowledgement, then leave a red Disconnect button."""
        if not connected:
            self._set_state("disconnected", "CONNECT")
            set_localized_tooltip(self, "Connect to Tor.")
            return
        self._set_state("connected", "CONNECTED")
        set_localized_tooltip(self, "Tor is connected. Disconnect from Tor.")
        self._connected_feedback_timer.start(1000)

    def _finish_connected_feedback(self):
        if self._state == "connected":
            self._set_state("disconnect", "DISCONNECT")

    def set_disconnect_available(self):
        """Keep a retryable Disconnect action visible after a partial shutdown."""
        self._set_state("disconnect", "DISCONNECT")
        set_localized_tooltip(self, "A TorProxy service is still active. Click to retry disconnecting it.")

    def set_disconnecting(self):
        self._set_state("stopping", "DISCONNECTING…")
        set_localized_tooltip(self, "Stopping Tor and the local proxy.")

    def enterEvent(self, event):
        self.hovered = True
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        self.hovered = False
        super().leaveEvent(event)
        self.update()

    def _paint_decoration(self, painter, center, scale, color, activity):
        phase = (self._pulse_radius - 101) / 23 if self._animations_enabled else 0.25
        intensity = 1.0 if activity else 0.58

        def ring(radius, alpha, width=1.5):
            ink = QColor(color)
            ink.setAlpha(round(alpha * intensity))
            painter.setPen(QPen(ink, width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, radius * scale, radius * scale)

        if self._motion == "orbit":
            # A comet sweeps around a fixed track, leaving a fading trail.
            ring(115, 70)
            radius = 115 * scale
            track = QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)
            head = -phase * 360
            ink = QColor(color)
            for index in range(8):
                ink.setAlpha(round((200 - index * 22) * intensity))
                painter.setPen(QPen(ink, max(1.0, (3.4 - index * 0.25) * scale)))
                painter.drawArc(track, round((head + index * 13) * 16), 13 * 16)
            painter.setPen(Qt.PenStyle.NoPen)
            ink.setAlpha(round(245 * intensity))
            painter.setBrush(ink)
            angle = phase * 2 * pi
            position = center + QPointF(radius * cos(angle), radius * sin(angle))
            painter.drawEllipse(position, 4 * scale, 4 * scale)
        elif self._motion == "sparks":
            # Three staggered bursts travel outward and taper into sparks.
            for index in range(12):
                progress = (phase + (index % 3) / 3) % 1.0
                angle = index * pi / 6
                length = 2 + 7 * (1 - progress)
                ray = QPointF(cos(angle) * scale, sin(angle) * scale)
                radius = 102 + 19 * progress
                ink = QColor(color)
                ink.setAlpha(round(235 * intensity * sin(pi * progress)))
                width = max(1.0, (3.3 - 2 * progress) * scale)
                painter.setPen(QPen(ink, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawLine(center + ray * radius, center + ray * (radius + length))
        elif self._motion == "breathe":
            # A continuous frosted halo opens outward, then gently draws back in.
            breath = (1 - cos(phase * 2 * pi)) / 2
            radius = 106 + 12 * breath
            ring(radius, 24 + 25 * breath, (8 + 6 * breath) * scale)
            ring(radius, 86 + 65 * breath, max(1.0, 2 * scale))
            ring(radius + 5 * breath, 55 * breath, max(1.0, scale))
        else:
            # Two outward waves ease out and fade, with a steady inner edge.
            halo = (self._halo_radius - 108) / 19 if self._animations_enabled else 0.54
            ring(101, 45)
            ring(103 + 21 * (1 - (1 - phase) ** 2), 175 * sin(pi * phase), max(1.0, 2 * scale))
            ring(105 + 22 * (1 - (1 - halo) ** 2), 115 * sin(pi * halo))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        center = QRectF(self.rect()).center()
        p = self._palette
        # Ready, stopping and disconnect retain semantic colors in each theme.
        colors = {
            "disconnected": (p.primary, p.primary_hover, p.accent),
            "connecting": (p.primary, p.primary_hover, p.accent),
            "connected": ("#17694d", "#147453", p.success),
            "disconnect": ("#9b2e48", "#b03955", p.danger),
            "stopping": ("#805018", "#8d5a1d", p.warning),
        }
        base, hover, decoration = colors[self._state]
        fill = QColor(hover if self.hovered else base)
        if self.isDown():
            fill = fill.darker(116)
        if not self.isEnabled():
            fill = QColor(p.border)

        scale = min(self.width(), self.height()) / 264.0
        if self.isEnabled():
            self._paint_decoration(
                painter, center, scale, decoration,
                activity=self._state in {"connecting", "stopping"},
            )

        main_radius = int(96 * scale)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawEllipse(center, main_radius, main_radius)
        if has_keyboard_focus(self):
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(p.accent), 2))
            painter.drawEllipse(center, main_radius + 2.5, main_radius + 2.5)

        painter.setPen(QColor("#ffffff" if self.isEnabled() else p.disabled))
        font = painter.font()
        font.setBold(True)
        base_font_size = 13 if self._state in {"connecting", "stopping"} else 14
        font.setPointSize(max(10, int(round(base_font_size * min(1.0, scale * 1.25)))))
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
        painter.end()

    def getPulseRadius(self):
        return float(self._pulse_radius)

    def setPulseRadius(self, value):
        self._pulse_radius = float(value)
        self.update()

    pulseRadius = Property(float, getPulseRadius, setPulseRadius)

    def getHaloRadius(self):
        return float(self._halo_radius)

    def setHaloRadius(self, value):
        self._halo_radius = float(value)
        self.update()

    haloRadius = Property(float, getHaloRadius, setHaloRadius)
