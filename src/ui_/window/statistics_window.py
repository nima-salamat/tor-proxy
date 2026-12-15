"""Live proxy traffic statistics and session-local charts."""
from __future__ import annotations

import json
import logging
import math
import time
from datetime import datetime
from collections import deque
from dataclasses import dataclass

import qtawesome as qta
from PySide6.QtCore import Qt, QTimer, QThreadPool, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QBoxLayout,
    QScrollArea,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ui_.window.design import desktop_palette
from ui_.window.i18n import set_localized_text
from config import CONFIG
from proxy import get_traffic_direction_snapshot
from torproxy.traffic_history import TrafficHistoryStore
from ui_.worker.worker import Worker

logger = logging.getLogger(__name__)


def _safe_non_negative_int(value) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def format_bytes(value: float, *, per_second: bool = False) -> str:
    value = max(0.0, float(value))
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    unit_index = 0
    while value >= 1024.0 and unit_index < len(units) - 1:
        value /= 1024.0
        unit_index += 1
    if unit_index == 0:
        formatted = f"{value:.0f} {units[unit_index]}"
    elif value >= 100:
        formatted = f"{value:.0f} {units[unit_index]}"
    elif value >= 10:
        formatted = f"{value:.1f} {units[unit_index]}"
    else:
        formatted = f"{value:.2f} {units[unit_index]}"
    return formatted + ("/s" if per_second else "")


def _nice_axis_max(value: float) -> float:
    if value <= 0:
        return 1.0
    power = 10 ** math.floor(math.log10(value))
    scaled = value / power
    factor = 1 if scaled <= 1 else 2 if scaled <= 2 else 5 if scaled <= 5 else 10
    return factor * power


def _hysteretic_bucket(
    value: int, thresholds: tuple[int, ...], previous: int | None, margin: int = 18
) -> int:
    """Keep the current responsive bucket until a breakpoint is crossed decisively."""
    if previous is None:
        return sum(int(value) >= threshold for threshold in thresholds)
    bucket = max(0, min(len(thresholds), int(previous)))
    while bucket < len(thresholds) and int(value) >= thresholds[bucket] + margin:
        bucket += 1
    while bucket > 0 and int(value) < thresholds[bucket - 1] - margin:
        bucket -= 1
    return bucket


def _hysteretic_below(
    value: int, threshold: int, previous: bool | None, margin: int = 18
) -> bool:
    if previous is None:
        return int(value) < int(threshold)
    boundary = int(threshold) + margin if previous else int(threshold) - margin
    return int(value) < boundary


@dataclass(frozen=True, slots=True)
class _TrafficSample:
    timestamp: float
    total_bytes: int
    upload_bytes: int
    download_bytes: int
    bytes_per_second: float


