"""Low-cost full-window cross-fade for the application's live theme transition."""
from __future__ import annotations

import logging
import time

from PySide6.QtCore import (
    QEvent,
    QEasingCurve,
    QPoint,
    QRect,
    Qt,
    QVariantAnimation,
    QTimer,
    Signal,
)
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

logger = logging.getLogger(__name__)


class ThemeCrossfade(QWidget):
    """Fade one cached old frame over the newly themed live widget tree.

    Telegram Android animates registered theme colors between their old and new
    values on each frame. Qt stylesheets do not expose equivalent per-widget
    color bindings, so TorProxy uses one alpha-composited old-frame snapshot:
    the full new interface remains live underneath and is revealed uniformly.
    This avoids the expensive antialiased path/clip work of the former circular
    reveal and gives every part of the window the same smooth transition.
    """

    finished = Signal()

    def __init__(
        self,
        parent: QWidget,
        old_snapshot: QPixmap,
        duration_ms: int = 300,
        live_widgets=(),
    ) -> None:
        super().__init__(parent)
        self._old_snapshot = old_snapshot
        self._new_snapshot = None
        self._live_widgets = tuple(
            widget for widget in live_widgets if widget is not None
        )
        self._progress = 0.0
        self._duration_ms = max(1, int(duration_ms))
        self._paint_frames = 0
        self._paint_total_ms = 0.0
        self._paint_max_ms = 0.0

        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("background: transparent; border: none;")
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)

        self._animation = QVariantAnimation(self)
        self._animation.setDuration(self._duration_ms)
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._animation.valueChanged.connect(self._set_progress)
        self._animation.finished.connect(self._finish)
        self._live_refresh_timer = QTimer(self)
        self._live_refresh_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._live_refresh_timer.setInterval(16)
        self._live_refresh_timer.timeout.connect(self.update)

    @property
    def progress(self) -> float:
        return self._progress

    def set_new_snapshot(self, snapshot: QPixmap) -> bool:
        """Install the fully themed frame that the transition will blend to."""
        if snapshot is None or snapshot.isNull():
            return False
        self._new_snapshot = snapshot
        self.update()
        return True

    def start(self) -> None:
        # Keep the old frame fully opaque until every visible page has the new
        # palette. The animation then blends two complete frames together.
        if self._new_snapshot is None:
            return
        if self._live_widgets and not self._live_refresh_timer.isActive():
            self._live_refresh_timer.start()
        self._animation.start()

    def cancel(self) -> None:
        self._animation.stop()
        self._live_refresh_timer.stop()
        self.hide()
        self.deleteLater()

    def _set_progress(self, value) -> None:
        self._progress = max(0.0, min(1.0, float(value)))
        self.update()

    def _finish(self) -> None:
        self._progress = 1.0
        self._live_refresh_timer.stop()
        self.update()
        self.hide()
        if self._paint_frames:
            average_ms = self._paint_total_ms / self._paint_frames
            log = logger.info if self._paint_max_ms >= 16.0 else logger.debug
            log(
                "Theme cross-fade rendered %d frames; average paint %.1f ms, max %.1f ms.",
                self._paint_frames,
                average_ms,
                self._paint_max_ms,
            )
        self.finished.emit()
        self.deleteLater()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # During style preparation the old snapshot stays opaque; repaint the
        # live Connect artwork at its own 60 Hz cadence until the new frame lands.
        if self._live_widgets and not self._live_refresh_timer.isActive():
            self._live_refresh_timer.start()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parent() and event.type() == QEvent.Type.Resize:
            self.setGeometry(self.parent().rect())
        return super().eventFilter(watched, event)

    def paintEvent(self, event) -> None:
        del event
        started = time.perf_counter()
        painter = QPainter(self)
        if not painter.isActive():
            return

        # A single cached pixmap blit is substantially cheaper than rebuilding
        # and rasterizing a full-window odd-even clip path on every animation frame.
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._new_snapshot is not None:
            painter.setOpacity(1.0)
            painter.drawPixmap(self.rect(), self._new_snapshot)
            painter.setOpacity(1.0 - self._progress)
            painter.drawPixmap(self.rect(), self._old_snapshot)
        else:
            # During style preparation, freeze the old frame completely while
            # allowing the separately repainted Connect control to remain live.
            painter.setOpacity(1.0)
            painter.drawPixmap(self.rect(), self._old_snapshot)

        # Draw live controls through their own custom painter, not QWidget.render.
        # This preserves their current animation frame without asking Qt to paint
        # a rectangular styled background around a circular custom widget.
        painter.setOpacity(1.0)
        for widget in self._live_widgets:
            try:
                if not widget.isVisible():
                    continue
                paint_live = getattr(widget, "paint_theme_transition", None)
                if not callable(paint_live):
                    continue
                top_left = self.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0)))
                painter.save()
                painter.setClipRect(
                    QRect(top_left, widget.size()),
                    Qt.ClipOperation.IntersectClip,
                )
                paint_live(painter, top_left)
                painter.restore()
            except RuntimeError:
                # A page may be destroyed while the main window is closing.
                continue
        painter.end()

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self._paint_frames += 1
        self._paint_total_ms += elapsed_ms
        self._paint_max_ms = max(self._paint_max_ms, elapsed_ms)
