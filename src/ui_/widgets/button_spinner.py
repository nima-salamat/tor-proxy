"""Lightweight animated spinner icons for in-flight action buttons."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QPushButton


class ButtonIconSpinner(QObject):
    """Animate a compact circular spinner in a QPushButton's existing icon slot."""

    def __init__(
        self,
        button: QPushButton,
        color_provider: Callable[[], str],
        *,
        interval_ms: int = 60,
    ) -> None:
        super().__init__(button)
        self._button = button
        self._color_provider = color_provider
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(max(30, int(interval_ms)))
        self._timer.timeout.connect(self._advance)

    @property
    def is_running(self) -> bool:
        return self._timer.isActive()

    def start(self) -> None:
        if self._timer.isActive():
            return
        self._angle = 0
        self._render_icon()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def refresh(self) -> None:
        """Repaint the icon when the button's enabled/hover/theme color changes."""
        if self._timer.isActive():
            self._render_icon()

    def _advance(self) -> None:
        self._angle = (self._angle + 24) % 360
        self._render_icon()

    def _render_icon(self) -> None:
        button = self._button
        size = button.iconSize()
        width = max(10, int(size.width()))
        height = max(10, int(size.height()))
        scale = max(1.0, float(button.devicePixelRatioF()))
        pixmap = QPixmap(
            max(1, int(round(width * scale))),
            max(1, int(round(height * scale))),
        )
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        if not painter.isActive():
            return
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            inset = max(1.4, min(width, height) * 0.16)
            spinner_rect = QRectF(
                inset,
                inset,
                max(1.0, width - inset * 2.0),
                max(1.0, height - inset * 2.0),
            )
            foreground = QColor(str(self._color_provider()))
            if not foreground.isValid():
                foreground = QColor("#dce8f4")

            track = QColor(foreground)
            track.setAlpha(72)
            track_pen = QPen(track)
            track_pen.setWidthF(1.45)
            track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(track_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(spinner_rect)

            arc_pen = QPen(foreground)
            arc_pen.setWidthF(1.8)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arc_pen)
            painter.drawArc(
                spinner_rect,
                int(self._angle * 16),
                int(248 * 16),
            )
        finally:
            painter.end()

        button.setIcon(QIcon(pixmap))
