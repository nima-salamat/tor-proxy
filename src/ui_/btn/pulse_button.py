import time
from math import cos, pi, sin

from config import CONFIG
from ui_.window.button_focus import has_keyboard_focus
from ui_.window.design import VISUAL_THEMES, desktop_palette, visual_theme_key
from ui_.window.i18n import (
    get_language_manager, set_localized_text, set_localized_tooltip, translate_text,
)
from ui_.window.theme import system_animations_enabled
from PySide6.QtWidgets import QPushButton, QWidget, QSizePolicy
from PySide6.QtCore import (
    Qt, QEvent, QPoint, QPointF, QRectF, QEasingCurve, QAbstractAnimation,
    QPropertyAnimation, Property, QTimer
)
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap, QPainterPath
from torproxy.paths import resource_path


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
        self._floating_button = None
        self._floating_button_margin = 16

    def set_floating_button(self, button, *, margin: int = 16) -> None:
        """Attach a small overlay action to the lower-left corner of the Connect viewport."""
        self._floating_button = button
        self._floating_button_margin = max(0, int(margin))
        button.setParent(self)
        button.show()
        self._sync_floating_button_geometry()
        button.raise_()

    @staticmethod
    def diameter_for_size(width: int, height: int) -> int:
        width = int(width)
        height = int(height)
        return min(420, max(96, width - 48), max(96, height - 20))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_button_geometry()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_button_geometry()

    def _sync_button_geometry(self):
        if not self.isVisible():
            return
        available = self.contentsRect()
        diameter = self.diameter_for_size(available.width(), available.height())

        x = available.x() + (available.width() - diameter) // 2
        y = available.y() + (available.height() - diameter) // 2
        if self.button.diameter != diameter:
            self.button.set_diameter(diameter)
        target_position = QPoint(x, y)
        if self.button.pos() != target_position:
            self.button.move(target_position)
        self._sync_floating_button_geometry()

    def _sync_floating_button_geometry(self) -> None:
        button = getattr(self, "_floating_button", None)
        if button is None or not button.isVisible():
            return
        available = self.contentsRect()
        margin = self._floating_button_margin
        x = available.left() + margin
        y = available.bottom() - button.height() + 1 - margin
        target = QPoint(max(available.left(), x), max(available.top(), y))
        if button.pos() != target:
            button.move(target)


