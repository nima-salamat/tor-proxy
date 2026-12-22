"""Live Tor connection pipeline, instance health and bridge status dashboard."""
from __future__ import annotations

import statistics
import time
from collections import deque

import qtawesome as qta
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config import CONFIG
from ui_.window.design import desktop_palette
from ui_.window.i18n import set_localized_text


def derive_connection_phase(
    *,
    running: bool,
    connected: bool,
    stopping: bool,
    failed: bool,
    connect_busy: bool,
    tor_state: str,
    instances: list[dict],
    ready_instances: int,
    proxy_enabled: bool = False,
    proxy_busy: bool = False,
    proxy_applied: bool = False,
    proxy_error: str = "",
) -> dict[str, object]:
    """Convert actual runtime lifecycle data into the current and next pipeline step."""
    states = {
        str(item.get("state", "stopped") or "stopped").strip().lower()
        for item in instances
    }
    if stopping or str(tor_state).upper() == "STOPPING":
        return {
            "index": 4,
            "key": "stopping",
            "label": "DISCONNECTING",
            "detail": "Tor workers and the local gateway are shutting down.",
            "next": "Wait for the active Tor processes to stop and their listeners to close.",
        }
    if connected or ready_instances > 0:
        total = len(instances)
        partial = total > 0 and ready_instances < total
        if proxy_enabled:
            if proxy_busy:
                return {
                    "index": 5,
                    "key": "applying_proxy",
                    "label": "APPLYING SYSTEM PROXY",
                    "detail": "Tor is ready. TorProxy is applying the operating-system proxy to its local HTTP listener.",
                    "next": "Wait for the operating system to confirm the TorProxy system-proxy settings.",
                }
            if proxy_error and not proxy_applied:
                return {
                    "index": 5,
                    "key": "proxy_failed",
                    "label": "TOR READY · PROXY FAILED",
                    "detail": f"Tor is connected, but the system proxy was not applied: {proxy_error}",
                    "next": "Review the system proxy error and local HTTP proxy settings, then retry the connection.",
                }
            if not proxy_applied:
                return {
                    "index": 5,
                    "key": "proxy_pending",
                    "label": "TOR READY · SET PROXY",
                    "detail": "The Tor route is ready. The final operating-system proxy step has not yet been confirmed.",
                    "next": "Apply the system proxy to route applications through TorProxy.",
                }
            if partial:
                return {
                    "index": 5,
                    "key": "partial_proxy",
                    "label": "PARTIALLY CONNECTED · PROXY ACTIVE",
                    "detail": f"The system proxy is active. {ready_instances} of {total} Tor instances have verified network access.",
                    "next": "The supervisor is recovering remaining Tor instances while the active proxy uses healthy workers.",
                }
            return {
                "index": 5,
                "key": "connected_proxy",
                "label": "CONNECTED · SYSTEM PROXY ACTIVE",
                "detail": "Tor egress is verified, the local gateway is ready, and the operating-system proxy points to TorProxy.",
                "next": "Continue monitoring bridge usage, instance health and live network latency.",
            }
        return {
            "index": 3 if partial else 4,
            "key": "partial" if partial else "connected",
            "label": "PARTIALLY CONNECTED" if partial else "CONNECTED TO TOR",
            "detail": (
                f"{ready_instances} of {total} Tor instances have verified network access."
                if partial else
                "Tor egress is verified and the local SOCKS gateway is ready."
            ),
            "next": (
                "The supervisor is recovering the remaining instances while healthy workers keep serving traffic."
                if partial else
                "Continue monitoring bridge usage, instance health and live network latency."
            ),
        }
    if states.intersection({"ready-checking", "ready", "unhealthy", "process-identity-unverified"}):
        return {
            "index": 3,
            "key": "verifying",
            "label": "VERIFYING TOR ACCESS",
            "detail": "Tor bootstrap has reached the ControlPort stage; end-to-end SOCKS egress is being checked.",
            "next": "Run real connectivity probes against each bootstrapped Tor instance.",
        }
    if "bootstrapping" in states or str(tor_state).upper() == "BOOTSTRAPPING":
        return {
            "index": 2,
            "key": "bootstrapping",
            "label": "BOOTSTRAPPING",
            "detail": "Tor is negotiating its network path and building circuits.",
            "next": "Complete bootstrap, then verify that traffic can leave through each Tor SOCKS listener.",
        }
    if "starting" in states or (running and str(tor_state).upper() in {"STARTING", "UNKNOWN"}):
        return {
            "index": 1,
            "key": "starting",
            "label": "STARTING TOR INSTANCES",
            "detail": "The supervisor is launching isolated Tor processes and preparing their listeners.",
            "next": "Wait for each process to start and begin Tor bootstrap.",
        }
    if connect_busy:
        return {
            "index": 0,
            "key": "preflight",
            "label": "CHECKING ENVIRONMENT",
            "detail": "Checking local ports and connection prerequisites before Tor starts.",
            "next": "Finish preflight checks, then launch the configured Tor instances.",
        }
    if failed or "failed" in states:
        return {
            "index": -1,
            "key": "failed",
            "label": "CONNECTION FAILED",
            "detail": "The latest connection attempt did not reach a verified Tor route.",
            "next": "Review the instance details and Event Log, then retry Connect.",
        }
    return {
        "index": -1,
        "key": "disconnected",
        "label": "NOT CONNECTED",
        "detail": "Tor is stopped. No Tor instance is currently serving traffic.",
        "next": "Connect will check local prerequisites and start the configured Tor instances.",
    }


