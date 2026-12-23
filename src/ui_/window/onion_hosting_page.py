"""Home dashboard for the independent Developer Tor Onion Hosting runtime."""
from __future__ import annotations

import json
import logging

import qtawesome as qta
from PySide6.QtCore import QEvent, QRect, QSize, Qt, QThreadPool, QTimer, Signal, QUrl, QObject, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui_.window.design import desktop_palette
from config import CONFIG
from torproxy.bridges import normalize_sni_hostname, parse_bridge_text
from torproxy.onion_hosting import OnionHostingError, validate_loopback_target
from torproxy.paths import user_directories
from ui_.worker.worker import Worker
from ui_.window.dialogs import QMessageBox, StandardButton, _FramelessDialog
from ui_.window.numeric_controls import NoWheelSpinBox
from ui_.window.qr_display import QrCodeButton
from ui_.window.tor_log_dialog import TorLogDialog
from ui_.window.i18n import set_localized_text

logger = logging.getLogger(__name__)

_DEFAULT_RUNTIME_NETWORK_MESSAGE = (
    "Saved connection settings will apply when Developer Tor starts."
)


class _FlowLayout(QLayout):
    """Compact flow layout that wraps preferred-size controls into new rows."""

    def __init__(
        self,
        parent=None,
        *,
        spacing: int = 6,
        centered: bool = False,
        alignment: str | None = None,
    ):
        super().__init__(parent)
        self._items = []
        self._alignment = str(
            alignment if alignment is not None else ("center" if centered else "left")
        ).strip().lower()
        if self._alignment not in {"left", "center", "right"}:
            raise ValueError("Flow layout alignment must be left, center, or right.")
        self._centered = self._alignment == "center"
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

    def set_item_alignment(self, alignment: str) -> None:
        """Set how each wrapped row is anchored inside the available width."""
        value = str(alignment).strip().lower()
        if value not in {"left", "center", "right"}:
            raise ValueError("Flow layout alignment must be left, center, or right.")
        if value == self._alignment:
            return
        self._alignment = value
        self._centered = value == "center"
        self.invalidate()

    def addItem(self, item):
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, max(0, width), 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize(0, 0)
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )
        return size

    def _do_layout(self, rect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(),
            margins.top(),
            -margins.right(),
            -margins.bottom(),
        )
        available_width = max(0, effective.width())
        horizontal_spacing = max(0, self.spacing())
        rows = []
        current_row = []
        row_width = 0
        row_height = 0

        for item in self._items:
            hint = item.sizeHint()
            item_width = max(hint.width(), item.minimumSize().width())
            item_height = max(hint.height(), item.minimumSize().height())
            required_width = item_width + (horizontal_spacing if current_row else 0)

            if current_row and row_width + required_width > available_width:
                rows.append((current_row, row_width, row_height))
                current_row = []
                row_width = 0
                row_height = 0
                required_width = item_width

            current_row.append((item, item_width, item_height))
            row_width += required_width
            row_height = max(row_height, item_height)

        if current_row:
            rows.append((current_row, row_width, row_height))

        y = effective.y()
        for row_items, row_width, row_height in rows:
            x = effective.x()
            if self._alignment == "center":
                x += max(0, (available_width - row_width) // 2)
            elif self._alignment == "right":
                x += max(0, available_width - row_width)

            for item, item_width, item_height in row_items:
                if not test_only:
                    item.setGeometry(QRect(x, y, item_width, item_height))
                x += item_width + horizontal_spacing

            y += row_height + self.spacing()

        if rows:
            y -= self.spacing()
        return y - rect.y() + margins.bottom()


_COPY_FEEDBACK_DURATION_MS = 1500


def _format_bytes(value: int | float) -> str:
    amount = max(0.0, float(value or 0))
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TiB"


class OnionServiceActivityDialog(_FramelessDialog):
    """Live, service-scoped access and connection history (never the Tor runtime log)."""

    def __init__(self, parent, manager, service: dict):
        super().__init__(
            parent,
            f"Request logs · {service.get('display_name', 'Onion Service')}",
            "fa6s.list-ul",
            desktop_palette(CONFIG.get("mode", "dark")).accent,
            width=940,
        )
        self._manager = manager
        self._service_id = str(service["id"])
        self._last_events = None

        intro = QLabel(
            "Requests and connection activity for this Onion Service only. "
            "The Tor runtime log is available once in the Developer Tor runtime panel.",
            self.body_host,
        )
        intro.setObjectName("dialogMessage")
        intro.setWordWrap(True)
        self.body_layout.addWidget(intro)

        self.summary = QLabel("", self.body_host)
        self.summary.setObjectName("onionActivitySummary")
        self.body_layout.addWidget(self.summary)

        privacy = QLabel(
            "Privacy: visitor IPs, headers, request bodies and query strings are not stored. "
            "HTTPS paths stay encrypted; HTTPS entries show connection and traffic details only. "
            "For plaintext HTTP, only the first HTTP request line on each TCP connection is detected; "
            "later keep-alive requests are not counted individually.",
            self.body_host,
        )
        privacy.setObjectName("dialogHint")
        privacy.setWordWrap(True)
        self.body_layout.addWidget(privacy)

        self.table = QTableWidget(0, 8, self.body_host)
        self.table.setObjectName("onionActivityTable")
        self.table.setHorizontalHeaderLabels(
            ["Time (UTC)", "Onion port", "Protocol", "First request line / connection", "Status", "In", "Out", "Duration"]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        for column in (5, 6, 7):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.body_layout.addWidget(self.table, 1)

        self.add_footer_spacer()
        self.add_button("Refresh", primary=False, callback=self.refresh)
        self.add_button("Close", primary=True, callback=self.accept)
        self.resize(960, 650)
        self._remember_preferred_size()

        self._timer = QTimer(self)
        self._timer.setInterval(1500)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        self.refresh()

    def refresh(self):
        try:
            stats = self._manager.traffic_snapshot(self._service_id)
            events = self._manager.traffic_events(self._service_id, limit=250)
        except Exception as exc:
            set_localized_text(self.summary, f"Could not load service activity: {exc}")
            return

        set_localized_text(self.summary, 
            f"IN  {_format_bytes(stats['incoming_bytes'])}     "
            f"OUT  {_format_bytes(stats['outgoing_bytes'])}     "
            f"HTTP sessions  {stats['http_requests']:,}     "
            f"Connections  {stats['connections']:,}     "
            f"Errors  {stats['errors']:,}     "
            f"Active  {stats['active_connections']:,}"
        )
        if events == self._last_events:
            return
        self._last_events = events
        self.table.setRowCount(len(events))
        for row, event in enumerate(events):
            method = str(event.get("method") or "")
            path = str(event.get("path") or "")
            request = f"{method} {path}".strip() if method else f"{event.get('protocol', 'TCP')} connection"
            if event.get("error"):
                request = f"{request}  ·  {event['error']}"
            values = (
                str(event.get("occurred_at", "")).replace("T", " ").replace("+00:00", ""),
                str(event.get("onion_port") or "—"),
                str(event.get("protocol") or "TCP"),
                request,
                str(event.get("status_code") or "—"),
                _format_bytes(event.get("incoming_bytes", 0)),
                _format_bytes(event.get("outgoing_bytes", 0)),
                f"{int(event.get('duration_ms') or 0):,} ms",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in {1, 4, 5, 6, 7}:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if column == 4:
                    code = event.get("status_code")
                    if code is not None and int(code) >= 400:
                        item.setForeground(QColor(Qt.GlobalColor.red))
                self.table.setItem(row, column, item)
        self.table.scrollToTop()


class _WorkerResultRelay(QObject):
    """Marshal QRunnable results onto the GUI thread with a real QObject receiver."""

    finished = Signal(str, str, object)
    error = Signal(str, str)
    cancelled = Signal(str, str)

    def __init__(self, parent, operation: str, completion_callback=None):
        super().__init__(parent)
        self._operation = operation
        self._completion_callback = completion_callback
        self.finished.connect(parent._on_worker_finished)
        self.error.connect(parent._on_worker_error)
        self.cancelled.connect(parent._on_worker_cancelled)

    @Slot(str)
    def on_finished(self, result: str):
        self.finished.emit(self._operation, result, self._completion_callback)

    @Slot(str)
    def on_error(self, error: str):
        self.error.emit(self._operation, error)

    @Slot(str)
    def on_cancelled(self, detail: str):
        self.cancelled.emit(self._operation, detail)


class OnionServiceDialog(_FramelessDialog):
    """Themed create/edit dialog for one v3 Onion Service."""

    def __init__(self, parent, service: dict | None = None):
        editing = service is not None
        super().__init__(
            parent,
            "Edit Onion Service" if editing else "Create Onion Service",
            "fa6s.network-wired",
            desktop_palette(CONFIG.get("mode", "dark")).accent,
            width=540,
        )
        self.service = dict(service or {})
        intro = QLabel(
            "Publish a local development service through its own v3 Onion address. "
            "Only loopback targets are accepted; start your web server before enabling the service.",
            self.body_host,
        )
        intro.setObjectName("dialogMessage")
        intro.setWordWrap(True)
        self.body_layout.addWidget(intro)

        self.name_input = QLineEdit(self.body_host)
        self.name_input.setPlaceholderText("My local website")
        self.name_input.setText(str(self.service.get("display_name", "")))

        self.host_input = QLineEdit(self.body_host)
        self.host_input.setText(str(self.service.get("local_host", "127.0.0.1")))
        self.host_input.setPlaceholderText("127.0.0.1")

        self.local_port_input = NoWheelSpinBox(self.body_host)
        self.local_port_input.setRange(1, 65535)
        self.local_port_input.setValue(int(self.service.get("local_port", 8000)))

        self.onion_port_input = NoWheelSpinBox(self.body_host)
        self.onion_port_input.setRange(1, 65535)
        self.onion_port_input.setValue(int(self.service.get("onion_port", 80)))

        # Older profiles contain only local_host/local_port/onion_port. Newer
        # profiles may add mappings; show only the extra rows in this editor.
        primary_mapping = (
            str(self.service.get("local_host", "127.0.0.1")),
            int(self.service.get("local_port", 8000)),
            int(self.service.get("onion_port", 80)),
        )
        additional_lines = []
        for mapping in self.service.get("port_mappings", []) or []:
            try:
                mapped_host = str(mapping.get("local_host", primary_mapping[0]))
                mapped_port = int(mapping["local_port"])
                mapped_onion = int(mapping["onion_port"])
                if (mapped_host, mapped_port, mapped_onion) == primary_mapping:
                    continue
                endpoint = (
                    f"[{mapped_host}]:{mapped_port}"
                    if ":" in mapped_host
                    else f"{mapped_host}:{mapped_port}"
                )
                if mapped_host == primary_mapping[0]:
                    endpoint = str(mapped_port)
                additional_lines.append(f"{mapped_onion}={endpoint}")
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
        self.additional_ports_input = QTextEdit(self.body_host)
        self.additional_ports_input.setAcceptRichText(False)
        self.additional_ports_input.setFixedHeight(76)
        self.additional_ports_input.setPlaceholderText(
            "Optional additional mappings, one per line:\n"
            "443=8443  (same loopback host, local port 8443)\n"
            "8443=127.0.0.1:9443  or  [::1]:9443"
        )
        self.additional_ports_input.setPlainText("\n".join(additional_lines))

        self.persistence_input = QComboBox(self.body_host)
        self.persistence_input.addItem("Persistent · keep the same Onion address", True)
        self.persistence_input.addItem("Temporary · remove when TorProxy exits", False)
        self.persistence_input.setCurrentIndex(0 if self.service.get("persistent", True) else 1)

        self.access_input = QComboBox(self.body_host)
        self.access_input.addItem("Public · anyone with the address", "public")
        self.access_input.addItem("Private · requires a client authorization key", "private")
        index = self.access_input.findData(self.service.get("access_mode", "public"))
        self.access_input.setCurrentIndex(max(0, index))

        self.auto_start_input = QCheckBox("Start this service automatically when Developer Tor starts", self.body_host)
        self.auto_start_input.setChecked(bool(self.service.get("auto_start", True)))

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        form.addRow("Service name", self.name_input)
        form.addRow("Local IP address", self.host_input)
        form.addRow("Local port", self.local_port_input)
        form.addRow("Onion port", self.onion_port_input)
        form.addRow("Lifetime", self.persistence_input)
        form.addRow("Access", self.access_input)
        self.body_layout.addLayout(form)
        mapping_hint = QLabel(
            "One Onion address can expose several TCP ports, each forwarded to a local loopback service. "
            "The additional rows are validated before Tor is asked to publish anything.",
            self.body_host,
        )
        mapping_hint.setObjectName("dialogHint")
        mapping_hint.setWordWrap(True)
        self.body_layout.addWidget(mapping_hint)
        self.body_layout.addWidget(self.additional_ports_input)
        self.body_layout.addWidget(self.auto_start_input)

        warning = QLabel(
            "Privacy note: Onion routing hides the host IP from visitors, but the website itself can still "
            "reveal identifying information through pages, files, analytics, or server behavior. "
            "TorProxy does not sandbox your web application.",
            self.body_host,
        )
        warning.setObjectName("dialogHint")
        warning.setWordWrap(True)
        self.body_layout.addWidget(warning)

        self._values = None
        self.add_footer_spacer()
        self.add_button("Cancel", primary=False, callback=self.reject)
        self.save_button = self.add_button(
            "Save changes" if editing else "Create service",
            primary=True,
            callback=self._accept_form,
        )
        self.setStyleSheet(self.styleSheet() + """
            QCheckBox { spacing: 8px; }
        """)
        self.apply_input_theme()
        self.resize(560, 545)
        self._remember_preferred_size()

    def _accept_form(self):
        name = self.name_input.text().strip()
        host = self.host_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Service name required", "Enter a name for this Onion Service.")
            self.name_input.setFocus()
            return
        if not host:
            QMessageBox.warning(self, "Local address required", "Enter 127.0.0.1 or ::1 as the local target.")
            self.host_input.setFocus()
            return
        local_port = int(self.local_port_input.value())
        onion_port = int(self.onion_port_input.value())
        try:
            normalized_host, _ = validate_loopback_target(host, local_port)
            mappings = []
            seen_onion = {onion_port}
            seen_targets = {(normalized_host, local_port)}
            raw_mappings = self.additional_ports_input.toPlainText()
            for line_number, line in enumerate(raw_mappings.splitlines(), start=1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    raise ValueError(f"Additional mapping line {line_number} must use onion_port=local_port.")
                left, right = (part.strip() for part in line.split("=", 1))
                try:
                    mapped_onion = int(left)
                except ValueError as exc:
                    raise ValueError(f"Additional mapping line {line_number} has an invalid Onion port.") from exc
                if not 1 <= mapped_onion <= 65535 or mapped_onion in seen_onion:
                    raise ValueError(f"Additional mapping line {line_number} must use a unique port from 1 to 65535.")
                mapped_host = normalized_host
                if right.isdecimal():
                    mapped_port = int(right)
                elif right.startswith("["):
                    closing = right.find("]")
                    if closing < 0 or right[closing + 1:closing + 2] != ":":
                        raise ValueError(f"Additional mapping line {line_number} has an invalid IPv6 target.")
                    mapped_host = right[1:closing]
                    try:
                        mapped_port = int(right[closing + 2:])
                    except ValueError as exc:
                        raise ValueError(f"Additional mapping line {line_number} has an invalid local port.") from exc
                else:
                    mapped_host, separator, raw_port = right.rpartition(":")
                    if not separator:
                        raise ValueError(f"Additional mapping line {line_number} must include a local port.")
                    try:
                        mapped_port = int(raw_port)
                    except ValueError as exc:
                        raise ValueError(f"Additional mapping line {line_number} has an invalid local port.") from exc
                mapped_host, mapped_port = validate_loopback_target(mapped_host, mapped_port)
                target = (mapped_host, mapped_port)
                if target in seen_targets:
                    raise ValueError(f"Additional mapping line {line_number} duplicates a local target.")
                seen_onion.add(mapped_onion)
                seen_targets.add(target)
                mappings.append({
                    "onion_port": mapped_onion,
                    "local_host": mapped_host,
                    "local_port": mapped_port,
                })
            if len(mappings) > 15:
                raise ValueError("A single Onion Service can publish at most 16 port mappings.")
        except (TypeError, ValueError, OnionHostingError) as exc:
            QMessageBox.warning(self, "Invalid port mappings", str(exc))
            self.additional_ports_input.setFocus()
            return
        self._values = {
            "display_name": name,
            "local_host": normalized_host,
            "local_port": local_port,
            "onion_port": onion_port,
            "port_mappings": mappings,
            "persistent": bool(self.persistence_input.currentData()),
            "access_mode": str(self.access_input.currentData()),
            "auto_start": bool(self.auto_start_input.isChecked()),
        }
        self.accept()

    def values(self) -> dict:
        return dict(self._values or {})


class DeveloperTorSettingsDialog(_FramelessDialog):
    """Network and transport settings for the independent Developer Tor runtime."""

    def __init__(self, parent, settings: dict):
        super().__init__(parent, "Developer Tor Settings", "fa6s.sliders", desktop_palette(CONFIG.get("mode", "dark")).accent, width=640)
        values = dict(settings or {})
        scroll = QScrollArea(self.body_host)
        scroll.setObjectName("dialogScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget(scroll)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(3, 3, 8, 8)
        content_layout.setSpacing(10)

        intro = QLabel(
            "Configure the network used by the dedicated Developer Tor process. "
            "These preferences do not modify Main Tor or Custom Tor settings.",
            content,
        )
        intro.setObjectName("dialogMessage")
        intro.setWordWrap(True)
        content_layout.addWidget(intro)

        bridge_title = QLabel("Connection and bridges", content)
        bridge_title.setObjectName("shortcutCategory")
        content_layout.addWidget(bridge_title)
        bridge_form = QFormLayout()
        bridge_form.setHorizontalSpacing(14)
        bridge_form.setVerticalSpacing(8)
        self.bridge_mode = QComboBox(content)
        self.bridge_mode.addItem("Direct connection", "direct")
        self.bridge_mode.addItem("Use custom Developer Tor bridges", "custom")
        self.bridge_mode.addItem("Reuse the saved Main Tor bridge list", "main")
        selected_mode = self.bridge_mode.findData(values.get("bridge_mode", "direct"))
        self.bridge_mode.setCurrentIndex(max(0, selected_mode))
        bridge_form.addRow("Connection mode", self.bridge_mode)
        content_layout.addLayout(bridge_form)

        self.bridge_editor = QTextEdit(content)
        self.bridge_editor.setObjectName("developerBridgeEditor")
        self.bridge_editor.setAcceptRichText(False)
        self.bridge_editor.setPlaceholderText(
            "Paste complete Bridge records, one per line…\n"
            "Example: obfs4 192.0.2.10:443 0123456789ABCDEF0123456789ABCDEF01234567 cert=… iat-mode=0"
        )
        self.bridge_editor.setPlainText(str(values.get("bridges", "")))
        self.bridge_editor.setMinimumHeight(105)
        content_layout.addWidget(self.bridge_editor)
        self.bridge_hint = QLabel("", content)
        self.bridge_hint.setObjectName("dialogHint")
        self.bridge_hint.setWordWrap(True)
        content_layout.addWidget(self.bridge_hint)

        sni_form = QFormLayout()
        self.sni_input = QLineEdit(content)
        self.sni_input.setPlaceholderText("Use the hostname from each WebTunnel url= field")
        self.sni_input.setText(str(values.get("webtunnel_sni_imitation", "")))
        sni_form.addRow("WebTunnel SNI imitation", self.sni_input)
        content_layout.addLayout(sni_form)
        sni_note = QLabel(
            "Optional. This is applied only to WebTunnel Bridge records and takes effect after restarting Developer Tor.",
            content,
        )
        sni_note.setObjectName("dialogHint")
        sni_note.setWordWrap(True)
        content_layout.addWidget(sni_note)

        self.webtunnel_default_tls = QCheckBox(
            "Use Go's native TLS fingerprint (WebTunnel compatibility mode)", content
        )
        self.webtunnel_default_tls.setObjectName("developerWebtunnelDefaultTls")
        self.webtunnel_default_tls.setChecked(bool(values.get("webtunnel_use_default_tls", True)))
        self.webtunnel_default_tls.setToolTip(
            "Adds utls=none to WebTunnel Bridge records, replacing uTLS ClientHello impersonation "
            "with Go's native TLS fingerprint. Recommended for Lyrebird unsupported-curve errors."
        )
        content_layout.addWidget(self.webtunnel_default_tls)
        webtunnel_tls_note = QLabel(
            "Compatibility workaround for Lyrebird's unsupported TLS curve error. Only WebTunnel records "
            "are changed; obfs4, Snowflake and vanilla bridges are unaffected. SNI is retained. "
            "Applies after restarting Developer Tor.",
            content,
        )
        webtunnel_tls_note.setObjectName("dialogHint")
        webtunnel_tls_note.setWordWrap(True)
        content_layout.addWidget(webtunnel_tls_note)

        advanced_title = QLabel("Advanced network", content)
        advanced_title.setObjectName("shortcutCategory")
        content_layout.addWidget(advanced_title)
        advanced_form = QFormLayout()
        advanced_form.setHorizontalSpacing(14)
        advanced_form.setVerticalSpacing(8)
        self.max_dirtiness = NoWheelSpinBox(content)
        self.max_dirtiness.setRange(10, 86400)
        self.max_dirtiness.setValue(int(values.get("max_circuit_dirtiness_seconds", 600)))
        self.circuit_period = NoWheelSpinBox(content)
        self.circuit_period.setRange(10, 86400)
        self.circuit_period.setValue(int(values.get("new_circuit_period_seconds", 60)))
        self.startup_timeout = NoWheelSpinBox(content)
        self.startup_timeout.setRange(15, 900)
        self.startup_timeout.setValue(int(values.get("startup_timeout_seconds", 180)))
        self.shutdown_timeout = NoWheelSpinBox(content)
        self.shutdown_timeout.setRange(1, 60)
        self.shutdown_timeout.setValue(int(values.get("shutdown_timeout_seconds", 5)))
        advanced_form.addRow("Max circuit dirtiness (seconds)", self.max_dirtiness)
        advanced_form.addRow("New circuit period (seconds)", self.circuit_period)
        advanced_form.addRow("Startup timeout (seconds)", self.startup_timeout)
        advanced_form.addRow("Shutdown timeout (seconds)", self.shutdown_timeout)
        content_layout.addLayout(advanced_form)

        family_row = QHBoxLayout()
        self.ipv4_enabled = QCheckBox("Allow IPv4", content)
        self.ipv4_enabled.setChecked(bool(values.get("client_use_ipv4", True)))
        self.ipv6_enabled = QCheckBox("Allow IPv6", content)
        self.ipv6_enabled.setChecked(bool(values.get("client_use_ipv6", True)))
        family_row.addWidget(self.ipv4_enabled)
        family_row.addWidget(self.ipv6_enabled)
        family_row.addStretch(1)
        content_layout.addLayout(family_row)

        proxy_title = QLabel("Upstream proxy (optional)", content)
        proxy_title.setObjectName("shortcutCategory")
        content_layout.addWidget(proxy_title)
        proxy_form = QFormLayout()
        proxy_form.setHorizontalSpacing(14)
        proxy_form.setVerticalSpacing(8)
        self.proxy_type = QComboBox(content)
        self.proxy_type.addItem("No upstream proxy", "none")
        self.proxy_type.addItem("SOCKS5 proxy", "socks5")
        self.proxy_type.addItem("HTTP CONNECT proxy", "https")
        proxy_index = self.proxy_type.findData(values.get("upstream_proxy_type", "none"))
        self.proxy_type.setCurrentIndex(max(0, proxy_index))
        self.proxy_host = QLineEdit(content)
        self.proxy_host.setPlaceholderText("127.0.0.1 or proxy.example.net")
        self.proxy_host.setText(str(values.get("upstream_proxy_host", "")))
        self.proxy_port = NoWheelSpinBox(content)
        self.proxy_port.setRange(1, 65535)
        self.proxy_port.setValue(int(values.get("upstream_proxy_port", 1080)))
        self.proxy_username = QLineEdit(content)
        self.proxy_username.setText(str(values.get("upstream_proxy_username", "")))
        self.proxy_password = QLineEdit(content)
        self.proxy_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.proxy_password.setText(str(values.get("upstream_proxy_password", "")))
        self.proxy_password.setPlaceholderText("Stored separately from config.json")
        proxy_form.addRow("Proxy type", self.proxy_type)
        proxy_form.addRow("Proxy host", self.proxy_host)
        proxy_form.addRow("Proxy port", self.proxy_port)
        proxy_form.addRow("Username (optional)", self.proxy_username)
        proxy_form.addRow("Password (optional)", self.proxy_password)
        content_layout.addLayout(proxy_form)
        proxy_note = QLabel(
            "Tor connects to the network through this proxy. Credentials are stored in a separate per-user file "
            "with restrictive permissions and are written to the protected Developer Tor torrc only while starting. "
            "The proxy host itself is resolved by the local system.",
            content,
        )
        proxy_note.setObjectName("dialogHint")
        proxy_note.setWordWrap(True)
        content_layout.addWidget(proxy_note)

        scroll.setWidget(content)
        self.body_layout.addWidget(scroll, 1)
        self.bridge_mode.currentIndexChanged.connect(self._sync_bridge_mode)
        self.proxy_type.currentIndexChanged.connect(self._sync_proxy_fields)
        self._sync_bridge_mode()
        self._sync_proxy_fields()

        self._values = None
        self.add_footer_spacer()
        self.add_button("Cancel", primary=False, callback=self.reject)
        self.add_button("Save settings", primary=True, callback=self._accept_form)
        self.setStyleSheet(self.styleSheet() + f"""
            QLineEdit, QComboBox, QSpinBox, QTextEdit {{
                min-height: 31px; padding: 3px 8px;
                border: 1px solid {self._colors["border"]};
                border-radius: 7px; background: {self._colors["panel"]};
                color: {self._colors["text"]};
            }}
            QSpinBox::up-button {{
                subcontrol-origin: padding; subcontrol-position: top right;
                width: 17px; margin: 2px 2px 0 0;
                background: transparent; border: none;
                border-top-right-radius: 4px;
            }}
            QSpinBox::down-button {{
                subcontrol-origin: padding; subcontrol-position: bottom right;
                width: 17px; margin: 0 2px 2px 0;
                background: transparent; border: none;
                border-bottom-right-radius: 4px;
            }}
            QTextEdit {{ min-height: 100px; padding: 7px; }}
            QCheckBox {{ color: {self._colors["text"]}; spacing: 8px; }}
        """)
        self.apply_input_theme()
        self.resize(660, 690)
        self._remember_preferred_size()

    def _sync_bridge_mode(self, *_args):
        mode = self.bridge_mode.currentData()
        self.bridge_editor.setEnabled(mode == "custom")
        if mode == "main":
            set_localized_text(self.bridge_hint, 
                "The saved Main Tor bridge list is read when Developer Tor starts. "
                "Main Tor must have bridge mode enabled; Main Tor's process and DataDirectory are not reused."
            )
        elif mode == "custom":
            set_localized_text(self.bridge_hint, 
                "These records are stored separately and are used only by Developer Tor. "
                "Supported transports: obfs4, Snowflake, WebTunnel and meek_lite."
            )
        else:
            set_localized_text(self.bridge_hint, "Direct mode does not configure Bridge records.")

    def _sync_proxy_fields(self, *_args):
        enabled = self.proxy_type.currentData() != "none"
        for widget in (self.proxy_host, self.proxy_port, self.proxy_username, self.proxy_password):
            widget.setEnabled(enabled)

    def _accept_form(self):
        mode = str(self.bridge_mode.currentData())
        raw_bridges = self.bridge_editor.toPlainText()
        parsed = parse_bridge_text(raw_bridges) if mode == "custom" else None
        if parsed is not None and parsed.invalid_records:
            QMessageBox.warning(
                self,
                "Invalid Bridge records",
                "Correct the invalid records before saving: " + " ".join(parsed.errors[:3]),
            )
            self.bridge_editor.setFocus()
            return
        if mode == "custom" and not parsed.records:
            QMessageBox.warning(self, "Bridge list required", "Add at least one complete Bridge record or choose another connection mode.")
            self.bridge_editor.setFocus()
            return
        try:
            sni = normalize_sni_hostname(self.sni_input.text())
        except (TypeError, ValueError) as exc:
            QMessageBox.warning(self, "Invalid WebTunnel SNI", str(exc))
            self.sni_input.setFocus()
            return
        if not self.ipv4_enabled.isChecked() and not self.ipv6_enabled.isChecked():
            QMessageBox.warning(self, "Address family required", "Enable IPv4, IPv6, or both.")
            return
        proxy_type = str(self.proxy_type.currentData())
        proxy_host = self.proxy_host.text().strip()
        username = self.proxy_username.text()
        password = self.proxy_password.text()
        if proxy_type != "none" and not proxy_host:
            QMessageBox.warning(self, "Proxy host required", "Enter the upstream proxy host.")
            self.proxy_host.setFocus()
            return
        if proxy_type != "none" and bool(username) != bool(password):
            QMessageBox.warning(self, "Proxy authentication", "Enter both username and password, or leave both empty.")
            return
        if proxy_type == "https" and (":" in username or ":" in password):
            QMessageBox.warning(self, "Proxy authentication", "HTTP CONNECT proxy credentials cannot contain a colon.")
            return
        self._values = {
            "bridge_mode": mode,
            "bridges": "\n".join(parsed.records) if parsed and parsed.records else raw_bridges.strip(),
            "webtunnel_sni_imitation": sni,
            "webtunnel_use_default_tls": bool(self.webtunnel_default_tls.isChecked()),
            "max_circuit_dirtiness_seconds": int(self.max_dirtiness.value()),
            "new_circuit_period_seconds": int(self.circuit_period.value()),
            "startup_timeout_seconds": int(self.startup_timeout.value()),
            "shutdown_timeout_seconds": int(self.shutdown_timeout.value()),
            "client_use_ipv4": bool(self.ipv4_enabled.isChecked()),
            "client_use_ipv6": bool(self.ipv6_enabled.isChecked()),
            "upstream_proxy_type": proxy_type,
            "upstream_proxy_host": proxy_host,
            "upstream_proxy_port": int(self.proxy_port.value()),
            "upstream_proxy_username": username if proxy_type != "none" else "",
            "upstream_proxy_password": password if proxy_type != "none" else "",
        }
        self.accept()

    def values(self) -> dict:
        return dict(self._values or {})


class OnionHostingPage(QWidget):
    """Developer Tor dashboard. It never reuses the Main or Custom Tor pools."""

    runtime_progress = Signal(object)

    def __init__(self, proxy, app_window=None, parent=None):
        super().__init__(parent)
        self._proxy = proxy
        self._app_window = app_window
        self._workers: dict[str, Worker] = {}
        self._worker_relays: dict[str, _WorkerResultRelay] = {}
        self._service_card_widgets: list[QWidget] = []
        self._service_traffic_widgets: dict[str, dict[str, QLabel]] = {}
        self._responsive_card_layouts: list[QBoxLayout] = []
        self._responsive_update_pending = False
        self._last_snapshot = None
        self._last_services = None
        self._last_visible_service_ids: tuple[str, ...] = ()
        self._last_rendered_services: list[dict] | None = None
        self._last_traffic_snapshots: dict = {}
        self._dashboard_initialized = False
        self._dashboard_refresh_in_progress = False
        self._dashboard_refresh_pending = False
        self._dashboard_worker = None
        self._thread_pool = QThreadPool(self)
        # One slot each for Tor startup, dashboard refresh, and an immediate
        # Stop operation. Stop must never sit queued behind a bootstrap.
        self._thread_pool.setMaxThreadCount(3)
        self.runtime_progress.connect(self._on_runtime_progress)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 12, 20, 12)
        root.setSpacing(9)

        hero = QFrame(self)
        hero.setObjectName("onionPageHero")
        hero_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, hero)
        self.hero_layout = hero_layout
        hero_layout.setContentsMargins(13, 8, 13, 8)
        hero_layout.setSpacing(10)

        hero_icon = QLabel(hero)
        self.hero_icon = hero_icon
        hero_icon.setObjectName("onionHeroIcon")
        hero_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_icon.setFixedSize(34, 34)
        hero_icon.setPixmap(qta.icon("fa6s.code", color="#ffffff").pixmap(18, 18))
        hero_layout.addWidget(hero_icon)

        hero_copy = QVBoxLayout()
        hero_copy.setContentsMargins(0, 0, 0, 0)
        hero_copy.setSpacing(1)
        self.page_title = QLabel("Developer Tor", hero)
        self.page_title.setObjectName("onionPageTitle")
        self.page_title.installEventFilter(self)
        self.description = QLabel(
            "Publish local applications as v3 Onion Services · Separate from Main and Custom Tor.",
            hero,
        )
        self.description.setObjectName("onionHeroDescription")
        self.description.setWordWrap(True)
        hero_copy.addWidget(self.page_title)
        hero_copy.addWidget(self.description)
        hero_layout.addLayout(hero_copy, 1)

        hero_actions_host = QWidget(hero)
        hero_actions_host.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        hero_actions_layout = QHBoxLayout(hero_actions_host)
        self.hero_actions_layout = hero_actions_layout
        hero_actions_layout.setContentsMargins(0, 0, 0, 0)
        hero_actions_layout.setSpacing(7)
        hero_actions_layout.addStretch(1)

        self.header_create_service_button = QPushButton(
            "Create Onion Service",
            hero_actions_host,
        )
        self.header_create_service_button.setObjectName("onionActionPrimary")
        self.header_create_service_button.setToolTip("Create a new v3 Onion Service")
        self.header_create_service_button.setAccessibleName("Create Onion Service")
        self._set_theme_icon(
            self.header_create_service_button,
            "fa6s.plus",
            "primary",
        )
        self.header_create_service_button.setMinimumHeight(32)
        self.header_create_service_button.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        self.header_create_service_button.clicked.connect(self.create_service)
        hero_actions_layout.addWidget(self.header_create_service_button)

        self.settings_button = QPushButton("Settings", hero_actions_host)
        self.settings_button.setObjectName("onionActionButton")
        self._set_theme_icon(self.settings_button, "fa6s.sliders")
        self.settings_button.setMinimumHeight(32)
        self.settings_button.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        self.settings_button.clicked.connect(self.open_settings)
        hero_actions_layout.addWidget(self.settings_button)

        hero_layout.addWidget(
            hero_actions_host,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        root.addWidget(hero)

        # Keep the page hero fixed while the complete dashboard body scrolls.
        # The service list itself is no longer nested in a second scroll area.
        self.body_scroll = QScrollArea(self)
        self.body_scroll.setObjectName("onionDeveloperBodyScroll")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_host = QWidget(self.body_scroll)
        self.body_host.setObjectName("onionDeveloperBodyContent")
        self.body_host.setMinimumWidth(0)
        self.body_host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body_layout = QVBoxLayout(self.body_host)
        self.body_layout.setContentsMargins(0, 0, 5, 0)
        self.body_layout.setSpacing(9)
        self.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.body_scroll.setWidget(self.body_host)
        self.body_scroll.viewport().installEventFilter(self)
        root.addWidget(self.body_scroll, 1)

        runtime = QFrame(self.body_host)
        self.runtime_card = runtime
        runtime.setObjectName("onionRuntimeCard")
        runtime.setMinimumWidth(0)
        runtime.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        runtime_layout = QVBoxLayout(runtime)
        runtime_layout.setContentsMargins(14, 10, 14, 10)
        runtime_layout.setSpacing(8)

        runtime_header_host = QWidget(runtime)
        runtime_header = QBoxLayout(
            QBoxLayout.Direction.LeftToRight,
            runtime_header_host,
        )
        self.runtime_header_layout = runtime_header
        runtime_header.setContentsMargins(0, 0, 0, 0)
        runtime_header.setSpacing(14)

        runtime_heading_host = QWidget(runtime_header_host)
        runtime_heading_host.setObjectName("onionRuntimeHeading")
        runtime_heading_host.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        runtime_heading = QHBoxLayout(runtime_heading_host)
        runtime_heading.setContentsMargins(0, 0, 0, 0)
        runtime_heading.setSpacing(10)

        self.runtime_title = QLabel("DEVELOPER TOR RUNTIME", runtime_heading_host)
        runtime_title = self.runtime_title
        runtime_title.setObjectName("onionSectionTitle")
        runtime_title.setMinimumWidth(0)
        runtime_title.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        runtime_heading.addWidget(runtime_title)

        self.runtime_state = QLabel("STOPPED", runtime_heading_host)
        self.runtime_state.setObjectName("onionRuntimeState")
        self.runtime_state.setMinimumWidth(0)
        self.runtime_state.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        runtime_heading.addWidget(self.runtime_state)
        runtime_header.addWidget(
            runtime_heading_host,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )

        runtime_actions_host = QWidget(runtime_header_host)
        runtime_actions_host.setMinimumWidth(0)
        runtime_actions_host.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        runtime_actions = QHBoxLayout(runtime_actions_host)
        self.runtime_actions_layout = runtime_actions
        runtime_actions.setContentsMargins(0, 0, 0, 0)
        runtime_actions.setSpacing(5)
        runtime_actions.addStretch(1)

        self.start_runtime_button = QPushButton("Start", runtime_actions_host)
        self.start_runtime_button.setObjectName("onionActionPrimary")
        self._set_theme_icon(self.start_runtime_button, "fa6s.play", "primary")
        self.start_runtime_button.setToolTip("Start runtime")
        self.start_runtime_button.setAccessibleName("Start runtime")
        self.start_runtime_button.clicked.connect(self.start_runtime)
        runtime_actions.addWidget(self.start_runtime_button)

        self.stop_runtime_button = QPushButton("Stop", runtime_actions_host)
        self.stop_runtime_button.setObjectName("onionActionButton")
        self._set_theme_icon(self.stop_runtime_button, "fa6s.stop")
        self.stop_runtime_button.setToolTip("Stop runtime")
        self.stop_runtime_button.setAccessibleName("Stop runtime")
        self.stop_runtime_button.clicked.connect(self.stop_runtime)
        runtime_actions.addWidget(self.stop_runtime_button)

        self.restart_runtime_button = QPushButton("Restart", runtime_actions_host)
        self.restart_runtime_button.setObjectName("onionActionButton")
        self._set_theme_icon(self.restart_runtime_button, "fa6s.rotate")
        self.restart_runtime_button.setToolTip("Restart runtime")
        self.restart_runtime_button.setAccessibleName("Restart runtime")
        self.restart_runtime_button.clicked.connect(self.restart_runtime)
        runtime_actions.addWidget(self.restart_runtime_button)

        self.runtime_logs_button = QPushButton("Logs", runtime_actions_host)
        self.runtime_logs_button.setObjectName("onionActionButton")
        self._set_theme_icon(self.runtime_logs_button, "fa6s.file-lines", "accent")
        self.runtime_logs_button.setToolTip("Tor runtime logs")
        self.runtime_logs_button.setAccessibleName("Tor runtime logs")
        self.runtime_logs_button.clicked.connect(self.open_runtime_logs)
        runtime_actions.addWidget(self.runtime_logs_button)

        self.runtime_help_button = QPushButton("?", runtime_actions_host)
        self.runtime_help_button.setObjectName("onionHelpButton")
        self.runtime_help_button.setFixedSize(28, 28)
        self.runtime_help_button.setToolTip("Developer Tor help")
        self.runtime_help_button.setAccessibleName("Developer Tor help")
        self.runtime_help_button.clicked.connect(self.open_runtime_help)
        runtime_actions.addWidget(self.runtime_help_button)

        for runtime_button in (
            self.start_runtime_button, self.stop_runtime_button,
            self.restart_runtime_button, self.runtime_logs_button,
        ):
            runtime_button.setSizePolicy(
                QSizePolicy.Policy.Fixed,
                QSizePolicy.Policy.Fixed,
            )

        runtime_header.addWidget(
            runtime_actions_host,
            1,
            Qt.AlignmentFlag.AlignVCenter,
        )
        runtime_layout.addWidget(runtime_header_host)

        details = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.runtime_details_layout = details
        self.runtime_message = QLabel("Developer Tor is stopped.", runtime)
        self.runtime_message.setObjectName("onionRuntimeMessage")
        self.runtime_message.setWordWrap(True)
        details.addWidget(self.runtime_message, 1)

        self.runtime_metrics = QLabel("", runtime)
        self.runtime_metrics.setObjectName("onionRuntimeMetrics")
        self.runtime_metrics.setMinimumWidth(0)
        self.runtime_metrics.setMaximumWidth(480)
        self.runtime_metrics.setWordWrap(True)
        self.runtime_metrics.setToolTip(
            "Tor version, process memory, runtime uptime and process ID."
        )
        self.runtime_metrics.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Preferred,
        )
        self.runtime_metrics.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        details.addWidget(self.runtime_metrics)
        runtime_layout.addLayout(details)

        self._runtime_network_summary = _DEFAULT_RUNTIME_NETWORK_MESSAGE
        self.body_layout.addWidget(runtime)

        traffic_summary = QFrame(self.body_host)
        self.traffic_summary_card = traffic_summary
        traffic_summary.setObjectName("onionTrafficSummary")
        traffic_summary.setMinimumWidth(0)
        traffic_summary.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Fixed,
        )
        traffic_summary_layout = QGridLayout(traffic_summary)
        self.traffic_summary_layout = traffic_summary_layout
        traffic_summary_layout.setContentsMargins(10, 7, 10, 7)
        traffic_summary_layout.setHorizontalSpacing(8)
        traffic_summary_layout.setVerticalSpacing(8)
        traffic_summary_layout.setAlignment(
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
        )
        self._global_traffic_metric_widgets: list[QWidget] = []
        self._global_traffic_labels: dict[str, QLabel] = {}
        for key, title in (
            ("incoming_bytes", "TOTAL IN"),
            ("outgoing_bytes", "TOTAL OUT"),
            ("http_requests", "HTTP SESSIONS"),
            ("connections", "CONNECTIONS"),
            ("errors", "ERRORS"),
            ("active_connections", "ACTIVE"),
        ):
            metric = QFrame(traffic_summary)
            metric.setObjectName("onionTrafficMetric")
            metric.setFixedSize(124, 62)
            metric.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            if key == "incoming_bytes":
                metric.setToolTip("Bytes received from Onion visitors by the hosted applications.")
            elif key == "outgoing_bytes":
                metric.setToolTip("Bytes sent from the hosted applications back to Onion visitors.")
            elif key == "http_requests":
                metric.setToolTip("Detected plaintext HTTP sessions, one first request line per TCP connection.")
            metric_layout = QVBoxLayout(metric)
            metric_layout.setContentsMargins(9, 4, 9, 4)
            metric_layout.setSpacing(2)
            caption = QLabel(title, metric)
            caption.setObjectName("onionTrafficCaption")
            value = QLabel("0", metric)
            value.setObjectName("onionTrafficValue")
            value.setMinimumWidth(0)
            value.setWordWrap(True)
            metric_layout.addWidget(caption)
            metric_layout.addWidget(value)
            self._global_traffic_metric_widgets.append(metric)
            self._global_traffic_labels[key] = value
        self.body_layout.addWidget(traffic_summary)

        service_header_host = QWidget(self.body_host)
        service_header_host.setMinimumWidth(0)
        service_header_host.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        service_header_layout = QBoxLayout(
            QBoxLayout.Direction.LeftToRight,
            service_header_host,
        )
        self.service_header_layout = service_header_layout
        service_header_layout.setContentsMargins(0, 0, 0, 0)
        service_header_layout.setSpacing(12)

        service_heading_host = QWidget(service_header_host)
        service_heading_host.setMinimumWidth(0)
        service_heading_layout = QHBoxLayout(service_heading_host)
        service_heading_layout.setContentsMargins(0, 0, 0, 0)
        service_heading_layout.setSpacing(8)
        self.service_title = QLabel("Onion Services", service_heading_host)
        service_title = self.service_title
        service_title.setObjectName("onionSectionTitle")
        service_heading_layout.addWidget(service_title)
        self.services_count_label = QLabel("0 services", service_heading_host)
        self.services_count_label.setObjectName("onionCountPill")
        self.services_count_label.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        service_heading_layout.addWidget(self.services_count_label)
        service_header_layout.addWidget(
            service_heading_host,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )

        service_tools_host = QWidget(service_header_host)
        service_tools_host.setMinimumWidth(0)
        service_tools_host.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        service_tools = QHBoxLayout(service_tools_host)
        self.service_tools_layout = service_tools
        service_tools.setContentsMargins(0, 0, 0, 0)
        service_tools.setSpacing(6)
        service_tools.addStretch(1)
        self.service_search = QLineEdit(service_tools_host)
        self.service_search.setObjectName("onionServiceSearch")
        self.service_search.setPlaceholderText("Filter services…")
        self.service_search.setClearButtonEnabled(True)
        self.service_search.setFixedWidth(190)
        self.service_search.textChanged.connect(lambda _text: self._refresh_cached_service_cards())
        self.service_search.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        service_tools.addWidget(self.service_search)

        self.service_filter = QComboBox(service_tools_host)
        self.service_filter.setObjectName("onionServiceFilter")
        self.service_filter.addItem("All states", "all")
        self.service_filter.addItem("Running", "running")
        self.service_filter.addItem("Stopped", "stopped")
        self.service_filter.addItem("Errors", "error")
        self.service_filter.setFixedWidth(116)
        self.service_filter.currentIndexChanged.connect(lambda _index: self._refresh_cached_service_cards())
        self.service_filter.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        service_tools.addWidget(self.service_filter)

        self.add_service_button = QPushButton(
            "Create Onion Service",
            service_tools_host,
        )
        self.add_service_button.setObjectName("onionActionPrimary")
        self.add_service_button.setToolTip("Create Onion Service")
        self.add_service_button.setAccessibleName("Create Onion Service")
        self._set_theme_icon(self.add_service_button, "fa6s.plus", "primary")
        self.add_service_button.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        self.add_service_button.clicked.connect(self.create_service)
        service_tools.addWidget(self.add_service_button)

        self.refresh_button = QPushButton("Refresh", service_tools_host)
        self.refresh_button.setObjectName("onionActionButton")
        self.refresh_button.setToolTip("Refresh services")
        self.refresh_button.setAccessibleName("Refresh services")
        self._set_theme_icon(self.refresh_button, "fa6s.rotate")
        self.refresh_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.refresh_button.clicked.connect(self.refresh_dashboard)
        service_tools.addWidget(self.refresh_button)
        service_header_layout.addWidget(
            service_tools_host,
            1,
            Qt.AlignmentFlag.AlignVCenter,
        )
        self.body_layout.addWidget(service_header_host)

        self.services_host = QWidget(self.body_host)
        self.services_host.setObjectName("onionServicesContent")
        self.services_host.setMinimumWidth(0)
        self.services_host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.services_layout = QVBoxLayout(self.services_host)
        self.services_layout.setContentsMargins(0, 0, 4, 0)
        self.services_layout.setSpacing(7)
        self.body_layout.addWidget(self.services_host)

        self.empty_label = QLabel(
            "No Onion Services yet.\nCreate an isolated v3 Onion Service to publish a local application. "
            "Map a loopback application address and choose public or private access.",
            self.services_host,
        )
        self.empty_label.setObjectName("onionEmptyState")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setMinimumHeight(148)
        self.services_layout.addWidget(self.empty_label)
        self.services_layout.addStretch(1)

        # Operation feedback is hidden until an action produces a message.
        # The permanent explanatory footer is intentionally removed.
        self.status_label = QLabel("", self.body_host)
        self.status_label.setObjectName("onionMuted")
        self.status_label.setWordWrap(True)
        self.body_layout.addWidget(self.status_label)
        self.status_label.hide()

        self._apply_theme(CONFIG["mode"])
        self._timer = QTimer(self)
        self._timer.setInterval(2500)
        self._timer.timeout.connect(self.refresh_dashboard)
        for button in (
            self.start_runtime_button, self.stop_runtime_button,
            self.restart_runtime_button, self.runtime_logs_button,
            self.header_create_service_button, self.add_service_button,
        ):
            button.setEnabled(False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._queue_responsive_layout()
        self._timer.start()
        self.refresh_dashboard()

    def _set_status_message(self, message: str) -> None:
        """Show operation feedback only when there is something to report."""
        value = str(message or "")
        set_localized_text(self.status_label, value)
        self.status_label.setVisible(bool(value))

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._queue_responsive_layout()

    def _queue_responsive_layout(self) -> None:
        if self._responsive_update_pending:
            return
        self._responsive_update_pending = True
        QTimer.singleShot(0, self._apply_responsive_layout)

    def _apply_responsive_layout(self, width: int | None = None) -> None:
        self._responsive_update_pending = False
        if not hasattr(self, "body_scroll"):
            return
        if width is None:
            width = self.body_scroll.viewport().width()
        width = max(0, int(width))
        narrow = width < 560
        self.layout().setContentsMargins(
            8 if width < 380 else 12 if width < 560 else 20,
            8 if width < 380 else 12,
            8 if width < 380 else 12,
            8 if width < 380 else 12,
        )
        self.hero_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if narrow
            else QBoxLayout.Direction.LeftToRight
        )
        self.settings_button.setSizePolicy(
            QSizePolicy.Policy.Expanding if narrow else QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        # Keep the action toolbar on the same row and anchored to the right.
        # At narrow widths _apply_runtime_compact_labels switches to icon-only
        # controls instead of moving the actions to another line.
        self.runtime_header_layout.setDirection(
            QBoxLayout.Direction.LeftToRight
        )
        self.runtime_header_layout.setStretch(1, 1)
        self.runtime_details_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if width < 700
            else QBoxLayout.Direction.LeftToRight
        )
        if width < 560:
            self.runtime_metrics.setMaximumWidth(max(0, width - 44))
            self.runtime_metrics.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Preferred,
            )
            self.runtime_metrics.setAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
        else:
            self.runtime_metrics.setMaximumWidth(480)
            self.runtime_metrics.setSizePolicy(
                QSizePolicy.Policy.Fixed,
                QSizePolicy.Policy.Preferred,
            )
            self.runtime_metrics.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        service_header_stacked = width < 560
        self.service_header_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if service_header_stacked
            else QBoxLayout.Direction.LeftToRight
        )
        self.service_header_layout.setStretch(
            1,
            0 if service_header_stacked else 1,
        )
        compact_toolbar = width < 1040
        self.service_search.setFixedWidth(
            72 if width < 440 else 96 if width < 620 else 132 if compact_toolbar else 190
        )
        self.service_filter.setFixedWidth(
            76 if width < 440 else 88 if width < 620 else 100 if compact_toolbar else 116
        )
        self.service_title.setText("Services" if width < 600 else "Onion Services")
        self.services_count_label.setVisible(width >= 440)
        if width < 440:
            self.header_create_service_button.setText("")
            self.header_create_service_button.setFixedSize(34, 32)
            self.add_service_button.setText("")
            self.add_service_button.setFixedSize(34, 32)
            self.refresh_button.setText("")
            self.refresh_button.setFixedSize(34, 32)
        elif compact_toolbar:
            self.header_create_service_button.setText(
                "Create" if width < 760 else "Create Onion Service"
            )
            self.header_create_service_button.setMinimumSize(0, 32)
            self.header_create_service_button.setMaximumSize(16777215, 32)
            self.add_service_button.setText("Create")
            self.add_service_button.setMinimumSize(0, 32)
            self.add_service_button.setMaximumSize(16777215, 32)
            self.refresh_button.setText("Refresh" if width >= 620 else "")
            if width < 620:
                self.refresh_button.setFixedSize(34, 32)
            else:
                self.refresh_button.setMinimumSize(0, 32)
                self.refresh_button.setMaximumSize(16777215, 32)
            self.refresh_button.setToolTip("Refresh services")
        else:
            self.header_create_service_button.setText("Create Onion Service")
            self.header_create_service_button.setMinimumSize(0, 32)
            self.header_create_service_button.setMaximumSize(16777215, 32)
            self.add_service_button.setText("Create Onion Service")
            self.add_service_button.setMinimumSize(0, 32)
            self.add_service_button.setMaximumSize(16777215, 32)
            self.refresh_button.setText("Refresh")
            self.refresh_button.setMinimumSize(0, 32)
            self.refresh_button.setMaximumSize(16777215, 32)

        for header_layout in self._responsive_card_layouts:
            header_layout.setDirection(
                QBoxLayout.Direction.TopToBottom if width < 520
                else QBoxLayout.Direction.LeftToRight
            )

        self._layout_global_traffic_metrics(width)
        self._apply_runtime_compact_labels(width)
        self.runtime_card.updateGeometry()
        self.body_host.updateGeometry()
        self.updateGeometry()

    def _layout_global_traffic_metrics(self, viewport_width: int) -> None:
        """Fill each available statistics row with equally sized metric tiles."""
        margins = self.body_layout.contentsMargins()
        grid_margins = self.traffic_summary_layout.contentsMargins()
        card_width = max(
            0,
            int(viewport_width)
            - margins.left()
            - margins.right()
            - 2,
        )
        available_width = max(
            0,
            card_width
            - grid_margins.left()
            - grid_margins.right(),
        )
        minimum_tile_width = 124
        spacing = max(0, self.traffic_summary_layout.horizontalSpacing())
        # Six metrics read most naturally as two balanced rows of three.
        # Narrow windows progressively fall back to two columns or one.
        columns = max(
            1,
            min(
                3,
                len(self._global_traffic_metric_widgets),
                (available_width + spacing) // (minimum_tile_width + spacing),
            ),
        )
        tile_width = min(
            300,
            max(
                1,
                (available_width - max(0, columns - 1) * spacing) // columns,
            ),
        )

        layout = self.traffic_summary_layout
        for metric in self._global_traffic_metric_widgets:
            layout.removeWidget(metric)
            metric.setFixedSize(tile_width, 62)

        metric_count = len(self._global_traffic_metric_widgets)
        for index, metric in enumerate(self._global_traffic_metric_widgets):
            row, column = divmod(index, columns)
            first_index = row * columns
            items_in_row = min(columns, metric_count - first_index)
            centered_column = (columns - items_in_row) // 2 + column
            layout.addWidget(
                metric,
                row,
                centered_column,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )

        rows = (
            len(self._global_traffic_metric_widgets) + columns - 1
        ) // columns
        vertical_spacing = max(0, layout.verticalSpacing())
        card_height = (
            grid_margins.top()
            + grid_margins.bottom()
            + rows * 62
            + max(0, rows - 1) * vertical_spacing
            + 2
        )
        self.traffic_summary_card.setMinimumHeight(card_height)
        self.traffic_summary_card.setMaximumHeight(card_height)
        self.traffic_summary_card.updateGeometry()
        layout.invalidate()
        layout.activate()

    def _apply_runtime_compact_labels(self, width: int) -> None:
        """Keep runtime controls right-aligned; use icons instead of wrapping."""
        labels = (
            (self.start_runtime_button, "Start", "Start runtime"),
            (self.stop_runtime_button, "Stop", "Stop runtime"),
            (self.restart_runtime_button, "Restart", "Restart runtime"),
            (self.runtime_logs_button, "Logs", "Tor runtime logs"),
        )
        icon_only = int(width) <= 760
        for button, short_text, full_text in labels:
            button.setToolTip(full_text)
            button.setAccessibleName(full_text)
            if icon_only:
                button.setText("")
                button.setFixedSize(34, 32)
            else:
                button.setText(short_text)
                button.setMinimumSize(0, 32)
                button.setMaximumSize(16777215, 32)

        self.runtime_title.setText(
            "TOR" if int(width) < 560 else "DEVELOPER TOR RUNTIME"
        )
        self.runtime_state.setVisible(int(width) >= 500)
        self.runtime_card.updateGeometry()

    def apply_theme(self, mode):
        self._apply_theme(mode)

    def _manager(self):
        return self._proxy._ensure_onion_hosting_manager()

    def _set_theme_icon(self, button: QPushButton, icon_name: str, role: str = "text") -> None:
        """Register a button icon so it follows Developer Tor's active palette."""
        button.setProperty("onionThemeIconName", icon_name)
        button.setProperty("onionThemeIconRole", role)
        self._refresh_theme_icon(button)

    def _refresh_theme_icon(self, button: QPushButton, palette=None) -> None:
        """Tint one registered icon using the current Developer Tor palette."""
        icon_name = button.property("onionThemeIconName")
        if not icon_name:
            return
        palette = palette or getattr(self, "_theme_palette", None)
        if palette is None:
            palette = desktop_palette(CONFIG.get("mode", "dark"))
        role = str(button.property("onionThemeIconRole") or "text")
        if role == "primary":
            color = "#ffffff"
        elif role == "accent":
            color = palette.accent
        elif role == "copy":
            if bool(button.property("copyFeedbackActive")):
                icon_name, color = "fa6s.check", palette.success
            else:
                icon_name, color = "fa6s.copy", palette.accent
        else:
            color = palette.text
        button.setIcon(qta.icon(str(icon_name), color=color))

    def _apply_theme(self, mode):
        p = desktop_palette(mode)
        self._theme_palette = p
        dark = mode == "dark"
        border, panel, text, muted = p.border, p.surface, p.text, p.muted
        field, accent, hover = p.field, p.accent, p.hover
        self._theme_accent = accent
        self.setStyleSheet(f"""
            QWidget {{ color: {text}; background: transparent; }}
            QFrame#onionPageHero {{ background: transparent; border: none; }}
            QFrame#onionRuntimeCard, QFrame#onionServiceCard, QFrame#onionTrafficSummary {{
                background: {panel}; border: 1px solid {border}; border-radius: 8px;
            }}
            QFrame#onionTrafficMetric {{
                background: {field}; border: 1px solid {border}; border-radius: 8px;
            }}
            QLabel#onionTrafficCaption {{
                color: {muted}; font-size: 8px; font-weight: 800; letter-spacing: 0.5px;
            }}
            QLabel#onionTrafficValue {{
                color: {text}; font-size: 13px; font-weight: 800;
            }}
            QLabel#onionServiceTraffic {{
                color: {muted}; font-size: 9px; padding: 2px 3px;
            }}
            QLineEdit#onionServiceSearch, QComboBox#onionServiceFilter {{
                min-height: 30px; padding: 2px 8px; border: 1px solid {border};
                border-radius: 8px; background: {field}; color: {text};
            }}
            QLineEdit#onionServiceSearch:focus, QComboBox#onionServiceFilter:focus {{
                border-color: {accent};
            }}
            QLabel#onionHeroIcon {{
                background: {p.primary}; border: 1px solid {p.primary}; border-radius: 8px;
            }}
            QLabel#onionPageTitle {{ color: {text}; font-size: 14pt; font-weight: 700; }}
            QLabel#onionHeroDescription {{ color: {muted}; font-size: 9pt; }}
            QLabel#onionSectionTitle {{ color: {text}; font-size: 13px; font-weight: 800; }}
            QLabel#onionMuted {{ color: {muted}; font-size: 9px; }}
            QLabel#onionEmptyState {{
                color: {muted}; background: {field}; border: 1px dashed {border};
                border-radius: 12px; padding: 22px; font-size: 11px;
            }}
            QFrame#onionRuntimeCard {{ border-left: 3px solid {accent}; }}
            QWidget#onionRuntimeHeading {{ background: transparent; }}
            QFrame#onionServiceCard:hover {{ border-color: {accent}; }}
            QLabel#onionRuntimeState, QLabel#onionCountPill {{
                color: {muted}; background: {field}; border: 1px solid {border};
                border-radius: 7px; padding: 3px 8px; font-size: 8px; font-weight: 800;
            }}
            QLabel#onionRuntimeState[runtimeState="ready"] {{
                color: {p.success}; border-color: {p.success};
            }}
            QLabel#onionRuntimeState[runtimeState="failed"] {{
                color: {p.danger}; border-color: {p.danger};
            }}
            QLabel#onionRuntimeMessage {{ color: {text}; font-size: 10px; font-weight: 650; }}
            QLabel#onionRuntimeMetrics {{
                color: {muted}; background: transparent; border: none;
                padding: 0; font-size: 8px; font-weight: 650;
            }}
            QPushButton#onionActionButton {{
                min-height: 30px; padding: 0 10px; border: 1px solid {border};
                border-radius: 8px; background: {field}; color: {text}; font-weight: 700;
            }}
            QPushButton#onionActionButton:hover {{
                border-color: {accent}; background: {hover};
            }}
            QPushButton#onionActionPrimary {{
                min-height: 32px; padding: 0 12px; border: 1px solid {p.primary};
                border-radius: 7px; background: {p.primary}; color: #ffffff; font-weight: 700;
            }}
            QPushButton#onionActionPrimary:hover {{ background: {p.primary_hover}; }}
            QPushButton#onionHelpButton {{
                min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px;
                padding: 0; border: 1px solid {border}; border-radius: 14px;
                background: {field}; color: {accent}; font-weight: 800;
            }}
            QPushButton#onionHelpButton:hover {{
                border-color: {accent}; background: {hover};
            }}
            QPushButton#onionActionButton:disabled, QPushButton#onionActionPrimary:disabled {{
                color: {muted}; background: {field}; border-color: {border};
            }}
            QPushButton#onionQrButton, QPushButton#onionCopyUrlButton {{
                min-width: 36px; max-width: 36px; min-height: 36px; max-height: 36px;
                padding: 0; border: 1px solid {border}; border-radius: 9px;
                background: {field}; color: {accent};
            }}
            QPushButton#onionQrButton:hover, QPushButton#onionCopyUrlButton:hover {{
                border-color: {accent}; background: {hover};
            }}
            QPushButton#onionQrButton:disabled, QPushButton#onionCopyUrlButton:disabled {{
                color: {muted}; background: {field}; border-color: {border};
            }}
            QScrollArea#onionDeveloperBodyScroll {{ background: transparent; border: none; }}
            QWidget#onionDeveloperBodyContent, QWidget#onionServicesContent {{
                background: transparent; border: none;
            }}
            QLabel#onionServiceName {{ color: {text}; font-size: 12px; font-weight: 800; }}
            QLabel#onionServiceDetail {{ color: {muted}; font-size: 9px; }}
            QLabel#onionServiceAddress {{
                color: {text}; background: {field}; border: 1px solid {border};
                border-radius: 8px; padding: 6px 8px; font-family: Consolas, monospace;
                font-size: 9px; selection-background-color: {accent};
            }}
            QLabel#onionStatusPill {{
                color: {muted}; background: {field}; border: 1px solid {border};
                border-radius: 7px; padding: 3px 8px; font-size: 8px; font-weight: 800;
            }}
            QTableWidget#onionActivityTable {{
                background: {field}; alternate-background-color: {panel};
                color: {text}; gridline-color: {border};
                border: 1px solid {border}; border-radius: 8px;
                selection-background-color: {accent}; selection-color: #ffffff;
            }}
            QHeaderView::section {{
                background: {panel}; color: {muted}; border: none;
                border-bottom: 1px solid {border}; padding: 7px 8px;
                font-size: 9px; font-weight: 750;
            }}
            QLabel#onionActivitySummary {{
                color: {accent}; background: {field}; border: 1px solid {border};
                border-radius: 8px; padding: 8px 10px; font-size: 10px; font-weight: 800;
            }}
            QLineEdit, QComboBox, QSpinBox, QTextEdit {{
                min-height: 30px; padding: 2px 8px; border: 1px solid {border};
                border-radius: 8px; background: {field}; color: {text};
            }}
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QTextEdit:focus {{
                border-color: {accent};
            }}
            QSpinBox::up-button {{
                subcontrol-origin: padding; subcontrol-position: top right;
                width: 17px; margin: 2px 2px 0 0;
                background: transparent; border: none;
                border-top-right-radius: 4px;
            }}
            QSpinBox::down-button {{
                subcontrol-origin: padding; subcontrol-position: bottom right;
                width: 17px; margin: 0 2px 2px 0;
                background: transparent; border: none;
                border-bottom-right-radius: 4px;
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding; subcontrol-position: right center;
                width: 25px; border: none; border-left: 1px solid {border};
                background: {field}; border-top-right-radius: 7px; border-bottom-right-radius: 7px;
            }}
            QComboBox QAbstractItemView, QAbstractItemView {{
                background: {panel}; color: {text}; border: 1px solid {border};
                outline: none; selection-background-color: {accent}; selection-color: #ffffff;
            }}
            QComboBox QAbstractItemView::item, QAbstractItemView::item {{
                min-height: 25px; padding: 5px 9px;
            }}
            QComboBox QAbstractItemView::item:selected, QAbstractItemView::item:selected {{
                background: {accent}; color: #ffffff;
            }}
        """)
        for button in self.findChildren(QPushButton):
            self._refresh_theme_icon(button, p)
        for qr_button in self.findChildren(QrCodeButton):
            qr_button.apply_theme(mode)
        self._update_page_title_minimum_width()

    def eventFilter(self, watched, event):
        if (
            hasattr(self, "body_scroll")
            and watched is self.body_scroll.viewport()
            and event.type() == QEvent.Type.Resize
        ):
            self._queue_responsive_layout()
        if watched is self.page_title and event.type() == QEvent.Type.FontChange:
            self._update_page_title_minimum_width()
        return super().eventFilter(watched, event)

    def _update_page_title_minimum_width(self):
        # QLabel's size hint can be a few pixels narrower than the painted
        # glyph bounds. Reserve a small right-side safety margin, recalculating
        # whenever the title font changes (including runtime scaling changes).
        self.page_title.ensurePolished()
        title_width = self.page_title.fontMetrics().boundingRect(
            self.page_title.text()
        ).width()
        self.page_title.setMinimumWidth(title_width + 10)

    def _run(self, key: str, callback, *args, finished=None):
        if key in self._workers:
            return
        worker = Worker(callback, *args)
        relay = _WorkerResultRelay(self, key, finished)
        worker.signals.finished.connect(relay.on_finished)
        worker.signals.error.connect(relay.on_error)
        worker.signals.cancelled.connect(relay.on_cancelled)
        self._workers[key] = worker
        self._worker_relays[key] = relay
        self._update_action_states()
        self._thread_pool.start(worker)

    def _release_worker(self, key: str):
        self._workers.pop(key, None)
        relay = self._worker_relays.pop(key, None)
        if relay is not None:
            relay.deleteLater()

    @Slot(str, str, object)
    def _on_worker_finished(self, key: str, result: str, callback=None):
        self._release_worker(key)
        if callback is not None:
            try:
                callback(result)
            except Exception:
                logger.exception("Developer Tor UI completion handler failed.")
        self.refresh_dashboard()
        self._update_action_states()

    @Slot(str, str)
    def _on_worker_error(self, key: str, error: str):
        self._release_worker(key)
        self._set_status_message(error)
        logger.warning("Developer Tor operation '%s' failed: %s", key, error)
        self.refresh_dashboard()
        self._update_action_states()
        if self._proxy is not None:
            logs = getattr(self._proxy, "logs_widget", None)
            if logs is not None:
                logs.update_log(
                    f"Developer Tor operation '{key}' failed: {error}",
                    level="error",
                )
        from ui_.window.feedback import notify_if_page_inactive

        notify_if_page_inactive(
            self,
            self._app_window,
            "Developer Tor operation failed",
            "A Developer Tor operation failed. Reopen Developer Tor or the Event Log to review the details.",
            "warning",
        )

    @Slot(str, str)
    def _on_worker_cancelled(self, key: str, detail: str):
        self._release_worker(key)
        self._set_status_message(detail or "Developer Tor operation cancelled.")
        self.refresh_dashboard()
        self._update_action_states()

    @Slot(object)
    def _on_runtime_progress(self, update):
        state, progress, message = update
        state_value = str(state).lower().split(".")[-1]
        text = str(message or state_value.title())
        if progress is not None:
            text = f"{int(progress)}% · {text}"
        set_localized_text(self.runtime_message, text)
        set_localized_text(self.runtime_state, state_value.replace("_", " ").upper())
        self.runtime_state.setProperty("runtimeState", state_value)
        self.runtime_state.style().unpolish(self.runtime_state)
        self.runtime_state.style().polish(self.runtime_state)
        current_snapshot = dict(self._last_snapshot or {})
        current_snapshot["state"] = state_value
        self._last_snapshot = current_snapshot
        # Keep Stop available as soon as the first STARTING/BOOTSTRAPPING
        # update arrives, even before the next dashboard snapshot completes.
        self._update_action_states()

    def _runtime_callback(self, state, progress, message):
        self.runtime_progress.emit((state, progress, message))

    def start_runtime(self):
        if "runtime_stop" in self._workers:
            return
        self._set_status_message("Starting the independent Developer Tor process…")
        self._run(
            "runtime",
            self._manager().start_runtime,
            self._runtime_callback,
            finished=lambda _result: self._set_status_message("Developer Tor is ready."),
        )

    def stop_runtime(self):
        if "runtime_stop" in self._workers:
            return
        manager = self._manager()
        startup_in_flight = "runtime" in self._workers
        known_state = str((self._last_snapshot or {}).get("state") or "").lower()
        if not startup_in_flight and known_state == "stopped":
            return

        # Set the manager's cancellation Event on the GUI thread before
        # scheduling the joining/cleanup worker. This interrupts bootstrap at
        # once, even if the worker pool is temporarily busy with a dashboard.
        request_stop = getattr(manager, "request_runtime_stop", None)
        if callable(request_stop):
            request_stop(cancel_start=startup_in_flight)
        self._set_status_message("Stopping Onion Services and Developer Tor…")
        self._run(
            "runtime_stop",
            manager.stop_runtime,
            finished=lambda _result: self._on_runtime_stop_finished(manager),
        )

    def _on_runtime_stop_finished(self, manager) -> None:
        """Restore the reusable lifecycle after a previously failed app Exit."""
        if bool(getattr(manager, "_shutdown_requested", False)):
            resume = getattr(manager, "resume_after_cancelled_shutdown", None)
            if callable(resume):
                try:
                    resume()
                except Exception as exc:
                    logger.warning(
                        "Developer Tor stopped, but its lifecycle could not be resumed: %s",
                        exc,
                    )
                    self._set_status_message(
                        "Developer Tor stopped, but its runtime storage is not ready to restart: "
                        + str(exc)
                    )
                    return
        self._set_status_message("Developer Tor has stopped.")

    def restart_runtime(self):
        manager = self._manager()
        self._set_status_message("Restarting Developer Tor…")
        def restart():
            manager.stop_runtime()
            manager.start_runtime(self._runtime_callback)
        self._run(
            "runtime", restart,
            finished=lambda _result: self._set_status_message("Developer Tor restarted."),
        )

    def _update_action_states(self):
        starting = "runtime" in self._workers
        stopping = "runtime_stop" in self._workers
        busy = starting or stopping
        state = str((self._last_snapshot or {}).get("state") or "stopped").lower()
        runtime_active = starting or state != "stopped"

        self.settings_button.setEnabled(not busy)
        self.start_runtime_button.setEnabled(
            not busy and state in {"stopped", "failed"}
        )
        # Unlike Start/Restart, Stop remains enabled during STARTING and
        # BOOTSTRAPPING. It is disabled only after a Stop worker is accepted.
        self.stop_runtime_button.setEnabled(runtime_active and not stopping)
        self.restart_runtime_button.setEnabled(
            not busy and state != "stopped"
        )
        self.header_create_service_button.setEnabled(not busy)
        self.add_service_button.setEnabled(not busy)
        self.refresh_button.setEnabled(not busy)

    def open_settings(self):
        manager = self._manager()
        try:
            saved_settings = manager.settings_snapshot()
        except Exception as exc:
            QMessageBox.warning(self, "Developer Tor settings unavailable", str(exc))
            return
        dialog = DeveloperTorSettingsDialog(self, saved_settings)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        try:
            manager.save_settings(dialog.values())
            state = manager.runtime_snapshot()["state"]
            if state == "stopped":
                self._set_status_message("Developer Tor settings saved. They will apply on the next start.")
            else:
                self._set_status_message("Developer Tor settings saved. Restart the runtime to apply them.")
                QMessageBox.information(
                    self,
                    "Settings saved",
                    "The active Developer Tor process is unchanged. Restart Developer Tor to apply the new network settings.",
                )
            self.refresh_dashboard()
        except Exception as exc:
            QMessageBox.warning(self, "Could not save Developer Tor settings", str(exc))

    def create_service(self):
        dialog = OnionServiceDialog(self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        values = dialog.values()
        try:
            service_id = self._manager().create_service(**values)
            self._set_status_message("Onion Service profile saved.")
            self.refresh_dashboard()
            if values.get("auto_start") and self._manager().runtime_snapshot()["state"] == "ready":
                self._run(f"service:{service_id}", self._manager().start_service, service_id)
        except Exception as exc:
            QMessageBox.warning(self, "Could not create Onion Service", str(exc))

    def edit_service(self, service: dict):
        if service.get("running"):
            QMessageBox.information(self, "Stop before editing", "Stop this Onion Service before changing its settings.")
            return
        dialog = OnionServiceDialog(self, service)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        try:
            self._manager().update_service(service["id"], **dialog.values())
            self._set_status_message("Onion Service settings saved.")
            self.refresh_dashboard()
        except Exception as exc:
            QMessageBox.warning(self, "Could not update Onion Service", str(exc))

    def start_service(self, service_id: str):
        manager = self._manager()
        if manager.runtime_snapshot()["state"] != "ready":
            QMessageBox.information(
                self, "Developer Tor is not ready",
                "Start Developer Tor and wait for bootstrap to reach 100% before starting an Onion Service.",
            )
            return
        self._set_status_message("Checking the local web server and creating the Onion Service…")
        self._run(f"service:{service_id}", manager.start_service, service_id)

    def stop_service(self, service_id: str):
        self._run(f"service:{service_id}", self._manager().stop_service, service_id)

    def rotate_service_address(self, service: dict):
        choice = QMessageBox.question(
            self,
            "Generate a new Onion address",
            "This replaces the service's Tor identity. The current .onion address will stop working "
            "and cannot be restored. If the service is running, it will be stopped and republished "
            "with a short interruption. The local target and private client authorization key "
            "will be preserved. Continue?",
            StandardButton.Yes | StandardButton.No,
            StandardButton.No,
        )
        if choice != StandardButton.Yes:
            return

        manager = self._manager()
        service_id = str(service["id"])

        def rotate_and_restart():
            current = next(
                (item for item in manager.services_snapshot() if str(item["id"]) == service_id),
                None,
            )
            if current is None:
                raise OnionHostingError("The selected Onion Service no longer exists.")
            if current.get("running"):
                manager.stop_service(service_id)
            manager.rotate_service_identity(service_id)
            if manager.runtime_snapshot()["state"] == "ready":
                return manager.start_service(service_id)
            return ""

        def completed(result):
            address = str(result or "").strip().strip('"')
            if address and address.endswith(".onion"):
                extra = (
                    " Export/share a fresh client authorization line."
                    if service.get("access_mode") == "private" else ""
                )
                self._set_status_message(
                    f"New Onion address created: {address}. Share the new address with visitors.{extra}"
                )
            else:
                self._set_status_message(
                    "The old identity was removed. Start the service to create its new Onion address."
                )

        self._set_status_message("Rotating the Onion Service identity…")
        self._run(f"service:{service_id}", rotate_and_restart, finished=completed)

    def open_service_activity(self, service: dict):
        manager = self._manager()
        OnionServiceActivityDialog(self, manager, service).exec()

    def delete_service(self, service: dict):
        choice = QMessageBox.question(
            self, "Delete Onion Service",
            f"Delete '{service['display_name']}' and remove its stored identity keys? This cannot be undone.",
            StandardButton.Yes | StandardButton.No,
            StandardButton.No,
        )
        if choice != StandardButton.Yes:
            return
        self._run(f"service:{service['id']}", self._manager().delete_service, service["id"])

    def copy_address(self, address: str, button: QPushButton | None = None):
        if not address:
            return
        try:
            QApplication.clipboard().setText("http://" + address)
        except Exception:
            logger.exception("Could not copy the Developer Tor Onion address to the clipboard.")
            return

        if button is not None:
            button.setProperty("copyFeedbackActive", True)
            button.setToolTip("Onion address copied to clipboard.")
            timer = button.findChild(QTimer, "onionCopyFeedbackTimer")
            if timer is None:
                timer = QTimer(button)
                timer.setObjectName("onionCopyFeedbackTimer")
                timer.setSingleShot(True)
                timer.timeout.connect(
                    lambda target=button: self._restore_copy_feedback(target)
                )
            timer.start(_COPY_FEEDBACK_DURATION_MS)
            self._refresh_theme_icon(button)
        self._set_status_message("Onion URL copied.")

    def _restore_copy_feedback(self, button: QPushButton) -> None:
        """Restore the Onion copy icon after its short success acknowledgement."""
        button.setProperty("copyFeedbackActive", False)
        button.setToolTip(
            str(button.property("copyFeedbackDefaultToolTip") or "Copy Onion address")
        )
        self._refresh_theme_icon(button)

    def copy_client_auth(self, service_id: str):
        try:
            value = self._manager().client_auth_private_file(service_id)
            QApplication.clipboard().setText(value)
            self._set_status_message(
                "Private client authorization key copied. Treat it like a password and share it only with the intended visitor."
            )
        except Exception as exc:
            QMessageBox.warning(self, "Client authorization unavailable", str(exc))

    def open_address(self, address: str):
        if address:
            QDesktopServices.openUrl(QUrl("http://" + address))

    def open_runtime_help(self):
        """Show secondary runtime and network details without increasing card height."""
        message = (
            "Developer Tor runs its own Tor process for hosted Onion Services. "
            "It is independent from Main Tor and Custom Tor.\n\n"
            f"Status: {self.runtime_state.text()}\n"
            f"Current state: {self.runtime_message.text()}\n"
            f"Runtime details: {self.runtime_metrics.text() or 'Not available yet'}\n\n"
            "Network configuration:\n"
            f"{self._runtime_network_summary}"
        )
        QMessageBox.information(self, "Developer Tor help", message)

    def open_runtime_logs(self):
        manager = self._manager()
        TorLogDialog(self, manager.log_path, manager=manager.manager).exec()

    def _filtered_services(self, services: list[dict]) -> list[dict]:
        query = self.service_search.text().strip().casefold()
        selected_state = str(self.service_filter.currentData() or "all")
        result = []
        for service in services:
            state = (
                "error" if service.get("error")
                else "running" if service.get("running")
                else "stopped"
            )
            if selected_state != "all" and state != selected_state:
                continue
            searchable = " ".join((
                str(service.get("display_name", "")),
                str(service.get("address", "")),
                str(service.get("id", "")),
                str(service.get("local_host", "")),
                str(service.get("local_port", "")),
            )).casefold()
            if query and query not in searchable:
                continue
            result.append(service)
        return result

    def _refresh_traffic_metrics(self, snapshots: dict) -> None:
        totals = snapshots.get("global") or {}
        for key, label in self._global_traffic_labels.items():
            value = totals.get(key, 0)
            label.setText(
                _format_bytes(value)
                if key in {"incoming_bytes", "outgoing_bytes"}
                else f"{int(value):,}"
            )
        per_service = snapshots.get("services") or {}
        for service_id, labels in self._service_traffic_widgets.items():
            snapshot = per_service.get(service_id) or {}
            labels["incoming_bytes"].setText(_format_bytes(snapshot.get("incoming_bytes", 0)))
            labels["outgoing_bytes"].setText(_format_bytes(snapshot.get("outgoing_bytes", 0)))
            labels["http_requests"].setText(f"{int(snapshot.get('http_requests', 0)):,}")
            labels["errors"].setText(f"{int(snapshot.get('errors', 0)):,}")
            labels["active_connections"].setText(f"{int(snapshot.get('active_connections', 0)):,}")

    def _collect_dashboard_snapshot(self) -> str:
        """Collect runtime, profile inventory and SQLite counters off the GUI thread."""
        manager = self._manager()
        runtime = manager.runtime_snapshot()
        services = manager.services_snapshot()
        service_ids = [str(service["id"]) for service in services]
        batch_snapshot = getattr(manager, "traffic_snapshots", None)
        if callable(batch_snapshot):
            traffic = batch_snapshot(service_ids)
        else:
            # Keep the page usable with older manager implementations and test doubles.
            traffic = {
                "global": manager.traffic_snapshot(),
                "services": {
                    service_id: manager.traffic_snapshot(service_id)
                    for service_id in service_ids
                },
            }
        return json.dumps(
            {"runtime": runtime, "services": services, "traffic": traffic},
            separators=(",", ":"), default=str,
        )

    def refresh_dashboard(self):
        if not self.isVisible():
            return
        if self._dashboard_refresh_in_progress:
            self._dashboard_refresh_pending = True
            return
        self._dashboard_refresh_in_progress = True
        worker = Worker(self._collect_dashboard_snapshot)
        worker.signals.finished.connect(self._on_dashboard_snapshot)
        worker.signals.error.connect(self._on_dashboard_snapshot_failed)
        self._dashboard_worker = worker
        self._thread_pool.start(worker)

    def _on_dashboard_snapshot(self, result: str) -> None:
        self._dashboard_refresh_in_progress = False
        self._dashboard_worker = None
        try:
            payload = json.loads(result)
            runtime = payload["runtime"]
            services = payload.get("services") or []
            traffic = payload.get("traffic") or {}
        except (TypeError, ValueError, KeyError) as exc:
            self._on_dashboard_snapshot_failed(f"Invalid dashboard snapshot: {exc}")
            return

        self._dashboard_initialized = True
        self._last_traffic_snapshots = traffic
        if runtime != self._last_snapshot:
            self._last_snapshot = dict(runtime)
            state = str(runtime["state"]).lower()
            set_localized_text(self.runtime_state, state.replace("_", " ").upper())
            self.runtime_state.setProperty("runtimeState", state)
            self.runtime_state.style().unpolish(self.runtime_state)
            self.runtime_state.style().polish(self.runtime_state)
            set_localized_text(self.runtime_message, str(runtime["message"]))
            network_summary = str(
                runtime.get("network_summary") or _DEFAULT_RUNTIME_NETWORK_MESSAGE
            )
            self._runtime_network_summary = network_summary
            if state == "ready" and runtime.get("progress") is not None:
                set_localized_text(self.runtime_message, f"{runtime['progress']}% · {runtime['message']}")
            version = runtime.get("version") or "version unavailable"
            memory = int(runtime.get("memory_bytes") or 0)
            memory_text = f"{memory / (1024 * 1024):.1f} MiB" if memory else "—"
            uptime = int(runtime.get("uptime_seconds") or 0)
            pid = runtime.get("pid")
            if pid:
                identity = "verified" if runtime.get("process_identity_verified") else "unverified"
                process_text = f"PID {pid} · {identity}"
            else:
                process_text = "PID —"
            set_localized_text(self.runtime_metrics, 
                f"{version}  ·  {memory_text}  ·  "
                f"{uptime // 3600:02d}:{(uptime // 60) % 60:02d}:{uptime % 60:02d}  ·  {process_text}"
            )

        self._last_services = [dict(item) for item in services]
        set_localized_text(self.services_count_label, 
            f"{len(services)} service" + ("" if len(services) == 1 else "s")
        )
        self._refresh_cached_service_cards()
        self._update_action_states()
        self.runtime_logs_button.setEnabled(True)

        if self._dashboard_refresh_pending:
            self._dashboard_refresh_pending = False
            QTimer.singleShot(0, self.refresh_dashboard)

    def _on_dashboard_snapshot_failed(self, error: str) -> None:
        self._dashboard_refresh_in_progress = False
        self._dashboard_worker = None
        set_localized_text(self.runtime_message, f"Dashboard refresh failed: {error}")
        logger.warning("Developer Tor dashboard refresh failed: %s", error)
        if self._dashboard_refresh_pending and self.isVisible():
            self._dashboard_refresh_pending = False
            QTimer.singleShot(0, self.refresh_dashboard)

    def _refresh_cached_service_cards(self) -> None:
        if self._last_services is None:
            return
        visible = self._filtered_services(self._last_services)
        visible_ids = tuple(str(item["id"]) for item in visible)
        if visible != self._last_rendered_services or visible_ids != self._last_visible_service_ids:
            self._last_rendered_services = [dict(item) for item in visible]
            self._last_visible_service_ids = visible_ids
            self._rebuild_service_cards(visible, total_count=len(self._last_services))
        self._refresh_traffic_metrics(self._last_traffic_snapshots)

    def _rebuild_service_cards(self, services: list[dict], *, total_count: int = 0):
        # The empty-state label is permanent. Only remove cards created by the
        # previous snapshot; deleting the placeholder left a live Python wrapper
        # around an already-destroyed QLabel and crashed the next refresh.
        for card in self._service_card_widgets:
            self.services_layout.removeWidget(card)
            card.hide()
            card.deleteLater()
        self._service_card_widgets.clear()
        self._service_traffic_widgets.clear()
        self._responsive_card_layouts.clear()

        set_localized_text(
            self.empty_label,
            "No Onion Services yet.\nCreate an isolated v3 Onion Service to publish a local application. "
            "Map a loopback application address and choose public or private access."
            if total_count == 0
            else "No services match the current search or state filter.\nClear the search or select All states to see your services."
        )
        self.empty_label.setVisible(not services)
        for service in services:
            card = self._service_card(service)
            self._service_card_widgets.append(card)
            # Keep the placeholder at index 0 and the stretch at the end.
            self.services_layout.insertWidget(self.services_layout.count() - 1, card)
        self._apply_responsive_layout()

    def _service_card(self, service: dict) -> QWidget:
        card = QFrame(self.services_host)
        card.setObjectName("onionServiceCard")
        card.setMinimumWidth(0)
        card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(13, 10, 13, 10)
        layout.setSpacing(7)

        header = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        name = QLabel(str(service["display_name"]), card)
        name.setObjectName("onionServiceName")
        name.setMinimumWidth(0)
        name.setWordWrap(True)
        name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        header.addWidget(name)
        state = "RUNNING" if service.get("running") else "STOPPED"
        if service.get("error"):
            state = "ERROR"
        pill = QLabel(state, card)
        pill.setObjectName("onionStatusPill")
        pill.setMinimumWidth(0)
        header.addWidget(pill)
        layout.addLayout(header)

        address = str(service.get("address") or "Address will be assigned when the service starts")
        address_row = QHBoxLayout()
        address_row.setContentsMargins(0, 0, 0, 0)
        address_row.setSpacing(8)
        address_label = QLabel(address, card)
        address_label.setObjectName("onionServiceAddress")
        address_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        address_label.setWordWrap(True)
        address_label.setMinimumWidth(0)
        address_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        address_row.addWidget(address_label, 1)

        copy_url = QPushButton(card)
        copy_url.setObjectName("onionCopyUrlButton")
        self._set_theme_icon(copy_url, "fa6s.copy", "copy")
        copy_url.setFixedSize(36, 36)
        copy_url.setToolTip("Copy Onion address")
        copy_url.setAccessibleName("Copy Onion address")
        copy_url.setProperty("copyFeedbackDefaultToolTip", "Copy Onion address")
        copy_url.setProperty("copyFeedbackActive", False)
        copy_url.setEnabled(bool(service.get("address")))
        copy_url.clicked.connect(
            lambda _checked=False, value=service.get("address", ""), button=copy_url:
                self.copy_address(value, button)
        )
        address_row.addWidget(copy_url, 0, Qt.AlignmentFlag.AlignVCenter)

        private_service = service.get("access_mode") == "private"
        qr_description = (
            "Scan with Tor Browser to open this Onion Service. "
            "This is a private service, so visitors also need its client authorization key."
            if private_service else
            "Scan with Tor Browser to open this Onion Service address."
        )
        qr_button = QrCodeButton(
            f"http://{address}" if service.get("address") else "",
            parent=card,
            button_text="",
            title=f"Share · {service.get('display_name', 'Onion Service')}",
            description=qr_description,
            display_value=address if service.get("address") else None,
        )
        qr_button.setObjectName("onionQrButton")
        self._set_theme_icon(qr_button, "fa6s.qrcode", "accent")
        qr_button.setFixedSize(36, 36)
        qr_button.setToolTip("Show Onion address as a QR code")
        qr_button.setEnabled(bool(service.get("address")))
        address_row.addWidget(qr_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(address_row)

        lifetime = "Persistent" if service.get("persistent") else "Temporary"
        access = "Private access" if service.get("access_mode") == "private" else "Public access"
        mappings = service.get("port_mappings") or [{
            "onion_port": service["onion_port"],
            "local_host": service["local_host"],
            "local_port": service["local_port"],
        }]
        mapping_summary = " · ".join(
            f"{item.get('onion_port')}→{item.get('local_host')}:{item.get('local_port')}"
            for item in mappings
        )
        detail = QLabel(
            f"{mapping_summary}  ·  {lifetime}  ·  {access}",
            card,
        )
        detail.setObjectName("onionServiceDetail")
        detail.setWordWrap(True)
        detail.setMinimumWidth(0)
        detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(detail)

        traffic_row = _FlowLayout(spacing=10)
        traffic_row.setContentsMargins(0, 0, 0, 0)
        traffic_labels = {}
        traffic_metric_widgets = []
        for key, caption in (
            ("incoming_bytes", "IN"),
            ("outgoing_bytes", "OUT"),
            ("http_requests", "HTTP"),
            ("errors", "ERR"),
            ("active_connections", "ACTIVE"),
        ):
            metric_widget = QWidget(card)
            metric_widget.setFixedWidth(96)
            metric_widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
            metric = QHBoxLayout(metric_widget)
            metric.setContentsMargins(0, 0, 0, 0)
            metric.setSpacing(5)
            title = QLabel(caption, card)
            title.setObjectName("onionTrafficCaption")
            value = QLabel("0", card)
            value.setObjectName("onionServiceTraffic")
            value.setToolTip(
                "Detected plaintext HTTP sessions (one first request line per TCP connection)."
                if key == "http_requests" else
                "Failed or aborted local relay connections." if key == "errors" else caption.title()
            )
            title.setMinimumWidth(0)
            value.setMinimumWidth(0)
            metric.addWidget(title)
            metric.addWidget(value)
            traffic_metric_widgets.append(metric_widget)
            traffic_row.addWidget(metric_widget)
            traffic_labels[key] = value
        layout.addLayout(traffic_row)
        self._service_traffic_widgets[str(service["id"])] = traffic_labels

        if service.get("error"):
            error = QLabel(str(service["error"]), card)
            error.setObjectName("onionServiceDetail")
            error.setWordWrap(True)
            layout.addWidget(error)

        actions = _FlowLayout(spacing=6)
        actions.setContentsMargins(0, 0, 0, 0)
        action_buttons = []
        if service.get("running"):
            start = QPushButton("Stop", card)
            self._set_theme_icon(start, "fa6s.stop")
            start.clicked.connect(lambda _checked=False, key=service["id"]: self.stop_service(key))
        else:
            start = QPushButton("Start", card)
            self._set_theme_icon(start, "fa6s.play")
            start.setEnabled(self._last_snapshot is not None and self._last_snapshot.get("state") == "ready")
            start.clicked.connect(lambda _checked=False, key=service["id"]: self.start_service(key))
        start.setObjectName("onionActionButton")
        action_buttons.append(start)

        if service.get("access_mode") == "private":
            auth = QPushButton("Copy client key", card)
            auth.setObjectName("onionActionButton")
            self._set_theme_icon(auth, "fa6s.key")
            auth.setEnabled(bool(service.get("address")))
            auth.clicked.connect(lambda _checked=False, key=service["id"]: self.copy_client_auth(key))
            action_buttons.append(auth)

        open_button = QPushButton("Open address", card)
        open_button.setObjectName("onionActionButton")
        self._set_theme_icon(open_button, "fa6s.arrow-up-right-from-square")
        open_button.setEnabled(bool(service.get("address")))
        open_button.setToolTip("The default browser must be configured to route .onion addresses through Tor.")
        open_button.clicked.connect(lambda _checked=False, value=service.get("address", ""): self.open_address(value))
        action_buttons.append(open_button)

        activity = QPushButton("Request logs", card)
        activity.setObjectName("onionActionButton")
        self._set_theme_icon(activity, "fa6s.chart-line")
        activity.setToolTip("Open request and traffic history for this Onion Service")
        activity.clicked.connect(
            lambda _checked=False, data=dict(service): self.open_service_activity(data)
        )
        action_buttons.append(activity)

        new_address = QPushButton("New address", card)
        new_address.setObjectName("onionActionButton")
        self._set_theme_icon(new_address, "fa6s.arrows-rotate")
        new_address.setToolTip(
            "Rotate the identity. A running service is stopped and republished with a short interruption."
        )
        new_address.setEnabled(
            bool(service.get("address")) and f"service:{service['id']}" not in self._workers
        )
        new_address.clicked.connect(
            lambda _checked=False, data=dict(service): self.rotate_service_address(data)
        )
        action_buttons.append(new_address)

        edit = QPushButton("Edit", card)
        edit.setObjectName("onionActionButton")
        self._set_theme_icon(edit, "fa6s.pen")
        edit.setEnabled(not service.get("running"))
        edit.clicked.connect(lambda _checked=False, data=dict(service): self.edit_service(data))
        action_buttons.append(edit)

        delete = QPushButton("Delete", card)
        delete.setObjectName("onionActionButton")
        self._set_theme_icon(delete, "fa6s.trash-can")
        delete.clicked.connect(lambda _checked=False, data=dict(service): self.delete_service(data))
        action_buttons.append(delete)
        for action_button in action_buttons:
            action_button.setSizePolicy(
                QSizePolicy.Policy.Fixed,
                QSizePolicy.Policy.Fixed,
            )
            actions.addWidget(action_button)
        layout.addLayout(actions)
        self._responsive_card_layouts.append(header)
        return card
