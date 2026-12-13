"""Reusable tray and window-frame overlays plus deferred-activity event filter."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QObject, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QFrame, QMenu, QWidget


class RoundedPopupMenu(QMenu):
    """Frameless popup menu whose single rounded surface is painted by QSS."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        # When the user clicks the owning toolbar button, dismiss the popup
        # without replaying that same mouse event to the button and reopening it.
        self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def set_surface_colors(self, surface: str, border: str) -> None:
        """Synchronize the native palette with the active application theme."""
        palette = self.palette()
        palette.setColor(palette.ColorRole.Window, QColor(surface))
        palette.setColor(palette.ColorRole.Mid, QColor(border))
        self.setPalette(palette)
        self.update()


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


class NativeClientSurface(QWidget):
    """Paint the Linux client canvas with transparent, rounded lower corners.

    The native window manager keeps ownership of the title bar and outer frame.
    Only the client-area background is antialiased here, so the compositor can
    show the desktop through the lower corners without making the window
    frameless or applying a coarse QWidget mask.
    """

    DEFAULT_CORNER_RADIUS = 14.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("nativeClientSurface")
        # This is the opaque canvas underneath transparent pages and loading
        # placeholders. Qt fills its palette before paintEvent; paintEvent then
        # clears only the two lower-corner cutouts and redraws the rounded canvas.
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(True)
        self._corner_radius = self.DEFAULT_CORNER_RADIUS

    def set_corner_radius(self, radius: float) -> None:
        """Update only the lower client-corner radius; zero restores square edges."""
        try:
            radius = max(0.0, float(radius))
        except (TypeError, ValueError, OverflowError):
            radius = self.DEFAULT_CORNER_RADIUS
        if radius != self._corner_radius:
            self._corner_radius = radius
            self.update()

    def paintEvent(self, event):
        del event
        rect = QRectF(self.rect())
        if rect.width() <= 0.0 or rect.height() <= 0.0:
            return

        painter = QPainter(self)
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Clear any stale backing-store pixels before painting the rounded
        # opaque canvas. The top-level Linux QMainWindow has an alpha channel.
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 0))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        radius = min(
            self._corner_radius,
            rect.width() / 2.0,
            rect.height() / 2.0,
        )
        path = QPainterPath()
        if radius <= 0.0:
            path.addRect(rect)
        else:
            left, top = rect.left(), rect.top()
            right, bottom = rect.right(), rect.bottom()
            path.moveTo(left, top)
            path.lineTo(right, top)
            path.lineTo(right, bottom - radius)
            path.quadTo(right, bottom, right - radius, bottom)
            path.lineTo(left + radius, bottom)
            path.quadTo(left, bottom, left, bottom - radius)
            path.closeSubpath()

        painter.fillPath(
            path,
            self.palette().color(QPalette.ColorRole.Window),
        )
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

    def _sync_parent_geometry(self, *, force_update=False):
        parent = self.parentWidget()
        if parent is None:
            return
        target = parent.rect()
        if self.geometry() != target:
            # setGeometry() already invalidates the changed widget region.
            # Avoid queuing a second full overlay paint for every resize frame.
            self.setGeometry(target)
        elif force_update:
            self.update()

    def set_border(
        self, width: int, mode: str, *, square_edges=(), round_corners: bool = True
    ) -> bool:
        """Update the decorative frame to match the native window-corner policy."""
        width = max(0, min(8, int(width)))
        dark = str(mode).strip().lower() == "dark"
        color = QColor("#66768b" if dark else "#78869a")
        edges = self._normalize_square_edges(square_edges)
        corner_radius = 8.0 if round_corners else 0.0
        style = (width, color.rgba(), edges, corner_radius)
        changed = style != self._last_frame_style
        self._border_width = width
        self._border_color = color
        self._square_edges = edges
        self._corner_radius = corner_radius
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
        if watched is self.parentWidget():
            if event.type() == QEvent.Type.Resize:
                self._sync_parent_geometry()
            elif event.type() == QEvent.Type.Show:
                self._sync_parent_geometry(force_update=True)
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