class PulseButton(QPushButton):
    """Themed circular Connect button synchronized with Tor's lifecycle."""

    _STATE_TIMING = {
        "disconnected": (1800, 2600),
        "connecting": (760, 1280),
        "reconnecting": (760, 1280),
        "connected": (1350, 2100),
        "disconnect": (2050, 2900),
        "stopping": (980, 1550),
    }
    _MOTION_TEMPO = {"ripple": 1.0, "orbit": 1.25, "sparks": 0.85, "breathe": 1.65}
    _THEME_STATE_COLORS = {
        "violet": {
            "connecting": ("#8655b4", "#9b69ca", "#d8b7ff"),
            "connected": ("#24694f", "#2d7b5d", "#83dfb3"),
            "disconnect": ("#8d354e", "#a4445d", "#ff9aaa"),
            "stopping": ("#76501f", "#91652b", "#f0c077"),
        },
        "lagoon": {
            "connecting": ("#08766f", "#0b8b82", "#91eee0"),
            "connected": ("#276b55", "#328267", "#8ce2b9"),
            "disconnect": ("#854151", "#9d5262", "#ffabb5"),
            "stopping": ("#6b5b2c", "#82703a", "#e4ce83"),
        },
        "ember": {
            "connecting": ("#a94e25", "#c45b29", "#ffc28f"),
            "connected": ("#4e6b38", "#618448", "#bbdf91"),
            "disconnect": ("#963b32", "#b0483d", "#ffaaa0"),
            "stopping": ("#a15e1e", "#bd7025", "#ffd08d"),
        },
        "glacier": {
            "connecting": ("#2868a8", "#347dc1", "#b9dcff"),
            "connected": ("#286b61", "#348278", "#9ce4d0"),
            "disconnect": ("#873f59", "#9f506a", "#ffadbf"),
            "stopping": ("#655b42", "#7d704f", "#dfcd9a"),
        },
    }

    def __init__(self, text="CONNECT"):
        super().__init__(text)
        self.setObjectName("connectPulseButton")
        # PulseButton paints its own circular geometry. Prevent QSS from
        # painting the palette's rectangular button background behind it.
        self.setStyleSheet(
            "QPushButton#connectPulseButton { background: transparent; border: none; padding: 0; margin: 0; }"
        )
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self._diameter = 264
        # The host positions this child manually. Keep a stable legal size range
        # and resize it without publishing a changing sizeHint on every WM_SIZE.
        self.setMinimumSize(96, 96)
        self.setMaximumSize(420, 420)
        self.resize(self._diameter, self._diameter)
        # Load the original idle/connected artwork. It is clipped to a circle
        # only while painting; the source image files remain unchanged.
        self._source_idle_circle_pixmap = QPixmap(
            resource_path("assets/icon.png")
        )
        self._source_connected_circle_pixmap = QPixmap(
            resource_path("assets/icon-connected.png")
        )
        self._idle_circle_pixmap = QPixmap()
        self._connected_circle_pixmap = QPixmap()
        # These colors depend only on the source artwork, not on its display size.
        # Sample them once instead of converting the source image on each resize.
        self._idle_circle_backdrop_color = self._sample_circle_backdrop(
            self._source_idle_circle_pixmap
        )
        self._connected_circle_backdrop_color = self._sample_circle_backdrop(
            self._source_connected_circle_pixmap
        )
        self._circle_background_dpr = 0.0
        self._circle_background_refresh_pending = False
        self._refresh_circle_backgrounds()
        self._show_image_artwork = bool(CONFIG.get("connect_button_show_image", False))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setProperty("buttonOwnsFocusRing", True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = "disconnected"
        self.connected = False
        self.hovered = False
        self._pulse_radius = 103.0
        self._halo_radius = 115.0
        self._phase_started_at = time.monotonic()
        self._pulse_phase_started_at = self._phase_started_at
        self._halo_phase_started_at = self._phase_started_at
        self._live_resize_active = False
        # QPropertyAnimation drivers are paused during native sizing, so use a
        # lightweight repaint timer to keep the monotonic pulse phase visible.
        self._live_resize_refresh_timer = QTimer(self)
        self._live_resize_refresh_timer.setInterval(33)
        self._live_resize_refresh_timer.timeout.connect(self.update)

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
        self._connecting_dots = 0
        self._connecting_dots_timer = QTimer(self)
        self._connecting_dots_timer.setInterval(700)
        self._connecting_dots_timer.timeout.connect(self._advance_connecting_dots)
        self.set_appearance(CONFIG.get("mode", "dark"))

    @property
    def motion(self):
        return self._motion

    def set_appearance(self, mode):
        """Update colors without restarting the live Connect animation phase."""
        theme = visual_theme_key()
        next_motion = VISUAL_THEMES[theme].motion
        now = time.monotonic()
        if hasattr(self, "_motion") and next_motion != self._motion:
            duration, halo_duration = self._STATE_TIMING[self._state]
            old_tempo = self._MOTION_TEMPO[self._motion]
            pulse_progress = (
                ((now - self._pulse_phase_started_at) * 1000.0)
                % max(1.0, duration * old_tempo)
            ) / max(1.0, duration * old_tempo)
            halo_progress = (
                ((now - self._halo_phase_started_at) * 1000.0)
                % max(1.0, halo_duration * old_tempo)
            ) / max(1.0, halo_duration * old_tempo)
            next_tempo = self._MOTION_TEMPO[next_motion]
            self._pulse_phase_started_at = (
                now - pulse_progress * duration * next_tempo / 1000.0
            )
            self._halo_phase_started_at = (
                now - halo_progress * halo_duration * next_tempo / 1000.0
            )
        self._motion = next_motion
        self._palette = desktop_palette(mode, theme)
        self._animations_enabled = system_animations_enabled()
        # A theme repaint is not a Tor lifecycle transition. Keep the existing
        # animation clocks and connecting-dot cadence instead of resetting them.
        if self._state in {"connecting", "reconnecting"}:
            if not self._connecting_dots_timer.isActive():
                self._connecting_dots_timer.start()
        else:
            self._connecting_dots_timer.stop()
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
        if (
            event.type() == getattr(QEvent.Type, "DevicePixelRatioChange", None)
            and hasattr(self, "_source_idle_circle_pixmap")
        ):
            if self._live_resize_active:
                self._circle_background_refresh_pending = True
            else:
                self._refresh_circle_backgrounds()
            self.update()

    def _sync_animations(self):
        """Pause decorative animation work during native resizing.

        The paint routine derives its visual phase from monotonic time, so
        pausing Qt's animation drivers does not reset or rewind the artwork.
        Geometry-triggered paints still render the current phase while sizing.
        """
        # A temporarily disabled Connect button still needs to show its
        # idle/connecting motion while core services are being prepared.
        animate = self.isVisible() and self._animations_enabled

        for animation in (self.outer_anim, self.halo_anim):
            should_run = animate and (
                animation is not self.halo_anim or self._motion == "ripple"
            )
            state = animation.state()
            if not should_run:
                if state != QAbstractAnimation.State.Stopped:
                    animation.stop()
            elif self._live_resize_active:
                # Avoid independent 60 FPS repaint work competing with the
                # native WM_SIZING loop. The host still repaints on geometry
                # changes, and _refresh_animation_phase() stays time-based.
                if state == QAbstractAnimation.State.Running:
                    animation.pause()
            elif state == QAbstractAnimation.State.Paused:
                animation.resume()
            elif state == QAbstractAnimation.State.Stopped:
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
        # PulseButton is manually positioned inside PulseButtonHost, not managed
        # by a layout. Change its geometry without changing layout constraints.
        self.resize(diameter, diameter)
        if self._live_resize_active:
            # Scaling both source PNGs with SmoothTransformation for every
            # WM_SIZE blocks Qt's GUI thread. Stretch the last cached pixmap
            # during the drag and rebuild a crisp cache once on release.
            self._circle_background_refresh_pending = True
        else:
            self._refresh_circle_backgrounds()
        self.update()

    def _refresh_circle_backgrounds(self) -> None:
        """Scale the original source images for circular display without cropping."""
        if not hasattr(self, "_source_idle_circle_pixmap"):
            return

        dpr = max(1.0, float(self.devicePixelRatioF()))
        # Match the existing circular face, but leave a narrow safety margin so
        # the artwork never touches or spills over the antialiased circle edge.
        circle_diameter = 192.0 * (self._diameter / 264.0)
        logical_size = max(1, int(round(circle_diameter * 0.94)))
        pixel_size = max(1, int(round(logical_size * dpr)))

        def fit(source: QPixmap) -> QPixmap:
            if source.isNull():
                return QPixmap()
            fitted = source.scaled(
                pixel_size,
                pixel_size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            fitted.setDevicePixelRatio(dpr)
            return fitted

        self._idle_circle_pixmap = fit(self._source_idle_circle_pixmap)
        self._connected_circle_pixmap = fit(self._source_connected_circle_pixmap)
        self._circle_background_dpr = dpr
        self._circle_background_refresh_pending = False

    @staticmethod
    def _sample_circle_backdrop(source: QPixmap) -> QColor:
        """Get an opaque edge color to fill transparent rounded-square corners."""
        if source.isNull():
            return QColor()

        image = source.toImage()
        center_x = image.width() // 2
        # The top-center edge contains only the artwork's dark background.
        # Walk a little inward to handle antialiased or transparent outer pixels.
        scan_limit = max(1, int(image.height() * 0.12))
        for y in range(scan_limit):
            sample = image.pixelColor(center_x, y)
            if sample.alpha() >= 250:
                return QColor(sample.red(), sample.green(), sample.blue(), 255)
        return QColor()

    def _active_circle_background(self) -> QPixmap:
        """Return the original idle/connected artwork for the current lifecycle state."""
        if self.connected and not self._connected_circle_pixmap.isNull():
            return self._connected_circle_pixmap
        return self._idle_circle_pixmap

    def _active_circle_backdrop_color(self) -> QColor:
        """Return an opaque color behind transparent source-image corners."""
        if self.connected and self._connected_circle_backdrop_color.isValid():
            return self._connected_circle_backdrop_color
        return self._idle_circle_backdrop_color

    @property
    def image_enabled(self) -> bool:
        """Whether the original TorProxy artwork is shown on the button face."""
        return self._show_image_artwork

    def set_image_enabled(self, enabled: bool) -> None:
        """Show or hide the button artwork without changing its lifecycle state."""
        enabled = bool(enabled)
        if enabled == self._show_image_artwork:
            return
        self._show_image_artwork = enabled
        self.update()

    def _theme_overlay_color(self) -> QColor:
        """Return a low-opacity wash using the currently selected theme color."""
        overlay = QColor(self._palette.primary)
        overlay.setAlpha(42)
        return overlay

    def _label_text_color(self) -> QColor:
        """Use white labels consistently over the dark text backplate."""
        return QColor("#ffffff")

    def _label_backplate_rect(self, content_width: float, line_height: float, scale: float) -> QRectF:
        """Return a centered capsule rect sized to the current label."""
        pad_x = max(9.0, 11.0 * scale)
        pad_y = max(5.0, 6.0 * scale)
        width = min(self.width() - 12.0, float(content_width) + 2.0 * pad_x)
        height = min(self.height() - 12.0, float(line_height) + 2.0 * pad_y)
        return QRectF(
            (self.width() - width) / 2.0,
            (self.height() - height) / 2.0,
            width,
            height,
        )

    def _paint_label_backplate(
        self, painter: QPainter, content_width: float, line_height: float, scale: float
    ) -> None:
        """Paint a translucent high-contrast capsule behind the button label."""
        rect = self._label_backplate_rect(content_width, line_height, scale)
        radius = rect.height() / 2.0
        painter.save()
        painter.setPen(QPen(QColor(255, 255, 255, 92), max(1.0, scale)))
        painter.setBrush(QColor(3, 10, 22, 184))
        painter.drawRoundedRect(rect, radius, radius)
        painter.restore()

    def set_live_resize_active(self, active: bool) -> None:
        """Pause decorative animation work and defer artwork resampling during native sizing."""
        active = bool(active)
        if active == self._live_resize_active:
            return
        self._live_resize_active = active
        if not active and self._circle_background_refresh_pending:
            # One high-quality resample at the settled geometry replaces the
            # dozens of synchronous image transforms performed during a drag.
            self._refresh_circle_backgrounds()
        self._sync_animations()
        self.update()

    def _refresh_animation_phase(self) -> None:
        """Derive visual phase from monotonic time, independent of Qt animation ticks."""
        if not self._animations_enabled:
            return
        duration, halo_duration = self._STATE_TIMING[self._state]
        tempo = self._MOTION_TEMPO[self._motion]
        now = time.monotonic()
        pulse_period = max(1.0, duration * tempo)
        halo_period = max(1.0, halo_duration * tempo)
        pulse_elapsed = max(
            0.0, (now - self._pulse_phase_started_at) * 1000.0
        )
        halo_elapsed = max(
            0.0, (now - self._halo_phase_started_at) * 1000.0
        )
        self._pulse_radius = 101.0 + 23.0 * (
            (pulse_elapsed % pulse_period) / pulse_period
        )
        self._halo_radius = 108.0 + 19.0 * (
            (halo_elapsed % halo_period) / halo_period
        )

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
        self._connecting_dots_timer.stop()
        self._state = state
        self.connected = state in {"connected", "disconnect", "stopping"}
        self._phase_started_at = time.monotonic()
        self._pulse_phase_started_at = self._phase_started_at
        self._halo_phase_started_at = self._phase_started_at
        self._apply_motion_timing()
        set_localized_text(self, text)
        self.update()

    def set_connecting(self):
        self._connecting_dots = 0
        self._set_state("connecting", "CONNECTING")
        self._render_connecting_label()
        self._connecting_dots_timer.start()
        set_localized_tooltip(self, "Starting Tor and waiting for bootstrap to complete.")

    def set_reconnecting(self):
        """Keep the live service action visible while the supervisor restores Tor egress."""
        self._connecting_dots = 0
        self._set_state("reconnecting", "RECONNECTING")
        self._connecting_dots_timer.start()
        set_localized_tooltip(
            self,
            "Tor connectivity is being restored. Click to stop TorProxy.",
        )

    def _advance_connecting_dots(self):
        if self._state not in {"connecting", "reconnecting"}:
            self._connecting_dots_timer.stop()
            return
        self._connecting_dots = (self._connecting_dots + 1) % 4
        self.update()

    def _render_connecting_label(self):
        # Keep the accessible button label stable. The changing dots are
        # painted separately in a reserved slot beside the fixed caption.
        set_localized_text(self, "CONNECTING")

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

    @staticmethod
    def _orbit_point(center: QPointF, radius: float, phase: float) -> QPointF:
        """Map a normalized phase to a constant-angular-speed circular orbit."""
        angle = 2.0 * pi * (float(phase) % 1.0)
        return QPointF(
            center.x() + cos(angle) * radius,
            center.y() + sin(angle) * radius,
        )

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
            # Keep the track and moving beads on the same analytic circle.
            # Direct trigonometry gives each revolution constant angular speed
            # and avoids rebuilding a curve and resolving its points per frame.
            orbit_radius = 102.0 * scale
            track_rect = QRectF(
                center.x() - orbit_radius,
                center.y() - orbit_radius,
                orbit_radius * 2.0,
                orbit_radius * 2.0,
            )
            ink = QColor(color)
            ink.setAlpha(round(55 * intensity))
            painter.setPen(QPen(ink, max(1.0, 1.2 * scale)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(track_rect)

            ink = QColor(color)
            for index in range(6):
                point = self._orbit_point(
                    center, orbit_radius, phase - index * 0.018
                )
                ink.setAlpha(round((215 - index * 29) * intensity))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(ink)
                size = max(1.5, (3.6 - index * 0.35) * scale)
                painter.drawEllipse(point, size, size)

            painter.setPen(Qt.PenStyle.NoPen)
            ink.setAlpha(round(245 * intensity))
            painter.setBrush(ink)
            painter.drawEllipse(
                self._orbit_point(center, orbit_radius, phase),
                4 * scale,
                4 * scale,
            )
        elif self._motion == "sparks":
            # Sixteen simultaneous rays keep a complete sunburst visible at every phase.
            ring(101, 28)
            for index in range(16):
                progress = phase
                angle = index * (2 * pi / 16)
                length = 3 + 4 * (1 - progress)
                ray = QPointF(cos(angle) * scale, sin(angle) * scale)
                radius = 102 + 12 * progress
                ink = QColor(color)
                ink.setAlpha(round((155 + 75 * sin(pi * progress)) * intensity))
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
            ring(100, 34)
            ring(101 + 16 * (1 - (1 - phase) ** 2), 175 * sin(pi * phase), max(1.0, 2 * scale))
            ring(104 + 17 * (1 - (1 - halo) ** 2), 115 * sin(pi * halo))

    def paintEvent(self, event):
        del event
        self._refresh_animation_phase()
        painter = QPainter(self)
        if not painter.isActive():
            return
        self._paint_button_contents(painter)
        painter.end()

    def paint_theme_transition(self, painter, offset):
        """Draw only the live circular artwork over a theme-transition snapshot.

        Do not call QWidget.render here: its default window-background pass can
        turn a transparent circular button into a square palette-colored tile.
        Reuse the exact custom paint routine, translated into the overlay.
        """
        self._refresh_animation_phase()
        painter.save()
        painter.translate(offset)
        self._paint_button_contents(painter)
        painter.restore()

    def _paint_button_contents(self, painter):
        painter.setFont(self.font())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        center = QRectF(self.rect()).center()
        p = self._palette
        # Ready, stopping and disconnect retain semantic colors in each theme.
        theme_colors = self._THEME_STATE_COLORS.get(visual_theme_key(), self._THEME_STATE_COLORS["violet"])
        colors = {
            "disconnected": (p.primary, p.primary_hover, p.accent),
            "connecting": theme_colors["connecting"],
            "reconnecting": theme_colors["connecting"],
            "connected": theme_colors["connected"],
            "disconnect": theme_colors["disconnect"],
            "stopping": theme_colors["stopping"],
        }
        base, hover, decoration = colors[self._state]
        fill = QColor(hover if self.hovered else base)
        if self.isDown():
            fill = fill.darker(116)
        if not self.isEnabled():
            fill = QColor(p.border)

        scale = min(self.width(), self.height()) / 264.0
        if self._animations_enabled:
            # Keep the animation visible while Connect is intentionally
            # disabled during startup/preflight. Use the muted theme color so
            # the button remains clearly unavailable without looking frozen.
            decoration_color = decoration if self.isEnabled() else p.muted
            self._paint_decoration(
                painter,
                center,
                scale,
                decoration_color,
                activity=(
                    self.isEnabled()
                    and self._state in {"connecting", "reconnecting", "stopping"}
                ),
            )

        main_radius = int(96 * scale)
        shape_rect = QRectF(
            center.x() - main_radius, center.y() - main_radius,
            main_radius * 2, main_radius * 2,
        )
        background = (
            self._active_circle_background()
            if self._show_image_artwork
            else QPixmap()
        )
        if not background.isNull():
            # The original PNGs have transparent, rounded-square corners. Fill
            # the complete circular face first so those gaps cannot expose the
            # rectangular button/page background.
            backdrop = self._active_circle_backdrop_color()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(backdrop if backdrop.isValid() else fill)
            painter.drawEllipse(shape_rect)

            # During native sizing the cached pixmap can intentionally lag the
            # widget diameter. Draw it into the current target rect instead of
            # allocating and smoothly scaling two new pixmaps for each WM_SIZE.
            image_size = max(1, int(round(192.0 * scale * 0.94)))
            image_rect = QRectF(
                center.x() - image_size / 2.0,
                center.y() - image_size / 2.0,
                image_size,
                image_size,
            )
            # Clip the source artwork to a true circle. KeepAspectRatio above
            # prevents stretching and preserves the full illustration.
            circle_clip = QPainterPath()
            circle_clip.addEllipse(shape_rect)
            painter.save()
            painter.setClipPath(circle_clip)
            painter.setRenderHint(
                QPainter.RenderHint.SmoothPixmapTransform,
                not self._live_resize_active,
            )
            painter.drawPixmap(image_rect, background, QRectF(background.rect()))

            # Add a subtle wash from the active desktop theme. Keeping it inside
            # the same circular clip tints the artwork without covering its edges.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._theme_overlay_color())
            painter.drawEllipse(shape_rect)
            painter.restore()
        else:
            # Graceful fallback for unpackaged/development builds with missing
            # assets; the normal packaged app always uses the supplied artwork.
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawEllipse(shape_rect)

        if has_keyboard_focus(self):
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(p.accent), 2))
            focus_rect = shape_rect.adjusted(-2.5, -2.5, 2.5, 2.5)
            painter.drawEllipse(focus_rect)

        font = painter.font()
        font.setBold(True)
        if self._show_image_artwork:
            # Artwork mode uses a dedicated high-contrast label treatment.
            base_font_size = (
                14 if self._state in {"connecting", "reconnecting", "stopping"} else 15
            )
        else:
            # No-artwork mode preserves the original, unobtrusive Connect label.
            base_font_size = (
                13 if self._state in {"connecting", "reconnecting", "stopping"} else 14
            )
        font.setPointSize(max(10, int(round(base_font_size * min(1.0, scale * 1.25)))))
        painter.setFont(font)

        if self._show_image_artwork:
            metrics = painter.fontMetrics()
            text_color = self._label_text_color()

            def draw_label(rect, label, alignment):
                # A one-pixel dark offset gives the white glyphs a crisp edge
                # over detailed artwork, including the brightest highlights.
                painter.save()
                painter.translate(0, max(1.0, scale))
                painter.setPen(QColor(0, 0, 0, 210))
                painter.drawText(rect, alignment, label)
                painter.restore()
                painter.setPen(text_color)
                painter.drawText(rect, alignment, label)

            if self._state in {"connecting", "reconnecting"}:
                manager = get_language_manager()
                language = manager.language if manager is not None else "en"
                caption_key = "CONNECTING" if self._state == "connecting" else "RECONNECTING"
                caption = translate_text(caption_key, language)
                caption_width = metrics.horizontalAdvance(caption)
                dots_width = metrics.horizontalAdvance("...")
                gap = max(2, round(2 * scale))
                total_width = caption_width + dots_width + gap
                self._paint_label_backplate(painter, total_width, metrics.height(), scale)
                left = (self.width() - total_width) / 2
                dots = "." * self._connecting_dots
                if language == "fa":
                    dots_rect = QRectF(left, 0, dots_width, self.height())
                    caption_rect = QRectF(
                        left + dots_width + gap, 0, caption_width, self.height()
                    )
                    draw_label(
                        dots_rect, dots,
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    )
                    draw_label(
                        caption_rect,
                        "\u2067" + caption + "\u2069",
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    )
                else:
                    caption_rect = QRectF(left, 0, caption_width, self.height())
                    dots_rect = QRectF(
                        left + caption_width + gap, 0, dots_width, self.height()
                    )
                    draw_label(
                        caption_rect, caption,
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    )
                    draw_label(
                        dots_rect, dots,
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    )
            else:
                label = self.text()
                label_width = metrics.horizontalAdvance(label)
                self._paint_label_backplate(painter, label_width, metrics.height(), scale)
                draw_label(self.rect(), label, Qt.AlignmentFlag.AlignCenter)
        else:
            # Restore the pre-image text rendering verbatim: no capsule, no
            # shadow, and the original disabled-state text color.
            painter.setPen(QColor("#ffffff" if self.isEnabled() else p.disabled))
            if self._state in {"connecting", "reconnecting"}:
                manager = get_language_manager()
                language = manager.language if manager is not None else "en"
                caption_key = "CONNECTING" if self._state == "connecting" else "RECONNECTING"
                caption = translate_text(caption_key, language)
                metrics = painter.fontMetrics()
                caption_width = metrics.horizontalAdvance(caption)
                dots_width = metrics.horizontalAdvance("...")
                gap = max(2, round(2 * scale))
                total_width = caption_width + dots_width + gap
                left = (self.width() - total_width) / 2
                dots = "." * self._connecting_dots
                if language == "fa":
                    painter.drawText(
                        QRectF(left, 0, dots_width, self.height()),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        dots,
                    )
                    painter.drawText(
                        QRectF(left + dots_width + gap, 0, caption_width, self.height()),
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        "\u2067" + caption + "\u2069",
                    )
                else:
                    painter.drawText(
                        QRectF(left, 0, caption_width, self.height()),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        caption,
                    )
                    painter.drawText(
                        QRectF(left + caption_width + gap, 0, dots_width, self.height()),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        dots,
                    )
            else:
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())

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