class StatusLatencyChart(QWidget):
    """A lightweight native sparkline for live, verified Tor instance latency."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._samples: deque[float | None] = deque(maxlen=60)
        self._dark = True
        self.setMinimumHeight(142)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def add_sample(self, value: float | None) -> None:
        self._samples.append(None if value is None else max(0.0, float(value)))
        self.update()

    def apply_theme(self, mode: str) -> None:
        self._dark = str(mode).lower() == "dark"
        self.update()

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        palette = desktop_palette("dark" if self._dark else "light")
        rect = QRectF(self.rect()).adjusted(12, 12, -12, -22)
        if rect.width() <= 20 or rect.height() <= 20:
            painter.end()
            return

        grid = QColor(palette.border)
        muted = QColor(palette.muted)
        accent = QColor(palette.accent)
        painter.setPen(QPen(grid, 1))
        for fraction in (0.0, 0.5, 1.0):
            y = rect.top() + rect.height() * fraction
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))

        values = list(self._samples)
        valid = [value for value in values if value is not None]
        if len(valid) < 2:
            painter.setPen(muted)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter,
                "Waiting for verified Tor latency samples…",
            )
            painter.end()
            return

        minimum = min(valid)
        maximum = max(valid)
        span = max(1.0, maximum - minimum)
        points = []
        count = len(values)
        for index, value in enumerate(values):
            if value is None:
                points.append(None)
                continue
            x = rect.left() + rect.width() * index / max(1, count - 1)
            y = rect.bottom() - ((value - minimum) / span) * rect.height()
            points.append(QPointF(x, y))

        path = QPainterPath()
        active = False
        for point in points:
            if point is None:
                active = False
                continue
            if not active:
                path.moveTo(point)
                active = True
            else:
                path.lineTo(point)
        painter.setPen(QPen(accent, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)
        last = next((point for point in reversed(points) if point is not None), None)
        if last is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent)
            painter.drawEllipse(last, 4.0, 4.0)

        painter.setPen(muted)
        painter.drawText(
            QRectF(rect.left(), rect.bottom() + 5, rect.width(), 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"LOW {minimum:.0f} ms",
        )
        painter.drawText(
            QRectF(rect.left(), rect.bottom() + 5, rect.width(), 16),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            f"HIGH {maximum:.0f} ms  ·  LAST 60 s",
        )
        painter.end()


class StatusPipeline(QWidget):
    """Lifecycle pipeline with an optional final operating-system proxy stage."""

    _STEPS = (
        ("01", "Preflight", "Ports & prerequisites"),
        ("02", "Launch", "Isolated Tor processes"),
        ("03", "Bootstrap", "Build Tor circuits"),
        ("04", "Verify", "Real SOCKS egress"),
        ("05", "Route", "Gateway ready"),
        ("06", "Set Proxy", "Apply OS proxy"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("statusPipeline")
        self._step_frames: list[QFrame] = []
        self._step_numbers: list[QLabel] = []
        self._step_titles: list[QLabel] = []
        self._step_arrows: list[QLabel] = []
        self._proxy_stage_enabled = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        for index, (number, title, detail) in enumerate(self._STEPS):
            frame = QFrame(self)
            frame.setObjectName("statusPipelineStep")
            frame.setProperty("stepState", "upcoming")
            frame_layout = QVBoxLayout(frame)
            frame_layout.setContentsMargins(10, 10, 10, 10)
            frame_layout.setSpacing(4)
            number_label = QLabel(number, frame)
            number_label.setObjectName("statusStepNumber")
            title_label = QLabel(title, frame)
            title_label.setObjectName("statusStepTitle")
            set_localized_text(title_label, title)
            detail_label = QLabel(detail, frame)
            detail_label.setObjectName("statusStepDetail")
            set_localized_text(detail_label, detail)
            detail_label.setWordWrap(True)
            frame_layout.addWidget(number_label)
            frame_layout.addWidget(title_label)
            frame_layout.addWidget(detail_label)
            self._step_frames.append(frame)
            self._step_numbers.append(number_label)
            self._step_titles.append(title_label)
            layout.addWidget(frame, 1)
            if index < len(self._STEPS) - 1:
                arrow = QLabel("›", self)
                arrow.setObjectName("statusPipelineArrow")
                arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
                layout.addWidget(arrow, 0)
                self._step_arrows.append(arrow)
        self.set_proxy_enabled(False)
        self.set_step(-1, "disconnected")

    def set_proxy_enabled(self, enabled: bool) -> None:
        self._proxy_stage_enabled = bool(enabled)
        self._step_frames[5].setVisible(self._proxy_stage_enabled)
        if len(self._step_arrows) >= 5:
            self._step_arrows[4].setVisible(self._proxy_stage_enabled)
        self.updateGeometry()

    def set_step(self, active_index: int, state_key: str) -> None:
        completed_states = {"connected", "connected_proxy", "partial_proxy"}
        for index, frame in enumerate(self._step_frames):
            if state_key == "stopping":
                state = "complete" if index < 4 else "active" if index == 4 else "upcoming"
            elif state_key in completed_states:
                state = "complete"
            elif state_key == "proxy_failed":
                state = "complete" if index < 5 else "failed"
            elif active_index < 0:
                state = "upcoming"
            elif index < active_index:
                state = "complete"
            elif index == active_index:
                state = "active"
            else:
                state = "upcoming"
            frame.setProperty("stepState", state)
            frame.style().unpolish(frame)
            frame.style().polish(frame)


class StatusPathDiagram(QWidget):
    """Shows the local SOCKS-to-Tor topology and which layers are currently ready."""

    _NODES = (
        ("APPLICATIONS", "Local traffic"),
        ("TORPROXY GATEWAY", "127.0.0.1 · SOCKS"),
        ("TOR INSTANCES", "Isolated workers"),
        ("TOR NETWORK", "Relays & circuits"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("statusPathDiagram")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self._node_frames = []
        self._node_titles = []
        self._node_details = []
        for index, (title, detail) in enumerate(self._NODES):
            node = QFrame(self)
            node.setObjectName("statusPathNode")
            node.setProperty("nodeState", "idle")
            node_layout = QVBoxLayout(node)
            node_layout.setContentsMargins(10, 10, 10, 10)
            node_layout.setSpacing(5)
            title_label = QLabel(title, node)
            title_label.setObjectName("statusPathTitle")
            detail_label = QLabel(detail, node)
            detail_label.setObjectName("statusPathDetail")
            detail_label.setWordWrap(True)
            node_layout.addWidget(title_label)
            node_layout.addWidget(detail_label)
            self._node_frames.append(node)
            self._node_titles.append(title_label)
            self._node_details.append(detail_label)
            layout.addWidget(node, 1)
            if index < len(self._NODES) - 1:
                arrow = QLabel("→", self)
                arrow.setObjectName("statusPathArrow")
                arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
                layout.addWidget(arrow, 0)

    def set_snapshot(self, *, running: bool, ready: int, total: int) -> None:
        states = (
            "available",
            "active" if running else "idle",
            "active" if ready else "idle",
            "active" if ready else "idle",
        )
        details = (
            "Browser · apps · system proxy",
            "Local listener" if running else "Waiting for Connect",
            f"{ready} / {total} verified" if total else "No live workers",
            "Verified egress" if ready else "Not verified",
        )
        for index, frame in enumerate(self._node_frames):
            frame.setProperty("nodeState", states[index])
            frame.style().unpolish(frame)
            frame.style().polish(frame)
            self._node_details[index].setText(details[index])


class StatusInstanceCard(QFrame):
    """One live primary Tor worker with bootstrap, health and bridge summaries."""

    _BRIDGE_PREVIEW_LIMIT = 4
    _STATE_LABELS = {
        "healthy": "LIVE",
        "ready-checking": "VERIFYING",
        "starting": "STARTING",
        "bootstrapping": "BOOTSTRAPPING",
        "unhealthy": "DEGRADED",
        "failed": "FAILED",
        "stopped": "STOPPED",
        "process-identity-unverified": "UNVERIFIED",
        "ready": "READY",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("statusInstanceCard")
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._bridge_signature = None
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 13, 14, 13)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        self.title = QLabel("INSTANCE")
        self.title.setObjectName("statusInstanceTitle")
        self.state = QLabel("STOPPED")
        self.state.setObjectName("statusInstanceState")
        self.state.setProperty("instanceState", "stopped")
        self.state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.title, 1)
        header.addWidget(self.state)
        root.addLayout(header)

        self.summary = QLabel("Waiting for runtime data")
        self.summary.setObjectName("statusInstanceSummary")
        self.summary.setWordWrap(True)
        root.addWidget(self.summary)
        self.detail = QLabel("")
        self.detail.setObjectName("statusInstanceDetail")
        self.detail.setWordWrap(True)
        self.detail.hide()
        root.addWidget(self.detail)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        self.progress_caption = QLabel("Bootstrap")
        self.progress_caption.setObjectName("statusSmallCaption")
        self.progress = QProgressBar()
        self.progress.setObjectName("statusInstanceProgress")
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        self.progress_value = QLabel("0%")
        self.progress_value.setObjectName("statusProgressValue")
        self.progress_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self.progress_caption)
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_value)
        root.addLayout(progress_row)

        bridge_header = QHBoxLayout()
        bridge_header.setSpacing(8)
        self.bridge_heading = QLabel("ASSIGNED BRIDGES")
        self.bridge_heading.setObjectName("statusSmallCaption")
        self.bridge_count = QLabel("0")
        self.bridge_count.setObjectName("statusSmallCaption")
        bridge_header.addWidget(self.bridge_heading, 1)
        bridge_header.addWidget(self.bridge_count)
        root.addLayout(bridge_header)

        self._bridge_items: list[dict] = []
        self._bridge_count = 0
        self._bridge_state = "stopped"
        self._bridge_expanded = False
        self.bridge_layout = QGridLayout()
        self.bridge_layout.setContentsMargins(0, 0, 0, 0)
        self.bridge_layout.setHorizontalSpacing(7)
        self.bridge_layout.setVerticalSpacing(7)
        self.bridge_layout.setColumnStretch(0, 1)
        self.bridge_layout.setColumnStretch(1, 1)
        root.addLayout(self.bridge_layout)

    def _set_bridge_chips(self, bridges: list[dict], bridge_count: int, state: str) -> None:
        self._bridge_items = list(bridges)
        self._bridge_count = max(int(bridge_count), len(self._bridge_items))
        self._bridge_state = str(state)
        signature = tuple(
            (
                str(item.get("transport", "")),
                str(item.get("endpoint", "")),
                str(item.get("fingerprint_hint", "")),
                bool(item.get("active", False)),
            )
            for item in self._bridge_items
        ) + (("count", self._bridge_count, self._bridge_state, self._bridge_expanded),)
        if signature == self._bridge_signature:
            return
        self._bridge_signature = signature
        self._render_bridge_chips()

    def _toggle_bridge_expansion(self) -> None:
        self._bridge_expanded = not self._bridge_expanded
        self._bridge_signature = None
        self._set_bridge_chips(
            self._bridge_items, self._bridge_count, self._bridge_state
        )

    def _render_bridge_chips(self) -> None:
        while self.bridge_layout.count():
            item = self.bridge_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

        if not self._bridge_items:
            label = QLabel("No manual bridge assignment", self)
            label.setObjectName("statusBridgeEmpty")
            self.bridge_layout.addWidget(label, 0, 0, 1, 2)
            return

        visible_bridges = (
            self._bridge_items
            if self._bridge_expanded
            else self._bridge_items[: self._BRIDGE_PREVIEW_LIMIT]
        )
        for index, bridge in enumerate(visible_bridges):
            chip = QFrame(self)
            chip.setObjectName("statusBridgeChip")
            chip.setProperty("bridgeActive", bool(bridge.get("active", False)))
            chip.setMinimumWidth(0)
            chip.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            chip_layout = QVBoxLayout(chip)
            chip_layout.setContentsMargins(8, 6, 8, 6)
            chip_layout.setSpacing(2)
            top = QHBoxLayout()
            transport = QLabel(str(bridge.get("transport", "bridge")).upper())
            transport.setObjectName("statusBridgeTransport")
            indicator = QLabel(
                "IN CIRCUIT" if bridge.get("active") else "CONFIGURED"
            )
            indicator.setObjectName("statusBridgeActivity")
            indicator.setProperty("bridgeActive", bool(bridge.get("active", False)))
            top.addWidget(transport, 1)
            top.addWidget(indicator)
            endpoint = QLabel(str(bridge.get("endpoint", "Bridge endpoint unavailable")))
            endpoint.setObjectName("statusBridgeEndpoint")
            endpoint.setMinimumWidth(0)
            endpoint.setWordWrap(True)
            endpoint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            tooltip = str(bridge.get("fingerprint_hint", "") or "")
            if tooltip:
                chip.setToolTip(f"Bridge identity hint: {tooltip}")
            chip_layout.addLayout(top)
            chip_layout.addWidget(endpoint)
            self.bridge_layout.addWidget(chip, index // 2, index % 2)

        remaining = max(0, len(self._bridge_items) - self._BRIDGE_PREVIEW_LIMIT)
        if remaining or self._bridge_expanded:
            button = QPushButton(
                "Show less" if self._bridge_expanded else f"+{remaining} more",
                self,
            )
            button.setObjectName("statusBridgeMore")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if self._bridge_expanded:
                set_localized_text(button, "Show less")
            button.clicked.connect(self._toggle_bridge_expansion)
            button_row, button_column = divmod(len(visible_bridges), 2)
            button_span = 2 if button_column == 0 else 1
            self.bridge_layout.addWidget(
                button, button_row, button_column, 1, button_span
            )

    def set_snapshot(self, item: dict, *, bridge_mode: str = "direct", builtin_bridge: str = "") -> None:
        index = int(item.get("index", 0) or 0)
        state = str(item.get("state", "stopped") or "stopped").lower()
        healthy = bool(item.get("healthy", False))
        self.title.setText(f"TOR INSTANCE {index:02d}")
        label = self._STATE_LABELS.get(state, state.replace("-", " ").upper())
        self.state.setText(label)
        state_key = "healthy" if healthy else (
            "failed" if state in {"failed", "unhealthy"} else
            "connecting" if state in {"starting", "bootstrapping", "ready-checking"} else
            "stopped"
        )
        self.state.setProperty("instanceState", state_key)
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)

        latency = item.get("latency_ms")
        latency_text = f"{float(latency):.0f} ms" if latency is not None else "—"
        active_connections = max(0, int(item.get("active_connections", 0) or 0))
        failures = max(0, int(item.get("consecutive_failures", 0) or 0))
        self.summary.setText(
            f"Latency  {latency_text}     ·     Active streams  {active_connections}     ·     Failed probes  {failures}"
        )
        detail = str(item.get("detail", "") or "")
        if detail:
            self.setToolTip(detail)
        else:
            self.setToolTip("Verified Tor process and end-to-end egress health.")
        if detail and state in {"failed", "unhealthy", "process-identity-unverified", "starting", "bootstrapping"}:
            self.detail.setText(detail[:220])
            self.detail.show()
        else:
            self.detail.clear()
            self.detail.hide()

        progress = 100 if healthy or state == "ready-checking" else max(
            0, min(100, int(item.get("bootstrap_progress", 0) or 0))
        )
        if state == "ready-checking":
            caption = "Egress verification"
        elif healthy:
            caption = "Tor bootstrap complete"
        elif state == "failed":
            caption = "Startup failed"
        elif state == "stopped":
            caption = "Not running"
        else:
            caption = "Tor bootstrap"
        self.progress_caption.setText(caption)
        self.progress.setValue(progress)
        self.progress_value.setText(f"{progress}%")

        bridges = list(item.get("bridges", []) or [])
        bridge_count = max(0, int(item.get("bridge_count", len(bridges)) or 0))
        self.bridge_count.setText(str(bridge_count))
        if not bridges and bridge_mode == "builtin":
            bridges = [{
                "transport": "built-in",
                "endpoint": builtin_bridge or "Tor Expert Bundle preset",
                "fingerprint_hint": "",
                "active": False,
            }]
        elif not bridges and bridge_mode == "direct":
            self.bridge_heading.setText("BRIDGE MODE")
            self.bridge_count.setText("DIRECT")
        else:
            self.bridge_heading.setText("ASSIGNED BRIDGES")
        self._set_bridge_chips(bridges, max(bridge_count, len(bridges)), state)


class StatusWindow(QWidget):
    """A live connection-status page driven by TorRunner's real runtime snapshot."""

    def __init__(self, proxy_widget, parent=None):
        super().__init__(parent)
        self.proxy_widget = proxy_widget
        self._owner = parent
        self._dark = CONFIG.get("mode", "dark") == "dark"
        self._instance_cards: dict[int, StatusInstanceCard] = {}
        self._metric_values: dict[str, QLabel] = {}
        self._metric_cards: list[QFrame] = []
        self._metric_grid_mode = None
        self._instance_grid_mode = None
        self.setObjectName("statusPage")

        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("statusScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.content = QWidget(self.scroll_area)
        self.content.setObjectName("statusContent")
        root = QVBoxLayout(self.content)
        root.setContentsMargins(16, 12, 16, 16)
        root.setSpacing(12)
        self.scroll_area.setWidget(self.content)
        shell.addWidget(self.scroll_area)

        header = QHBoxLayout()
        header.setSpacing(12)
        self.back_button = QPushButton("Back to Home", self)
        self.back_button.setObjectName("statusBackButton")
        self.back_button.setIcon(qta.icon("fa6s.arrow-left"))
        self.back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.back_button.clicked.connect(self._back_home)
        header.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignLeft)

        heading = QVBoxLayout()
        heading.setSpacing(2)
        self.title = QLabel("Network status")
        self.title.setObjectName("statusTitle")
        self.subtitle = QLabel("Live Tor lifecycle · instance health · bridge activity")
        self.subtitle.setObjectName("statusSubtitle")
        self.subtitle.setWordWrap(True)
        heading.addWidget(self.title)
        heading.addWidget(self.subtitle)
        header.addLayout(heading, 1)
        self.updated_at = QLabel("LIVE")
        self.updated_at.setObjectName("statusUpdatedAt")
        self.updated_at.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.updated_at)
        root.addLayout(header)

        hero = QFrame(self.content)
        hero.setObjectName("statusHero")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(16, 14, 16, 14)
        hero_layout.setSpacing(9)
        hero_top = QHBoxLayout()
        hero_top.setSpacing(10)
        hero_labels = QVBoxLayout()
        hero_labels.setSpacing(3)
        self.state_pill = QLabel("NOT CONNECTED")
        self.state_pill.setObjectName("statusStatePill")
        self.state_pill.setProperty("connectionState", "disconnected")
        self.stage_detail = QLabel("Tor is stopped.")
        self.stage_detail.setObjectName("statusStageDetail")
        self.stage_detail.setWordWrap(True)
        hero_labels.addWidget(self.state_pill)
        hero_labels.addWidget(self.stage_detail)
        hero_top.addLayout(hero_labels, 1)
        self.action_button = QPushButton("Connect", hero)
        self.action_button.setObjectName("statusActionButton")
        self.action_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_button.setMinimumWidth(126)
        self.action_button.setMinimumHeight(40)
        toggle = getattr(self.proxy_widget, "_toggle", None)
        if callable(toggle):
            self.action_button.clicked.connect(toggle)
        hero_top.addWidget(self.action_button, 0, Qt.AlignmentFlag.AlignVCenter)
        hero_layout.addLayout(hero_top)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        self.progress_caption = QLabel("TOR BOOTSTRAP")
        self.progress_caption.setObjectName("statusSmallCaption")
        self.overall_progress = QProgressBar(hero)
        self.overall_progress.setObjectName("statusOverallProgress")
        self.overall_progress.setRange(0, 100)
        self.overall_progress.setTextVisible(False)
        self.overall_progress.setFixedHeight(8)
        self.progress_value = QLabel("—")
        self.progress_value.setObjectName("statusProgressValue")
        self.progress_value.setMinimumWidth(38)
        self.progress_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self.progress_caption)
        progress_row.addWidget(self.overall_progress, 1)
        progress_row.addWidget(self.progress_value)
        hero_layout.addLayout(progress_row)

        next_row = QHBoxLayout()
        next_row.setSpacing(8)
        next_label = QLabel("UP NEXT")
        next_label.setObjectName("statusNextCaption")
        self.next_step = QLabel("Connect will check local prerequisites and start the configured Tor instances.")
        self.next_step.setObjectName("statusNextStep")
        self.next_step.setWordWrap(True)
        next_row.addWidget(next_label, 0, Qt.AlignmentFlag.AlignTop)
        next_row.addWidget(self.next_step, 1)
        hero_layout.addLayout(next_row)
        root.addWidget(hero)

        pipeline_panel = self._make_panel(
            "CONNECTION PIPELINE",
            "Follow each real stage from local checks to a verified Tor route.",
        )
        self.pipeline = StatusPipeline(pipeline_panel)
        pipeline_panel.layout().addWidget(self.pipeline)
        root.addWidget(pipeline_panel)

        topology_panel = self._make_panel(
            "NETWORK PATH",
            "The route managed by TorProxy. A node becomes active only when its runtime layer is available.",
        )
        self.topology = StatusPathDiagram(topology_panel)
        topology_panel.layout().addWidget(self.topology)
        root.addWidget(topology_panel)

        metrics_panel = self._make_panel(
            "LIVE TELEMETRY",
            "Values below are read from the running Tor pool; unavailable measurements stay unavailable.",
        )
        self.metric_grid = QGridLayout()
        self.metric_grid.setContentsMargins(0, 0, 0, 0)
        self.metric_grid.setHorizontalSpacing(9)
        self.metric_grid.setVerticalSpacing(9)
        metric_specs = (
            ("instances", "TOR INSTANCES", "Verified / live workers"),
            ("bridges", "ASSIGNED BRIDGES", "Bridge records distributed across workers"),
            ("active_bridges", "BRIDGES IN CIRCUIT", "Observed in built Tor circuits"),
            ("latency", "MEDIAN LATENCY", "Verified egress probe"),
            ("streams", "ACTIVE STREAMS", "Current gateway connections"),
            ("failures", "UNHEALTHY WORKERS", "Workers not currently verified"),
        )
        for key, caption, hint in metric_specs:
            card = QFrame(metrics_panel)
            card.setObjectName("statusMetricCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(11, 10, 11, 9)
            card_layout.setSpacing(3)
            caption_label = QLabel(caption, card)
            caption_label.setObjectName("statusMetricCaption")
            value_label = QLabel("—", card)
            value_label.setObjectName("statusMetricValue")
            value_label.setMinimumWidth(0)
            hint_label = QLabel(hint, card)
            hint_label.setObjectName("statusMetricHint")
            hint_label.setWordWrap(True)
            card_layout.addWidget(caption_label)
            card_layout.addWidget(value_label)
            card_layout.addWidget(hint_label)
            self._metric_values[key] = value_label
            self._metric_cards.append(card)
        metrics_panel.layout().addLayout(self.metric_grid)
        root.addWidget(metrics_panel)

        instances_panel = self._make_panel(
            "TOR INSTANCES",
            "Each card reflects one isolated Main Tor worker, its bootstrap progress and assigned bridges.",
        )
        self.instances_host = QWidget(instances_panel)
        self.instances_grid = QGridLayout(self.instances_host)
        self.instances_grid.setContentsMargins(0, 0, 0, 0)
        self.instances_grid.setHorizontalSpacing(10)
        self.instances_grid.setVerticalSpacing(10)
        self.instances_empty = QLabel(
            "Connect to Tor to see live instance health and bridge assignments.",
            self.instances_host,
        )
        self.instances_empty.setObjectName("statusEmpty")
        self.instances_empty.setWordWrap(True)
        self.instances_grid.addWidget(self.instances_empty, 0, 0)
        instances_panel.layout().addWidget(self.instances_host)
        root.addWidget(instances_panel)

        latency_panel = self._make_panel(
            "LIVE TOR LATENCY",
            "Median of the verified Tor egress latency samples · rolling 60-second window.",
        )
        latency_header = QHBoxLayout()
        self.latency_value = QLabel("—")
        self.latency_value.setObjectName("statusLatencyValue")
        self.latency_hint = QLabel("Waiting for a verified route")
        self.latency_hint.setObjectName("statusMetricHint")
        latency_header.addWidget(self.latency_value)
        latency_header.addStretch(1)
        latency_header.addWidget(self.latency_hint)
        latency_panel.layout().addLayout(latency_header)
        self.latency_chart = StatusLatencyChart(latency_panel)
        latency_panel.layout().addWidget(self.latency_chart)
        root.addWidget(latency_panel)

        self._reflow_timer = QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.setInterval(140)
        self._reflow_timer.timeout.connect(self._reflow_layouts)
        self._apply_theme_styles()
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(1000)
        self._refresh_timer.timeout.connect(self.refresh_status)
        self._reflow_layouts()
        self.refresh_status()

    def _make_panel(self, title: str, description: str) -> QFrame:
        panel = QFrame(self.content)
        panel.setObjectName("statusPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(13, 12, 13, 13)
        layout.setSpacing(9)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        title_label = QLabel(title, panel)
        title_label.setObjectName("statusPanelTitle")
        description_label = QLabel(description, panel)
        description_label.setObjectName("statusPanelDescription")
        description_label.setWordWrap(True)
        heading.addWidget(title_label)
        heading.addWidget(description_label)
        layout.addLayout(heading)
        return panel

    def _read_runtime_snapshot(self) -> tuple[dict, object, object]:
        tor = getattr(self.proxy_widget, "tor", None)
        snapshot = {}
        if tor is not None:
            try:
                candidate = getattr(tor, "pool_health_snapshot", {})
                snapshot = candidate if isinstance(candidate, dict) else {}
            except Exception:
                snapshot = {}
        return snapshot, tor, getattr(tor, "state", "STOPPED") if tor is not None else "STOPPED"

    def refresh_status(self) -> None:
        if not self.proxy_widget:
            return
        snapshot, tor, tor_state = self._read_runtime_snapshot()
        instances = list(snapshot.get("instances", []) or [])
        ready = max(0, int(snapshot.get("ready_instances", 0) or 0))
        total_live = max(0, int(snapshot.get("total_instances", len(instances)) or 0))
        running = bool(getattr(self.proxy_widget, "running", False))
        connected = bool(getattr(self.proxy_widget, "connected", False))
        stopping = bool(getattr(self.proxy_widget, "_stopping", False))
        failed = bool(getattr(self.proxy_widget, "failed", False))
        connect_busy = bool(getattr(self.proxy_widget, "_connect_operation_busy", False))
        proxy_mode_auto = bool(CONFIG.get("system_proxy_auto", True))
        proxy_mode = str(CONFIG.get("system_proxy_mode", "unchanged") or "unchanged")
        proxy_busy = bool(getattr(self.proxy_widget, "_system_proxy_action_busy", False))
        proxy_applied = bool(
            getattr(self.proxy_widget, "proxy_set", False)
            or getattr(self.proxy_widget, "_system_proxy_route_may_use_local_listener", False)
        )
        proxy_stage_enabled = proxy_mode_auto or proxy_mode == "set" or proxy_applied
        proxy_error = str(getattr(self.proxy_widget, "_system_proxy_last_error", "") or "")
        self.pipeline.set_proxy_enabled(proxy_stage_enabled)
        phase = derive_connection_phase(
            running=running,
            connected=connected,
            stopping=stopping,
            failed=failed,
            connect_busy=connect_busy,
            tor_state=str(getattr(tor_state, "value", tor_state)),
            instances=instances,
            ready_instances=ready,
            proxy_enabled=proxy_stage_enabled,
            proxy_busy=proxy_busy,
            proxy_applied=proxy_applied,
            proxy_error=proxy_error,
        )

        set_localized_text(self.state_pill, str(phase["label"]))
        state_key = str(phase["key"])
        self.state_pill.setProperty("connectionState", state_key)
        self.state_pill.style().unpolish(self.state_pill)
        self.state_pill.style().polish(self.state_pill)
        self.stage_detail.setText(str(phase["detail"]))
        self.next_step.setText(str(phase["next"]))
        self.pipeline.set_step(int(phase["index"]), state_key)

        if stopping:
            action_text = "Disconnecting…"
        elif running:
            action_text = "Disconnect"
        elif connect_busy:
            action_text = "Preparing…"
        else:
            action_text = "Connect"
        set_localized_text(self.action_button, action_text)
        allowed = (
            not stopping
            and not bool(getattr(self.proxy_widget, "_system_tunnel_busy", False))
            and (
                running
                or (
                    bool(getattr(self.proxy_widget, "_connect_prerequisites_ready", False))
                    and not connect_busy
                )
            )
        )
        self.action_button.setEnabled(allowed)

        bootstrap_values = [
            max(0, min(100, int(item.get("bootstrap_progress", 0) or 0)))
            for item in instances
        ]
        bootstrap = max(bootstrap_values, default=0)
        self.overall_progress.setRange(0, 100)
        if state_key in {"applying_proxy", "proxy_pending"}:
            self.overall_progress.setRange(0, 0)
            self.progress_caption.setText("SET PROXY")
            self.progress_value.setText("…")
        elif state_key == "proxy_failed":
            bootstrap = 100
            self.progress_caption.setText("SYSTEM PROXY")
            self.progress_value.setText("FAILED")
        elif state_key in {"connected", "connected_proxy"}:
            bootstrap = 100
            self.progress_caption.setText(
                "SYSTEM PROXY ACTIVE" if state_key == "connected_proxy" else "VERIFIED TOR ROUTE"
            )
            self.progress_value.setText("100%")
        elif state_key in {"partial", "partial_proxy"}:
            bootstrap = round(100 * ready / max(1, total_live))
            self.progress_caption.setText(
                "HEALTHY INSTANCES" if state_key == "partial" else "HEALTHY INSTANCES · PROXY ACTIVE"
            )
            self.progress_value.setText(f"{bootstrap}%")
        elif state_key == "verifying":
            bootstrap = 100
            self.progress_caption.setText("BOOTSTRAP COMPLETE")
            self.progress_value.setText("VERIFYING")
        elif state_key in {"starting", "bootstrapping", "preflight"}:
            self.progress_caption.setText("TOR BOOTSTRAP")
            self.progress_value.setText(f"{bootstrap}%")
        elif state_key == "stopping":
            self.progress_caption.setText("SHUTTING DOWN")
            self.progress_value.setText("…")
        else:
            bootstrap = 0
            self.progress_caption.setText("TOR BOOTSTRAP")
            self.progress_value.setText("—")
        if state_key not in {"applying_proxy", "proxy_pending"}:
            self.overall_progress.setValue(bootstrap)

        bridge_count = sum(max(0, int(item.get("bridge_count", 0) or 0)) for item in instances)
        bridges = [
            bridge
            for item in instances
            for bridge in (item.get("bridges", []) or [])
        ]
        active_bridges = sum(1 for bridge in bridges if bridge.get("active"))
        latencies = [
            float(item["latency_ms"])
            for item in instances
            if item.get("healthy") and item.get("latency_ms") is not None
        ]
        median_latency = statistics.median(latencies) if latencies else None
        active_streams = sum(max(0, int(item.get("active_connections", 0) or 0)) for item in instances)
        unhealthy = sum(
            1 for item in instances
            if str(item.get("state", "")).lower()
            in {"failed", "unhealthy", "process-identity-unverified"}
        )
        configured = max(1, min(4, int(CONFIG.get("primary_tor_instances", 1) or 1)))
        self._metric_values["instances"].setText(
            f"{ready} / {total_live}" if total_live else f"0 / {configured}"
        )
        self._metric_values["instances"].setToolTip(
            f"{configured} primary Tor worker(s) configured in Settings."
        )
        self._metric_values["bridges"].setText(str(bridge_count) if total_live else "—")
        self._metric_values["active_bridges"].setText(
            f"{active_bridges} / {bridge_count}" if bridge_count else "—"
        )
        self._metric_values["latency"].setText(
            f"{median_latency:.0f} ms" if median_latency is not None else "—"
        )
        self._metric_values["streams"].setText(str(active_streams) if total_live else "—")
        self._metric_values["failures"].setText(str(unhealthy) if total_live else "—")
        self.latency_value.setText(
            f"{median_latency:.0f} ms" if median_latency is not None else "—"
        )
        self.latency_hint.setText(
            f"Median across {len(latencies)} verified instance(s)"
            if latencies else "Waiting for a verified route"
        )
        self.latency_chart.add_sample(median_latency)

        self.topology.set_snapshot(running=running, ready=ready, total=total_live)
        self._sync_instance_cards(
            instances,
            bridge_mode=str(snapshot.get("bridge_mode", getattr(tor, "bridge_mode", "direct")) or "direct"),
            builtin_bridge=str(getattr(tor, "builtin_bridge", "") or ""),
        )
        self.updated_at.setText(f"LIVE  ·  {time.strftime('%H:%M:%S')}")
        self._reflow_layouts()

    def _sync_instance_cards(
        self,
        instances: list[dict],
        *,
        bridge_mode: str,
        builtin_bridge: str,
    ) -> None:
        live_indices = {
            max(1, int(item.get("index", index + 1) or index + 1))
            for index, item in enumerate(instances)
        }
        for index in tuple(self._instance_cards):
            if index not in live_indices:
                card = self._instance_cards.pop(index)
                self.instances_grid.removeWidget(card)
                card.deleteLater()
                self._instance_grid_mode = None

        if not live_indices:
            for card in self._instance_cards.values():
                self.instances_grid.removeWidget(card)
                card.hide()
                card.deleteLater()
            self._instance_cards.clear()
            self._instance_grid_mode = None
            self.instances_empty.show()
            if self.instances_grid.indexOf(self.instances_empty) < 0:
                self.instances_grid.addWidget(self.instances_empty, 0, 0)
            return

        self.instances_empty.hide()
        for offset, item in enumerate(instances):
            index = max(1, int(item.get("index", offset + 1) or offset + 1))
            card = self._instance_cards.get(index)
            if card is None:
                card = StatusInstanceCard(self.instances_host)
                self._instance_cards[index] = card
                self._instance_grid_mode = None
            card.set_snapshot(
                item,
                bridge_mode=bridge_mode,
                builtin_bridge=builtin_bridge,
            )

    def _reflow_layouts(self) -> None:
        if not hasattr(self, "metric_grid") or not hasattr(self, "instances_grid"):
            return
        width = max(1, self.scroll_area.viewport().width())
        metric_columns = 3 if width >= 920 else 2 if width >= 570 else 1
        instance_columns = 2 if width >= 760 else 1
        metric_mode = metric_columns
        if metric_mode != self._metric_grid_mode:
            self._metric_grid_mode = metric_mode
            while self.metric_grid.count():
                self.metric_grid.takeAt(0)
            for index, card in enumerate(self._metric_cards):
                self.metric_grid.addWidget(card, index // metric_columns, index % metric_columns)
        if instance_columns != self._instance_grid_mode:
            self._instance_grid_mode = instance_columns
            while self.instances_grid.count():
                item = self.instances_grid.takeAt(0)
                widget = item.widget()
                if widget is not None and widget is not self.instances_empty:
                    widget.hide()
            if not self._instance_cards:
                self.instances_empty.show()
                self.instances_grid.addWidget(self.instances_empty, 0, 0)
            else:
                self.instances_empty.hide()
            for index, card in enumerate(self._instance_cards.values()):
                self.instances_grid.addWidget(card, index // instance_columns, index % instance_columns)
                card.show()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_reflow_timer"):
            self._reflow_timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._reflow_layouts()
        self.refresh_status()
        self._refresh_timer.start()

    def hideEvent(self, event) -> None:
        self._refresh_timer.stop()
        super().hideEvent(event)

    def _back_home(self) -> None:
        show_home = getattr(self._owner, "_show_home", None)
        if callable(show_home):
            show_home()

    def apply_theme(self, mode: str) -> None:
        self._dark = str(mode).lower() == "dark"
        self._apply_theme_styles()
        self.latency_chart.apply_theme(mode)

    def _apply_theme_styles(self) -> None:
        p = desktop_palette("dark" if self._dark else "light")
        self.setStyleSheet(f"""
            QWidget#statusPage {{ background: transparent; }}
            QScrollArea#statusScrollArea {{ background: transparent; border: none; }}
            QWidget#statusContent {{ background: transparent; }}
            QWidget#statusPage QLabel {{ color: {p.text}; background: transparent; border: none; }}
            QLabel#statusTitle {{ font-size: 14pt; font-weight: 750; }}
            QLabel#statusSubtitle, QLabel#statusPanelDescription, QLabel#statusMetricHint,
            QLabel#statusPathDetail, QLabel#statusStepDetail, QLabel#statusBridgeEmpty {{
                color: {p.muted}; font-size: 9pt;
            }}
            QLabel#statusUpdatedAt {{ color: {p.success}; font-size: 9px; font-weight: 800; }}
            QPushButton#statusBackButton {{
                color: {p.text}; background: transparent; border: 1px solid {p.border};
                border-radius: 8px; padding: 8px 11px; font-weight: 650;
            }}
            QPushButton#statusBackButton:hover {{ border-color: {p.accent}; background: {p.hover}; }}
            QFrame#statusHero, QFrame#statusPanel {{
                background: {p.surface}; border: 1px solid {p.border}; border-radius: 13px;
            }}
            QLabel#statusStatePill {{
                color: {p.muted}; font-size: 10px; font-weight: 850; letter-spacing: 0.8px;
                padding: 2px 0;
            }}
            QLabel#statusStatePill[connectionState="connected"],
            QLabel#statusStatePill[connectionState="connected_proxy"] {{ color: {p.success}; }}
            QLabel#statusStatePill[connectionState="partial"],
            QLabel#statusStatePill[connectionState="partial_proxy"] {{ color: {p.warning}; }}
            QLabel#statusStatePill[connectionState="proxy_failed"] {{ color: {p.danger}; }}
            QLabel#statusStatePill[connectionState="applying_proxy"],
            QLabel#statusStatePill[connectionState="proxy_pending"] {{ color: {p.accent}; }}
            QLabel#statusStatePill[connectionState="starting"],
            QLabel#statusStatePill[connectionState="bootstrapping"],
            QLabel#statusStatePill[connectionState="verifying"],
            QLabel#statusStatePill[connectionState="preflight"] {{ color: {p.accent}; }}
            QLabel#statusStatePill[connectionState="failed"] {{ color: {p.danger}; }}
            QLabel#statusStageDetail {{ color: {p.text}; font-size: 10px; }}
            QPushButton#statusActionButton {{
                color: #ffffff; background: {p.primary}; border: 1px solid {p.primary};
                border-radius: 9px; padding: 8px 16px; font-weight: 750;
            }}
            QPushButton#statusActionButton:hover {{ background: {p.primary_hover}; border-color: {p.primary_hover}; }}
            QPushButton#statusActionButton:disabled {{ color: {p.disabled}; background: {p.field}; border-color: {p.border}; }}
            QLabel#statusSmallCaption, QLabel#statusNextCaption {{
                color: {p.muted}; font-size: 8px; font-weight: 850; letter-spacing: 0.8px;
            }}
            QLabel#statusProgressValue {{ color: {p.accent}; font-size: 9px; font-weight: 750; }}
            QLabel#statusNextStep {{ color: {p.text}; font-size: 9px; }}
            QProgressBar#statusOverallProgress, QProgressBar#statusInstanceProgress {{
                background: {p.field}; border: none; border-radius: 4px; text-align: center;
            }}
            QProgressBar#statusOverallProgress::chunk, QProgressBar#statusInstanceProgress::chunk {{
                background: {p.accent}; border-radius: 4px;
            }}
            QLabel#statusPanelTitle {{ color: {p.text}; font-size: 9px; font-weight: 850; letter-spacing: 0.8px; }}
            QFrame#statusPipelineStep, QFrame#statusPathNode {{
                background: {p.field}; border: 1px solid {p.border}; border-radius: 9px;
            }}
            QFrame#statusPipelineStep[stepState="complete"] {{ border-color: {p.success}; }}
            QFrame#statusPipelineStep[stepState="active"] {{ border-color: {p.accent}; background: {p.selected}; }}
            QFrame#statusPipelineStep[stepState="failed"] {{ border-color: {p.danger}; background: {p.field}; }}
            QLabel#statusStepNumber {{ color: {p.muted}; font-size: 8px; font-weight: 850; }}
            QFrame#statusPipelineStep[stepState="active"] QLabel#statusStepNumber,
            QFrame#statusPipelineStep[stepState="complete"] QLabel#statusStepNumber {{ color: {p.accent}; }}
            QLabel#statusStepTitle {{ color: {p.text}; font-size: 9px; font-weight: 800; }}
            QLabel#statusPipelineArrow, QLabel#statusPathArrow {{ color: {p.muted}; font-size: 17px; font-weight: 700; }}
            QFrame#statusPathNode[nodeState="active"] {{ border-color: {p.success}; }}
            QFrame#statusPathNode[nodeState="available"] {{ border-color: {p.accent}; }}
            QLabel#statusPathTitle {{ color: {p.text}; font-size: 8px; font-weight: 850; letter-spacing: 0.4px; }}
            QFrame#statusMetricCard, QFrame#statusInstanceCard {{
                background: {p.surface}; border: 1px solid {p.border}; border-radius: 10px;
            }}
            QLabel#statusMetricCaption {{ color: {p.muted}; font-size: 8px; font-weight: 850; letter-spacing: 0.6px; }}
            QLabel#statusMetricValue, QLabel#statusLatencyValue {{ color: {p.accent}; font-size: 17px; font-weight: 800; }}
            QLabel#statusInstanceTitle {{ color: {p.text}; font-size: 10px; font-weight: 850; }}
            QLabel#statusInstanceSummary {{ color: {p.muted}; font-size: 9px; }}
            QLabel#statusInstanceDetail {{ color: {p.warning}; font-size: 8px; }}
            QLabel#statusInstanceState[instanceState="failed"] {{ color: {p.danger}; }}
            QLabel#statusInstanceState {{
                color: {p.muted}; background: {p.field}; border: 1px solid {p.border};
                border-radius: 10px; padding: 3px 8px; font-size: 8px; font-weight: 850;
            }}
            QLabel#statusInstanceState[instanceState="healthy"] {{ color: {p.success}; border-color: {p.success}; }}
            QLabel#statusInstanceState[instanceState="connecting"] {{ color: {p.accent}; border-color: {p.accent}; }}
            QLabel#statusInstanceState[instanceState="failed"] {{ color: {p.danger}; border-color: {p.danger}; }}
            QLabel#statusBridgeEmpty {{ font-size: 8px; }}
            QFrame#statusBridgeChip {{
                background: {p.field}; border: 1px solid {p.border}; border-radius: 7px;
            }}
            QFrame#statusBridgeChip[bridgeActive="true"] {{ border-color: {p.success}; }}
            QLabel#statusBridgeTransport {{ color: {p.text}; font-size: 8px; font-weight: 850; }}
            QLabel#statusBridgeEndpoint {{ color: {p.muted}; font-size: 8px; }}
            QLabel#statusBridgeActivity {{ color: {p.muted}; font-size: 7px; font-weight: 850; }}
            QLabel#statusBridgeActivity[bridgeActive="true"] {{ color: {p.success}; }}
            QPushButton#statusBridgeMore {{
                color: {p.accent}; background: transparent; border: 1px solid {p.border};
                border-radius: 7px; padding: 5px 9px; font-size: 8px; font-weight: 750;
                text-align: left;
            }}
            QPushButton#statusBridgeMore:hover {{ background: {p.hover}; border-color: {p.accent}; }}
            QLabel#statusEmpty {{ color: {p.muted}; padding: 12px; font-size: 9px; }}
            QToolTip {{ color: {p.text}; background: {p.surface}; border: 1px solid {p.border}; border-radius: 7px; padding: 7px 9px; }}
        """)
        self.back_button.setIcon(qta.icon("fa6s.arrow-left", color=p.text))


__all__ = (
    "StatusWindow",
    "StatusLatencyChart",
    "StatusPipeline",
    "derive_connection_phase",
)