class TrafficChart(QWidget):
    """Small native Qt chart; avoids a heavyweight plotting dependency."""

    def __init__(self, chart_kind: str, parent=None):
        super().__init__(parent)
        self.chart_kind = chart_kind
        self._samples: list[_TrafficSample] = []
        self._history_values: list[float] | None = None
        self._history_upload_values: list[float] | None = None
        self._history_download_values: list[float] | None = None
        self._history_period_seconds = 3600
        self._history_buckets: list[dict[str, int]] = []
        self._hovered_volume_index: int | None = None
        self._dark = True
        self.setMouseTracking(True)
        self.setMinimumWidth(0)
        self.setMinimumHeight(205)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)

    def set_samples(self, samples: list[_TrafficSample]) -> None:
        self._samples = samples
        self.update()

    def apply_theme(self, mode: str) -> None:
        self._dark = mode == "dark"
        self.update()

    def _colors(self):
        """Use the selected visual palette instead of legacy light/dark constants."""
        palette = desktop_palette("dark" if self._dark else "light")
        return (
            QColor(palette.surface),
            QColor(palette.border),
            QColor(palette.muted),
            QColor(palette.accent),
            QColor(palette.success),
        )

    def _chart_values(self, now: float) -> list[float]:
        if self.chart_kind == "rate":
            return [sample.bytes_per_second for sample in self._samples[-60:]]
        if self._history_values is not None:
            return list(self._history_values)
        buckets = [0.0] * 60
        for sample in self._samples:
            minutes_ago = int(max(0.0, now - sample.timestamp) // 60)
            if minutes_ago < 60:
                buckets[59 - minutes_ago] += sample.total_bytes
        return buckets

    def set_history(self, buckets: list[dict[str, int]], period_seconds: int) -> None:
        self._history_buckets = [
            {
                "timestamp": _safe_non_negative_int(bucket.get("timestamp", 0)),
                "total_bytes": _safe_non_negative_int(bucket.get("total_bytes", 0)),
                "upload_bytes": _safe_non_negative_int(bucket.get("upload_bytes", 0)),
                "download_bytes": _safe_non_negative_int(bucket.get("download_bytes", 0)),
            }
            for bucket in buckets
        ]
        self._history_values = [float(bucket["total_bytes"]) for bucket in self._history_buckets]
        self._history_upload_values = [float(bucket["upload_bytes"]) for bucket in self._history_buckets]
        self._history_download_values = [float(bucket["download_bytes"]) for bucket in self._history_buckets]
        self._history_period_seconds = max(60, int(period_seconds))
        self._hovered_volume_index = None
        self.update()

    def _plot_rect(self) -> QRectF:
        """Calculate a chart plot area that respects its width and tick labels."""
        rect = self.rect()
        now = self._samples[-1].timestamp if self._samples else time.monotonic()
        values = self._chart_values(now)
        max_value = _nice_axis_max(max(values, default=0.0))
        metrics = QFontMetrics(QFont(self.font().family(), 8))
        axis_labels = [
            format_bytes(max_value * tick / 4, per_second=self.chart_kind == "rate")
            for tick in range(5)
        ]
        axis_width = max(
            43,
            min(88, max(metrics.horizontalAdvance(label) for label in axis_labels) + 10),
        )
        left = axis_width + 7
        return QRectF(
            left,
            10,
            max(1, rect.width() - left - 12),
            max(1, rect.height() - 49),
        )

    def _volume_bar_rect(self, index: int) -> QRectF:
        """Return the painted area for one transfer-volume bucket."""
        values = self._history_values or []
        if self.chart_kind != "volume" or not values or not 0 <= index < len(values):
            return QRectF()

        plot = self._plot_rect()
        if plot.width() < 72 or plot.height() < 60:
            return QRectF()

        max_value = _nice_axis_max(max(values, default=0.0))
        slot = plot.width() / len(values)
        bar_width = max(1.0, slot * 0.62)
        upload = self._history_upload_values[index] if self._history_upload_values else 0.0
        download = self._history_download_values[index] if self._history_download_values else 0.0
        total_height = plot.height() * ((upload + download) / max_value)
        if total_height <= 0:
            return QRectF()
        x = plot.left() + slot * index + (slot - bar_width) / 2
        return QRectF(x, plot.bottom() - total_height, bar_width, total_height)

    def _volume_bucket_index_at(self, x: float, y: float) -> int | None:
        """Find the visible transfer-volume bar under the pointer."""
        values = self._history_values or []
        if self.chart_kind != "volume" or not values:
            return None
        plot = self._plot_rect()
        if plot.width() < 72 or not plot.contains(QPointF(x, y)):
            return None
        slot = plot.width() / len(values)
        index = int((x - plot.left()) / slot)
        if not 0 <= index < len(values):
            return None
        return index if self._volume_bar_rect(index).contains(QPointF(x, y)) else None

    def _volume_tooltip(self, index: int) -> str:
        """Format the time bucket and directional volume for a hover popup."""
        if not 0 <= index < len(self._history_buckets):
            return ""
        bucket = self._history_buckets[index]
        timestamp = bucket["timestamp"]
        if timestamp <= 0:
            time_label = "Time unavailable"
        else:
            start = datetime.fromtimestamp(timestamp)
            if index + 1 < len(self._history_buckets):
                end_timestamp = self._history_buckets[index + 1]["timestamp"]
            elif index > 0:
                end_timestamp = timestamp + max(
                    60, timestamp - self._history_buckets[index - 1]["timestamp"]
                )
            else:
                end_timestamp = timestamp + self._history_period_seconds
            end = datetime.fromtimestamp(max(timestamp, end_timestamp))
            if start.date() == end.date():
                time_label = f"{start:%d %b %Y, %H:%M} – {end:%H:%M}"
            else:
                time_label = f"{start:%d %b %Y, %H:%M} – {end:%d %b %Y, %H:%M}"

        _background, _grid, _text, upload_color, download_color = self._colors()
        return (
            f"<b>{time_label}</b><br>"
            f"<b>Total: {format_bytes(bucket['total_bytes'])}</b><br>"
            f"<span style='color:{upload_color.name()};'>↑ Uploaded: "
            f"{format_bytes(bucket['upload_bytes'])}</span><br>"
            f"<span style='color:{download_color.name()};'>↓ Downloaded: "
            f"{format_bytes(bucket['download_bytes'])}</span>"
        )

    def mouseMoveEvent(self, event) -> None:
        if self.chart_kind == "volume":
            position = event.position()
            index = self._volume_bucket_index_at(position.x(), position.y())
            if index is None:
                if self._hovered_volume_index is not None:
                    QToolTip.hideText()
                self._hovered_volume_index = None
                self.unsetCursor()
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                if index != self._hovered_volume_index:
                    QToolTip.showText(
                        event.globalPosition().toPoint(),
                        self._volume_tooltip(index),
                        self,
                    )
                self._hovered_volume_index = index
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        QToolTip.hideText()
        self._hovered_volume_index = None
        self.unsetCursor()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _background, grid_color, text_color, accent, download_color = self._colors()
        rect = self.rect()
        plot = self._plot_rect()
        if plot.width() < 72 or plot.height() < 60:
            painter.end()
            return

        samples = self._samples
        now = samples[-1].timestamp if samples else time.monotonic()
        values = self._chart_values(now)
        max_value = _nice_axis_max(max(values, default=0.0))
        painter.setFont(QFont(self.font().family(), 8))
        painter.setPen(QPen(grid_color, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        for tick in range(5):
            ratio = tick / 4
            y = plot.bottom() - plot.height() * ratio
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            value = max_value * ratio
            label = format_bytes(value, per_second=self.chart_kind == "rate")
            painter.setPen(text_color)
            painter.drawText(
                QRectF(0, y - 9, plot.left() - 8, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
            painter.setPen(QPen(grid_color, 1))

        if self.chart_kind == "rate":
            visible = self._samples[-60:]
            if not visible or max(sample.bytes_per_second for sample in visible) <= 0:
                painter.setPen(text_color)
                painter.drawText(
                    plot,
                    Qt.AlignmentFlag.AlignCenter,
                    "Waiting for proxied traffic…",
                )
            elif len(visible) == 1:
                y = plot.bottom() - (visible[0].bytes_per_second / max_value) * plot.height()
                painter.setPen(QPen(accent, 2))
                painter.drawPoint(QPointF(plot.center().x(), y))
            else:
                path = QPainterPath()
                for index, sample in enumerate(visible):
                    x = plot.left() + (plot.width() * index / (len(visible) - 1))
                    y = plot.bottom() - (sample.bytes_per_second / max_value) * plot.height()
                    if index == 0:
                        path.moveTo(x, y)
                    else:
                        path.lineTo(x, y)
                painter.setPen(QPen(accent, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                painter.drawPath(path)
                last = visible[-1]
                last_y = plot.bottom() - (last.bytes_per_second / max_value) * plot.height()
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawEllipse(QPointF(plot.right(), last_y), 3.2, 3.2)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            uploads = self._history_upload_values or [0.0] * len(values)
            downloads = self._history_download_values or [0.0] * len(values)
            for index, value in enumerate(values):
                slot = plot.width() / max(1, len(values))
                bar_width = max(1.0, slot * 0.62)
                upload = uploads[index] if index < len(uploads) else 0.0
                download = downloads[index] if index < len(downloads) else 0.0
                # Stacked directional bars preserve the total height while showing
                # the upload/download composition in the selected persistent range.
                download_height = plot.height() * (download / max_value)
                upload_height = plot.height() * (upload / max_value)
                x = plot.left() + slot * index + (slot - bar_width) / 2
                bottom = plot.bottom()
                if download_height > 0:
                    painter.setBrush(download_color)
                    painter.drawRoundedRect(
                        QRectF(x, bottom - download_height, bar_width, download_height),
                        2.0, 2.0,
                    )
                    bottom -= download_height
                if upload_height > 0:
                    painter.setBrush(accent)
                    painter.drawRoundedRect(
                        QRectF(x, bottom - upload_height, bar_width, upload_height),
                        2.0, 2.0,
                    )
            if not any(values):
                painter.setPen(text_color)
                painter.drawText(
                    plot,
                    Qt.AlignmentFlag.AlignCenter,
                    "No traffic recorded in this window",
                )

        painter.setPen(text_color)
        if self.chart_kind == "rate":
            labels = ("60 s ago", "30 s", "now")
            compact_labels = ("-60s", "-30s", "Now")
        elif self._history_period_seconds <= 3600:
            labels = ("60 min ago", "30 min", "now")
            compact_labels = ("-60m", "-30m", "Now")
        elif self._history_period_seconds <= 86400:
            labels = ("24 h ago", "12 h", "now")
            compact_labels = ("-24h", "-12h", "Now")
        elif self._history_period_seconds <= 604800:
            labels = ("7 d ago", "3.5 d", "now")
            compact_labels = ("-7d", "-3.5d", "Now")
        else:
            labels = ("30 d ago", "15 d", "now")
            compact_labels = ("-30d", "-15d", "Now")
        if rect.width() < 470:
            labels = compact_labels
        if rect.width() < 350:
            labels = (labels[0], "", labels[2])
        label_width = min(90, max(48, int(plot.width() / 2)))
        label_rects = (
            QRectF(plot.left(), plot.bottom() + 7, label_width, 17),
            QRectF(plot.center().x() - label_width / 2, plot.bottom() + 7, label_width, 17),
            QRectF(plot.right() - label_width, plot.bottom() + 7, label_width, 17),
        )
        alignments = (
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
        )
        for label, label_rect, alignment in zip(labels, label_rects, alignments):
            if label:
                painter.drawText(label_rect, alignment, label)
        painter.end()


class StatisticsWindow(QWidget):
    """Statistics page for persisted aggregate traffic and live session telemetry."""

    def __init__(self, proxy_widget, parent=None, *, history_store=None):
        super().__init__(parent)
        self.proxy_widget = proxy_widget
        self._owner = parent
        self.history_store = history_store or TrafficHistoryStore(initialize=False)
        self._history_pool = QThreadPool(self)
        self._history_pool.setMaxThreadCount(1)
        self._history_load_worker = None
        self._history_refresh_pending = False
        self._history_loaded = False
        self._persistent_totals_cache = {
            "total_bytes": 0, "upload_bytes": 0, "download_bytes": 0, "updated_at": 0
        }
        self._session_tracker = getattr(parent, "_traffic_session_state", None)
        self.setObjectName("statisticsPage")
        self._dark = CONFIG["mode"] == "dark"
        self._started_at = (
            float(self._session_tracker.get("started_at", time.monotonic()))
            if isinstance(self._session_tracker, dict) else time.monotonic()
        )
        self._last_sample_at = self._started_at
        self._last_total_bytes = 0
        self._last_directions = {"upload": 0, "download": 0}
        self._session_upload = 0
        self._session_download = 0
        self._current_rate = 0.0
        self._peak_rate = 0.0
        self._samples: deque[_TrafficSample] = deque(maxlen=3600)
        self._samples.append(_TrafficSample(self._started_at, 0, 0, 0, 0.0))
        self.metric_values: dict[str, QLabel] = {}
        self._statistics_layout_mode = None

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("statisticsScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.content_widget = QWidget(self.scroll_area)
        self.content_widget.setObjectName("statisticsContent")
        self.content_widget.setMinimumWidth(0)
        root = QVBoxLayout(self.content_widget)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(12)
        self.scroll_area.setWidget(self.content_widget)
        shell.addWidget(self.scroll_area)

        header = QHBoxLayout()
        self.header_layout = header
        header.setSpacing(12)
        self.back_button = QPushButton("Back to Home", self)
        self.back_button.setObjectName("statisticsBackButton")
        self.back_button.setIcon(qta.icon("fa6s.arrow-left"))
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self._back_home)
        header.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignLeft)

        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        self.title_label = QLabel("Traffic statistics")
        self.title_label.setObjectName("statisticsTitle")
        self.subtitle_label = QLabel("Live throughput · persistent traffic history across restarts")
        self.subtitle_label.setObjectName("statisticsSubtle")
        self.subtitle_label.setMinimumWidth(0)
        self.subtitle_label.setWordWrap(True)
        title_column.addWidget(self.title_label)
        title_column.addWidget(self.subtitle_label)
        header.addLayout(title_column, 1)

        self.connection_state = QLabel()
        self.connection_state.setObjectName("statisticsConnectionState")
        self.connection_state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.connection_state.setMinimumWidth(0)
        self.connection_state.setWordWrap(True)
        header.addWidget(self.connection_state)
        root.addLayout(header)

        metrics_grid = QGridLayout()
        self.metrics_grid = metrics_grid
        self.metric_cards: list[QFrame] = []
        metrics_grid.setContentsMargins(0, 0, 0, 0)
        metrics_grid.setHorizontalSpacing(12)
        metrics_grid.setVerticalSpacing(10)
        metric_specs = (
            ("lifetime", "TOTAL TRAFFIC", "All-time total · persisted"),
            ("session", "THIS RUN", "Since this app started"),
            ("upload", "UPLOADED", "Tracked since history was enabled"),
            ("download", "DOWNLOADED", "Tracked since history was enabled"),
            ("current", "CURRENT RATE", "Approximate · 1-second samples"),
            ("peak", "PEAK RATE", "Highest observed this run"),
        )
        for index, (key, caption_text, hint_text) in enumerate(metric_specs):
            card = QFrame(self)
            card.setObjectName("statisticsMetricCard")
            card.setMinimumWidth(0)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 11, 14, 10)
            card_layout.setSpacing(3)
            caption = QLabel(caption_text, card)
            caption.setObjectName("statisticsMetricCaption")
            value = QLabel("0 B", card)
            value.setObjectName("statisticsMetricValue")
            value.setMinimumWidth(0)
            value.setWordWrap(True)
            hint = QLabel(hint_text, card)
            hint.setObjectName("statisticsMetricHint")
            hint.setWordWrap(True)
            card_layout.addWidget(caption)
            card_layout.addWidget(value)
            card_layout.addWidget(hint)
            self.metric_cards.append(card)
            metrics_grid.addWidget(card, index // 3, index % 3)
            self.metric_values[key] = value
        root.addLayout(metrics_grid)

        history_controls = QHBoxLayout()
        history_controls.setContentsMargins(0, 0, 0, 0)
        history_controls.setSpacing(8)
        history_label = QLabel("TRAFFIC HISTORY")
        history_label.setObjectName("statisticsChartTitle")
        self.history_range_combo = QComboBox(self)
        self.history_range_combo.setObjectName("statisticsHistoryRange")
        for label, seconds in (
            ("Last hour", 3600),
            ("24 hours", 86400),
            ("7 days", 604800),
            ("30 days", 2592000),
        ):
            self.history_range_combo.addItem(label, seconds)
        self.history_range_combo.currentIndexChanged.connect(self.refresh_persistent_history)
        history_controls.addWidget(history_label)
        history_controls.addWidget(self.history_range_combo)
        history_controls.addStretch(1)
        root.addLayout(history_controls)

        history_status_row = QHBoxLayout()
        history_status_row.setContentsMargins(0, 0, 0, 0)
        history_status_row.setSpacing(8)
        self.history_status_label = QLabel("", self)
        self.history_status_label.setObjectName("statisticsHistoryStatus")
        self.history_status_label.setWordWrap(True)
        self.history_status_label.hide()
        self.history_retry_button = QPushButton("Retry", self)
        self.history_retry_button.setObjectName("statisticsHistoryRetry")
        self.history_retry_button.setToolTip("Retry loading saved traffic history")
        self.history_retry_button.clicked.connect(self.refresh_persistent_history)
        self.history_retry_button.hide()
        history_status_row.addWidget(self.history_status_label, 1)
        history_status_row.addWidget(self.history_retry_button)
        root.addLayout(history_status_row)

        charts = QGridLayout()
        self.charts_grid = charts
        charts.setContentsMargins(0, 0, 0, 0)
        charts.setHorizontalSpacing(12)
        charts.setVerticalSpacing(12)
        self.rate_chart = TrafficChart("rate", self)
        self.volume_chart = TrafficChart("volume", self)
        self.rate_panel = self._make_chart_panel(
            "LIVE THROUGHPUT", "Bytes transferred per second · recent 60 seconds", self.rate_chart
        )
        self.volume_panel = self._make_chart_panel(
            "TRANSFER VOLUME", "Persistent traffic volume · selected time range", self.volume_chart
        )
        self.chart_panels = [self.rate_panel, self.volume_panel]
        charts.addWidget(self.rate_panel, 0, 0)
        charts.addWidget(self.volume_panel, 0, 1)
        root.addLayout(charts, 1)


        self._apply_theme_styles()
        self._refresh_metrics()
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.sample_once)
        self.history_refresh_timer = QTimer(self)
        self.history_refresh_timer.setInterval(15000)
        self.history_refresh_timer.timeout.connect(self._refresh_history_if_visible)
        self._statistics_reflow_timer = QTimer(self)
        self._statistics_reflow_timer.setSingleShot(True)
        self._statistics_reflow_timer.setInterval(240)
        self._statistics_reflow_timer.timeout.connect(self._reflow_responsive_layout)
        self._reflow_responsive_layout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Hidden stack pages should not rebuild their grids during a window drag.
        # The current geometry is applied once when the page becomes visible.
        if self.isVisible():
            self._statistics_reflow_timer.start()

    def _reflow_grid(self, layout: QGridLayout, widgets: list[QWidget], columns: int) -> None:
        for index in range(layout.count() - 1, -1, -1):
            item = layout.itemAt(index)
            widget = item.widget()
            if widget is not None:
                layout.removeWidget(widget)
        for column in range(4):
            layout.setColumnStretch(column, 1 if column < columns else 0)
        for index, widget in enumerate(widgets):
            layout.addWidget(widget, index // columns, index % columns)

    def _reflow_responsive_layout(self) -> None:
        """Reflow KPI cards and charts before their labels or plot areas become cramped."""
        if not hasattr(self, "chart_panels"):
            return
        # Use the stable scroll-area width; viewport width can toggle when its
        # vertical scrollbar appears, feeding back into the responsive breakpoint.
        width = max(1, self.scroll_area.width())
        previous = self._statistics_layout_mode
        metric_bucket = _hysteretic_bucket(
            width, (560, 1180), previous[0] - 1 if previous is not None else None
        )
        chart_bucket = _hysteretic_bucket(
            width, (980,), previous[1] - 1 if previous is not None else None
        )
        metric_columns = metric_bucket + 1
        chart_columns = chart_bucket + 1
        narrow = _hysteretic_below(
            width, 650, previous[2] if previous is not None else None
        )
        compact_cards = _hysteretic_below(
            width, 680, previous[3] if previous is not None else None
        )
        mode = (metric_columns, chart_columns, narrow, compact_cards)
        if mode == self._statistics_layout_mode:
            return
        self._statistics_layout_mode = mode

        self._reflow_grid(self.metrics_grid, self.metric_cards, metric_columns)
        self._reflow_grid(self.charts_grid, self.chart_panels, chart_columns)
        self.header_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if narrow
            else QBoxLayout.Direction.LeftToRight
        )
        self.header_layout.setSpacing(8 if narrow else 12)
        self.header_layout.setStretch(1, 0 if narrow else 1)
        self.connection_state.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            if narrow else Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.connection_state.setWordWrap(narrow)
        self.history_range_combo.setMinimumWidth(118 if narrow else 132)

        for card in self.metric_cards:
            card.setProperty("compact", compact_cards)
            card_layout = card.layout()
            if card_layout is not None:
                margin = 11 if compact_cards else 14
                card_layout.setContentsMargins(margin, 9 if compact_cards else 11, margin, 9)
            card.style().unpolish(card)
            card.style().polish(card)

        for panel in self.chart_panels:
            panel.setMinimumWidth(0)
            panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            panel_layout = panel.layout()
            if panel_layout is not None:
                panel_layout.setContentsMargins(11, 10, 11, 8) if narrow else panel_layout.setContentsMargins(13, 11, 13, 8)

        self.rate_chart.updateGeometry()
        self.volume_chart.updateGeometry()
        self.rate_chart.update()
        self.volume_chart.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._statistics_reflow_timer.stop()
        self._reflow_responsive_layout()
        self.timer.start()
        self.history_refresh_timer.start()
        if not self._history_loaded:
            self.refresh_persistent_history()
        self.sample_once()

    def hideEvent(self, event) -> None:
        self._statistics_reflow_timer.stop()
        # Window continues collecting samples; only chart updates and database
        # reads are paused while the Statistics page is hidden.
        self.timer.stop()
        self.history_refresh_timer.stop()
        super().hideEvent(event)

    def _make_chart_panel(self, title: str, description: str, chart: TrafficChart) -> QFrame:
        panel = QFrame(self)
        panel.setObjectName("statisticsChartPanel")
        panel.setMinimumWidth(0)
        panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(13, 11, 13, 8)
        layout.setSpacing(3)
        heading = QLabel(title, panel)
        heading.setObjectName("statisticsChartTitle")
        detail = QLabel(description, panel)
        detail.setObjectName("statisticsChartDetail")
        detail.setWordWrap(True)
        layout.addWidget(heading)
        layout.addWidget(detail)
        layout.addWidget(chart, 1)
        return panel

    def _read_persistent_totals(self) -> dict[str, int]:
        # SQLite totals are refreshed asynchronously with the selected history range.
        return dict(self._persistent_totals_cache)

    def _read_total_bytes(self) -> int:
        try:
            configured_total = _safe_non_negative_int(CONFIG["data_usage"])
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            configured_total = 0
        persisted_total = self._read_persistent_totals().get("total_bytes", 0)
        return max(configured_total, _safe_non_negative_int(persisted_total))

    @staticmethod
    def _read_directions() -> dict[str, int]:
        try:
            raw = get_traffic_direction_snapshot()
        except (OSError, RuntimeError, TypeError, ValueError):
            raw = {}
        return {
            "upload": _safe_non_negative_int(raw.get("upload", 0)),
            "download": _safe_non_negative_int(raw.get("download", 0)),
        }

    def _refresh_history_if_visible(self) -> None:
        if self.isVisible():
            self.refresh_persistent_history()

    def _load_history_snapshot(self, start_timestamp: int, end_timestamp: int, period_seconds: int) -> str:
        totals = self.history_store.get_totals()
        buckets = self.history_store.load_buckets(
            start_timestamp, end_timestamp, bucket_count=60
        )
        return json.dumps({
            "totals": totals,
            "buckets": buckets,
            "period_seconds": period_seconds,
        }, separators=(",", ":"))

    def refresh_persistent_history(self, *_args) -> None:
        if self._history_load_worker is not None:
            self._history_refresh_pending = True
            return
        period_seconds = int(self.history_range_combo.currentData() or 3600)
        end_timestamp = int(time.time())
        end_timestamp = end_timestamp - end_timestamp % 60 + 60
        start_timestamp = end_timestamp - period_seconds
        worker = Worker(
            self._load_history_snapshot, start_timestamp, end_timestamp, period_seconds
        )
        worker.signals.finished.connect(self._on_history_loaded)
        worker.signals.error.connect(self._on_history_load_failed)
        self._history_load_worker = worker
        self._history_pool.start(worker)

    def _on_history_loaded(self, result: str) -> None:
        self._history_load_worker = None
        try:
            payload = json.loads(result)
            self._persistent_totals_cache = dict(payload.get("totals") or {})
            self.volume_chart.set_history(
                payload.get("buckets") or [], int(payload.get("period_seconds") or 3600)
            )
            self._history_loaded = True
            self.history_status_label.hide()
            self.history_retry_button.hide()
            self._refresh_metrics()
        except (TypeError, ValueError, KeyError) as exc:
            logger.exception("Could not apply the traffic history snapshot.")
            self._show_history_error(str(exc))
        if self._history_refresh_pending:
            self._history_refresh_pending = False
            if self.isVisible():
                self.refresh_persistent_history()

    def _on_history_load_failed(self, error: str) -> None:
        self._history_load_worker = None
        logger.warning("Could not load traffic history in the background: %s", error)
        self._show_history_error(str(error))
        if self._history_refresh_pending:
            self._history_refresh_pending = False
            if self.isVisible():
                self.refresh_persistent_history()

    def _show_history_error(self, detail: str) -> None:
        """Show a recoverable history warning without hiding live telemetry."""
        set_localized_text(
            self.history_status_label,
            "Saved traffic history is unavailable. Live throughput still works; retry or change the time range.",
        )
        self.history_status_label.show()
        self.history_retry_button.show()

        proxy_widget = getattr(self._owner, "proxyWidget", None)
        logs_widget = getattr(proxy_widget, "logs_widget", None)
        if logs_widget is not None:
            logs_widget.update_log(
                "Could not load saved traffic history: " + str(detail),
                level="warning",
            )

    def _sync_session_tracker(self) -> bool:
        tracker = self._session_tracker
        if not isinstance(tracker, dict):
            return False
        self._session_upload = max(0, int(tracker.get("session_upload", 0)))
        self._session_download = max(0, int(tracker.get("session_download", 0)))
        self._current_rate = max(0.0, float(tracker.get("current_rate", 0.0)))
        self._peak_rate = max(0.0, float(tracker.get("peak_rate", 0.0)))
        self._last_sample_at = float(tracker.get("last_sample_at", self._last_sample_at))
        self._samples = deque(
            (_TrafficSample(*sample) for sample in tracker.get("samples", ())),
            maxlen=3600,
        )
        return True

    def sample_once(self, *, now: float | None = None, total_bytes: int | None = None,
                    direction_totals: dict[str, int] | None = None) -> None:
        """Render app-lifetime samples; explicit arguments preserve deterministic tests."""
        if now is None and total_bytes is None and direction_totals is None and self._sync_session_tracker():
            self._refresh_metrics(total_bytes=self._read_total_bytes())
            samples = list(self._samples)
            self.rate_chart.set_samples(samples)
            self.volume_chart.set_samples(samples)
            return

        timestamp = time.monotonic() if now is None else float(now)
        total = self._read_total_bytes() if total_bytes is None else _safe_non_negative_int(total_bytes)
        directions = self._read_directions() if direction_totals is None else {
            "upload": _safe_non_negative_int(direction_totals.get("upload", 0)),
            "download": _safe_non_negative_int(direction_totals.get("download", 0)),
        }
        elapsed = max(0.001, timestamp - self._last_sample_at)
        upload_delta = max(0, directions["upload"] - self._last_directions["upload"])
        download_delta = max(0, directions["download"] - self._last_directions["download"])
        transfer_delta = upload_delta + download_delta
        self._session_upload += upload_delta
        self._session_download += download_delta
        self._current_rate = transfer_delta / elapsed
        self._peak_rate = max(self._peak_rate, self._current_rate)
        self._samples.append(_TrafficSample(
            timestamp,
            transfer_delta,
            upload_delta,
            download_delta,
            self._current_rate,
        ))
        self._last_sample_at = timestamp
        self._last_total_bytes = total
        self._last_directions = directions
        self._refresh_metrics(total_bytes=total, now=timestamp)
        samples = list(self._samples)
        self.rate_chart.set_samples(samples)
        self.volume_chart.set_samples(samples)

    def _refresh_metrics(self, *, total_bytes: int | None = None, now: float | None = None) -> None:
        lifetime = self._read_total_bytes() if total_bytes is None else _safe_non_negative_int(total_bytes)
        timestamp = time.monotonic() if now is None else float(now)
        session = self._session_upload + self._session_download
        elapsed = max(0.001, timestamp - self._started_at)
        average_rate = session / elapsed
        persisted = self._read_persistent_totals()
        self.metric_values["lifetime"].setText(format_bytes(max(lifetime, persisted["total_bytes"])))
        self.metric_values["session"].setText(format_bytes(session))
        self.metric_values["upload"].setText(format_bytes(persisted["upload_bytes"]))
        self.metric_values["download"].setText(format_bytes(persisted["download_bytes"]))
        self.metric_values["current"].setText(format_bytes(self._current_rate, per_second=True))
        self.metric_values["peak"].setText(format_bytes(self._peak_rate, per_second=True))
        self.metric_values["upload"].setToolTip(
            f"This run: {format_bytes(self._session_upload)}"
        )
        self.metric_values["download"].setToolTip(
            f"This run: {format_bytes(self._session_download)}"
        )
        # Keep the average available for tooltips without adding another visually noisy KPI.
        self.metric_values["session"].setToolTip(
            f"Average since launch: {format_bytes(average_rate, per_second=True)}"
        )
        self._refresh_connection_state()

    def _refresh_connection_state(self) -> None:
        running = bool(getattr(self.proxy_widget, "running", False))
        connected = bool(getattr(self.proxy_widget, "connected", False))
        if connected:
            label, state = "TOR CONNECTED", "connected"
        elif running:
            label, state = "PROXY RUNNING · TOR STARTING", "connecting"
        else:
            label, state = "PROXY STOPPED", "disconnected"
        # Compare the untranslated source value, not the Persian display text.
        # This prevents telemetry refreshes from restoring English before paint.
        source = getattr(self.connection_state, "_torproxy_i18n_source_text", None)
        if source != label:
            set_localized_text(self.connection_state, label)
            self.connection_state.setProperty("connectionState", state)
            self.connection_state.style().unpolish(self.connection_state)
            self.connection_state.style().polish(self.connection_state)

    def _back_home(self) -> None:
        show_home = getattr(self._owner, "_show_home", None)
        if callable(show_home):
            show_home()

    def apply_theme(self, mode: str) -> None:
        self._dark = mode == "dark"
        self._apply_theme_styles()
        self.rate_chart.apply_theme(mode)
        self.volume_chart.apply_theme(mode)

    def _apply_theme_styles(self) -> None:
        p = desktop_palette("dark" if self._dark else "light")
        border, surface, text, muted, accent, ok = p.border, p.surface, p.text, p.muted, p.accent, p.success
        tooltip_palette = QToolTip.palette()
        tooltip_palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(surface))
        tooltip_palette.setColor(QPalette.ColorRole.ToolTipText, QColor(text))
        QToolTip.setPalette(tooltip_palette)
        self.back_button.setIcon(qta.icon("fa6s.arrow-left", color=text))
        self.setStyleSheet(f"""
            QWidget#statisticsPage {{ background: transparent; }}
            QScrollArea#statisticsScrollArea {{ background: transparent; border: none; }}
            QWidget#statisticsContent {{ background: transparent; }}
            QWidget#statisticsPage QLabel {{ color: {text}; background: transparent; border: none; }}
            QLabel#statisticsTitle {{ font-size: 14pt; font-weight: 700; }}
            QLabel#statisticsSubtle, QLabel#statisticsChartDetail {{ color: {muted}; font-size: 10px; }}
            QLabel#statisticsHistoryStatus {{ color: {p.warning}; font-size: 10px; }}
            QPushButton#statisticsHistoryRetry {{
                min-height: 24px; padding: 0 10px; color: {accent};
                background: {surface}; border: 1px solid {border}; border-radius: 7px;
            }}
            QPushButton#statisticsHistoryRetry:hover {{ border-color: {accent}; background: {p.hover}; }}
            QLabel#statisticsMetricCaption, QLabel#statisticsChartTitle {{ color: {muted}; font-size: 10px; font-weight: 750; letter-spacing: 1px; }}
            QLabel#statisticsMetricValue {{ color: {accent}; font-size: 18px; font-weight: 750; }}
            QFrame#statisticsMetricCard[compact="true"] QLabel#statisticsMetricValue {{ font-size: 16px; }}
            QLabel#statisticsMetricHint {{ color: {muted}; font-size: 9px; }}
            QFrame#statisticsMetricCard, QFrame#statisticsChartPanel {{ background: {surface}; border: 1px solid {border}; border-radius: 12px; }}
            QPushButton#statisticsBackButton {{ color: {text}; background: transparent; border: 1px solid {border}; border-radius: 8px; padding: 8px 11px; font-weight: 650; }}
            QPushButton#statisticsBackButton:hover {{ border-color: {accent}; background: {p.hover}; }}
            QToolTip {{ color: {text}; background: {surface}; border: 1px solid {border}; border-radius: 7px; padding: 7px 9px; }}
            QLabel#statisticsConnectionState {{ color: {muted}; font-size: 10px; font-weight: 750; padding: 5px 8px; border-radius: 6px; }}
            QLabel#statisticsConnectionState[connectionState="connected"] {{ color: {ok}; }}
            QLabel#statisticsConnectionState[connectionState="connecting"] {{ color: {accent}; }}
            QLabel#statisticsConnectionState[connectionState="disconnected"] {{ color: {muted}; }}
            QComboBox#statisticsHistoryRange {{ min-height: 28px; padding: 2px 9px; border: 1px solid {border}; border-radius: 7px; background: {surface}; color: {text}; }}
            QComboBox#statisticsHistoryRange:hover {{ border-color: {accent}; }}
            QComboBox#statisticsHistoryRange QAbstractItemView {{ background: {surface}; color: {text}; border: 1px solid {border}; selection-background-color: {p.selected}; selection-color: {text}; }}
        """)


__all__ = ("StatisticsWindow", "TrafficChart", "format_bytes")
