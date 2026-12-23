"""Versioned manager for the verified sing-box system tunnel engine."""
from __future__ import annotations

import ast
import logging
from datetime import datetime, timezone
import time

import qtawesome as qta
from PySide6.QtCore import Qt, QThreadPool, QUrl, Signal, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QCheckBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui_.window.design import desktop_palette
from ui_.window.i18n import set_localized_text
from config import CONFIG
from ui_.window.dialogs import QMessageBox
from torproxy.network import tor_socks_proxy_url
from torproxy.system_tunnel import (
    SING_BOX_LATEST_VERSION,
    SUPPORTED_SING_BOX_VERSIONS,
    SystemTunnelError,
)
from ui_.worker.worker import Worker
from ui_.widgets.button_spinner import ButtonIconSpinner

logger = logging.getLogger(__name__)


class TunnelManagerWindow(QWidget):
    """Install, select, verify and operate the pinned sing-box TUN engine."""

    progress_changed = Signal(str, int, int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parent = parent
        self.proxy = getattr(parent, "proxyWidget", None)
        self.manager = getattr(self.proxy, "system_tunnel_manager", None)
        self._platform_supported = False
        self._pool = QThreadPool(self)
        self._busy = False
        self._operation = ""
        self._worker = None
        self._last_tunnel_status_snapshot: dict | None = None
        self._last_tunnel_status_checked_at = 0.0
        self._latest_worker = None
        self._latest_info: dict | None = None
        self._upstream_unpinned_version: str | None = None
        self._versions_populated = False
        self._integrity_check_in_progress = False
        self._integrity_check_version: str | None = None
        self._integrity_check_result: bool | None = None
        self._integrity_check_worker = None
        self._pending_home_tunnel_action: str | None = None
        self._pending_home_tunnel_state: dict | None = None
        self._selected_release_asset: dict | None = None
        self._style_icon_color = "#dce8f4" if CONFIG.get("mode", "dark") == "dark" else "#334155"

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 7, 12, 8)
        root.setSpacing(7)

        header = QHBoxLayout()
        header.setSpacing(12)
        self.title_icon = QLabel()
        self.title_icon.setObjectName("bundlePageIcon")
        self.title_icon.setFixedSize(26, 26)
        self.title_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.title_icon)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel("System Tunnel · sing-box")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Install and manage the system-wide Tor tunnel engine.")
        subtitle.setObjectName("metadataLabel")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles, 1)

        self.btn_open_release = QPushButton("Official releases")
        self.btn_open_release.setObjectName("quietButton")
        self.btn_open_release.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_release.setIcon(qta.icon("fa6s.arrow-up-right-from-square"))
        self.btn_open_release.clicked.connect(self.open_release_page)
        header.addWidget(self.btn_open_release)
        root.addLayout(header)

        # The page title stays fixed; all release details and tunnel controls
        # live in a single scrollable body so short windows never clip cards.
        self.body_scroll = QScrollArea(self)
        self.body_scroll.setObjectName("systemTunnelBodyScroll")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_host = QWidget(self.body_scroll)
        self.body_host.setObjectName("systemTunnelBodyContent")
        self.body_host.setMinimumWidth(0)
        self.body_layout = QVBoxLayout(self.body_host)
        self.body_layout.setContentsMargins(0, 0, 2, 0)
        self.body_layout.setSpacing(7)
        self.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.body_scroll.setWidget(self.body_host)
        root.addWidget(self.body_scroll, 1)

        self.latest_label = QLabel(
            f"Latest verified stable release: v{SING_BOX_LATEST_VERSION}"
        )
        self.latest_label.setObjectName("tunnelLatestNotice")
        self.latest_label.setWordWrap(True)
        self.body_layout.addWidget(self.latest_label)

        content = QHBoxLayout()
        content.setSpacing(10)
        self._content_layout = content

        self.release_panel = QFrame(self)
        self.release_panel.setObjectName("contentCard")
        self.release_panel.setMinimumWidth(0)
        self.release_panel.setMaximumWidth(420)
        release_layout = QVBoxLayout(self.release_panel)
        release_layout.setContentsMargins(12, 10, 12, 10)
        release_layout.setSpacing(6)
        release_heading_row = QHBoxLayout()
        release_heading = QLabel("Available releases")
        release_heading.setObjectName("sectionTitle")
        release_heading_row.addWidget(release_heading, 1)
        self.btn_check_latest = QPushButton("Check latest")
        self.btn_check_latest.setObjectName("quietButton")
        self.btn_check_latest.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_latest.setToolTip("Check GitHub for the latest stable sing-box release.")
        self.btn_check_latest.setIcon(qta.icon("fa6s.rotate"))
        self.btn_check_latest.clicked.connect(self.check_latest_release)
        self.chk_use_system_proxy = QCheckBox("Use system proxy", self.release_panel)
        self.chk_use_system_proxy.setChecked(
            bool(CONFIG.get("tunnel_use_system_proxy", False))
        )
        self.chk_use_system_proxy.setToolTip(
            "Use the operating-system proxy only when Main Tor is disconnected. "
            "A READY Tor connection always remains the preferred route."
        )
        set_localized_text(self.chk_use_system_proxy, "Use system proxy")
        self.chk_use_system_proxy.toggled.connect(self._save_system_proxy_fallback)
        release_heading_row.addWidget(self.chk_use_system_proxy)
        release_heading_row.addWidget(self.btn_check_latest)
        release_layout.addLayout(release_heading_row)
        self.versions_list = QListWidget(self.release_panel)
        self.versions_list.setObjectName("releaseList")
        self.versions_list.setUniformItemSizes(True)
        self.versions_list.setMinimumWidth(0)
        self.versions_list.setMinimumHeight(155)
        self.versions_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.versions_list.currentItemChanged.connect(self._on_version_changed)
        release_layout.addWidget(self.versions_list, 1)
        content.addWidget(self.release_panel, 1)

        details_panel = QFrame(self)
        details_panel.setObjectName("contentCard")
        details_layout = QVBoxLayout(details_panel)
        details_layout.setContentsMargins(12, 10, 12, 10)
        details_layout.setSpacing(6)

        self.selected_title = QLabel("sing-box")
        self.selected_title.setObjectName("sectionTitle")
        details_layout.addWidget(self.selected_title)

        self.version_meta = QLabel("")
        self.version_meta.setObjectName("metadataLabel")
        details_layout.addWidget(self.version_meta)

        self.installed_state = QLabel("Checking engine installation…")
        self.installed_state.setObjectName("stateLabel")
        self.installed_state.setWordWrap(True)
        details_layout.addWidget(self.installed_state)

        self.description = QLabel(
            "The selected release is downloaded from the official SagerNet release and checked "
            "against a SHA-256 digest pinned in TorProxy. The privileged helper validates the same "
            "archive and executable before starting the TUN interface."
        )
        self.description.setObjectName("mutedText")
        self.description.setWordWrap(True)
        details_layout.addWidget(self.description)

        readiness_card = QFrame(details_panel)
        readiness_card.setObjectName("tunnelReadinessCard")
        readiness_layout = QVBoxLayout(readiness_card)
        readiness_layout.setContentsMargins(11, 8, 11, 8)
        readiness_layout.setSpacing(6)
        readiness_title = QLabel("STARTUP READINESS", readiness_card)
        readiness_title.setObjectName("readinessHeading")
        readiness_layout.addWidget(readiness_title)
        readiness_rows = QHBoxLayout()
        readiness_rows.setSpacing(12)
        self._readiness_rows = readiness_rows
        self.readiness_tor_value = QLabel("Checking…", readiness_card)
        self.readiness_engine_value = QLabel("Checking…", readiness_card)
        self.readiness_platform_value = QLabel(
            "Supported" if self._platform_supported else "Checking…",
            readiness_card,
        )
        for caption, value in (
            ("TOR CONNECTION", self.readiness_tor_value),
            ("ENGINE INTEGRITY", self.readiness_engine_value),
            ("PLATFORM", self.readiness_platform_value),
        ):
            column = QVBoxLayout()
            column.setSpacing(2)
            label = QLabel(caption, readiness_card)
            label.setObjectName("readinessLabel")
            value.setObjectName("readinessValue")
            column.addWidget(label)
            column.addWidget(value)
            readiness_rows.addLayout(column, 1)
        readiness_layout.addLayout(readiness_rows)
        details_layout.addWidget(readiness_card)

        route_card = QFrame(details_panel)
        route_card.setObjectName("infoCard")
        route_layout = QVBoxLayout(route_card)
        route_layout.setContentsMargins(12, 10, 12, 10)
        route_layout.setSpacing(4)
        route_title = QLabel("WHAT THE TUNNEL DOES")
        route_title.setObjectName("metadataLabel")
        route_body = QLabel(
            "TCP traffic is explicitly routed through Tor. Client DNS uses local FakeIP mapping, "
            "then Tor resolves the original hostname through SOCKS. UDP and unmatched traffic are blocked."
        )
        route_body.setWordWrap(True)
        route_body.setObjectName("mutedText")
        route_layout.addWidget(route_title)
        route_layout.addWidget(route_body)
        details_layout.addWidget(route_card)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self._action_buttons_layout = buttons
        self.btn_install = QPushButton("Install selected version")
        self.btn_install.setObjectName("primaryButton")
        self.btn_install.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_install.clicked.connect(self.install_selected)
        buttons.addWidget(self.btn_install)

        self.btn_start_stop = QPushButton("Start system tunnel")
        self.btn_start_stop.setObjectName("quietButton")
        self.btn_start_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_stop.clicked.connect(self.toggle_tunnel)
        buttons.addWidget(self.btn_start_stop)
        self._start_stop_spinner = ButtonIconSpinner(
            self.btn_start_stop, lambda: self._style_icon_color
        )

        self.btn_test_connection = QPushButton("Test traffic")
        self.btn_test_connection.setObjectName("quietButton")
        self.btn_test_connection.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_test_connection.setToolTip(
            "Test Tor SOCKS and active TUN traffic without restarting the tunnel or requesting Administrator approval."
        )
        self.btn_test_connection.clicked.connect(self.test_tunnel_traffic)
        self.btn_test_connection.setEnabled(False)
        buttons.addWidget(self.btn_test_connection)
        details_layout.addLayout(buttons)

        self.progress = QProgressBar(details_panel)
        self.progress.setObjectName("bundleProgress")
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        details_layout.addWidget(self.progress)

        self.status = QLabel("Select a verified version to install or manage the tunnel.")
        self.status.setObjectName("statusMessage")
        self.status.setWordWrap(True)
        details_layout.addWidget(self.status)
        details_layout.addStretch(1)

        details_panel.setMinimumWidth(0)
        details_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        content.addWidget(details_panel, 2)
        self.body_layout.addLayout(content, 1)

        self.progress_changed.connect(self._on_progress)
        self._apply_local_styles(CONFIG.get("mode", "dark"))
        self._apply_responsive_layout()
        self._state_refresh_timer = QTimer(self)
        self._state_refresh_timer.setInterval(2500)
        self._state_refresh_timer.timeout.connect(self._refresh_state)

    @staticmethod
    def _apply_compact_button_label(button: QPushButton, compact: bool) -> None:
        current_text = button.text()
        if current_text:
            button.setProperty("responsiveFullText", current_text)
        full_text = button.property("responsiveFullText")
        if not button.accessibleName():
            button.setAccessibleName(str(full_text or ""))
        if not button.toolTip() and full_text:
            button.setToolTip(str(full_text))
        button.setText("" if compact else str(full_text or ""))

    @staticmethod
    def _apply_compact_checkbox_label(checkbox: QCheckBox, compact: bool) -> None:
        current_text = checkbox.text()
        if current_text:
            checkbox.setProperty("responsiveFullText", current_text)
        full_text = checkbox.property("responsiveFullText")
        if not checkbox.accessibleName():
            checkbox.setAccessibleName(str(full_text or ""))
        checkbox.setText("" if compact else str(full_text or ""))

    def _apply_responsive_layout(self) -> None:
        """Stack tunnel cards and compact actions before labels or icons clip."""
        width = max(0, self.width())
        stacked = width < 820
        compact = width < 720
        very_compact = width < 580

        self._content_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if stacked
            else QBoxLayout.Direction.LeftToRight
        )
        self.release_panel.setMaximumWidth(16777215 if stacked else 420)
        self._readiness_rows.setDirection(
            QBoxLayout.Direction.TopToBottom if very_compact
            else QBoxLayout.Direction.LeftToRight
        )
        self._action_buttons_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if very_compact
            else QBoxLayout.Direction.LeftToRight
        )

        for button in (
            self.btn_open_release,
            self.btn_check_latest,
            self.btn_install,
            self.btn_start_stop,
            self.btn_test_connection,
        ):
            self._apply_compact_button_label(button, compact)
        self._apply_compact_checkbox_label(self.chk_use_system_proxy, compact)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_responsive_layout()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._state_refresh_timer.isActive():
            self._state_refresh_timer.start()
        if not self._versions_populated:
            QTimer.singleShot(0, self._populate_versions_when_visible)
        else:
            self._refresh_state()

    def hideEvent(self, event) -> None:
        self._state_refresh_timer.stop()
        super().hideEvent(event)

    def _populate_versions_when_visible(self) -> None:
        if not self.isVisible() or self._versions_populated:
            return
        self._versions_populated = True
        self._populate_versions()

    def _populate_versions(self, *, status_override: dict | None = None) -> None:
        if self.manager is None:
            set_localized_text(self.status, "The system tunnel manager is unavailable.")
            return
        installed = self.manager.installed_version
        installed_asset = getattr(self.manager, "installed_release_asset", None)
        pinned_versions = self.manager.supported_versions()
        selected_version = installed or SING_BOX_LATEST_VERSION

        self.versions_list.blockSignals(True)
        self.versions_list.clear()
        # Keep an already-installed newer release visible after restart, even if
        # this TorProxy build does not have its digest in the pinned release table.
        if installed and installed not in pinned_versions and isinstance(installed_asset, dict):
            item = QListWidgetItem(f"v{installed}   ·   Installed · upstream release")
            item.setData(Qt.ItemDataRole.UserRole, installed)
            item.setData(Qt.ItemDataRole.UserRole + 1, "upstream-installed")
            item.setData(Qt.ItemDataRole.UserRole + 2, installed_asset)
            item.setToolTip(
                "Installed from the official GitHub release after explicit risk confirmation. "
                "The saved asset and archive verification metadata are retained locally."
            )
            self.versions_list.addItem(item)
            self.versions_list.setCurrentItem(item)

        for version in pinned_versions:
            metadata = self.manager.release_metadata(version)
            published = self._format_date(metadata.get("published_at", ""))
            suffix = []
            if version == SING_BOX_LATEST_VERSION:
                suffix.append("Latest stable")
            if version == installed:
                suffix.append("Installed")
            label = f"v{version}"
            if suffix:
                label += "   ·   " + " · ".join(suffix)
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, version)
            item.setToolTip(f"sing-box {version}\nReleased {published}\nTorProxy-pinned SHA-256")
            self.versions_list.addItem(item)
            if version == selected_version and not (
                installed and installed not in pinned_versions and isinstance(installed_asset, dict)
            ):
                self.versions_list.setCurrentItem(item)

        self.versions_list.blockSignals(False)
        if self.versions_list.currentItem() is None and self.versions_list.count():
            self.versions_list.setCurrentRow(0)
        self._on_version_changed(
            self.versions_list.currentItem(),
            None,
            status_override=status_override,
        )

    @staticmethod
    def _format_date(value: str) -> str:
        if not value:
            return "Release date unavailable"
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc).strftime("%d %b %Y")
        except (TypeError, ValueError):
            return str(value)

    def _selected_version(self) -> str:
        item = self.versions_list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else SING_BOX_LATEST_VERSION

    def _on_version_changed(
        self,
        current,
        _previous,
        *,
        status_override: dict | None = None,
    ) -> None:
        if self.manager is None or current is None or self._busy:
            return
        version = str(current.data(Qt.ItemDataRole.UserRole) or "")
        release_asset = current.data(Qt.ItemDataRole.UserRole + 2)
        release_kind = current.data(Qt.ItemDataRole.UserRole + 1)
        try:
            if (
                isinstance(release_asset, dict)
                and release_kind in {"upstream-unpinned", "upstream-installed"}
            ):
                # Selecting a row only prepares the metadata; execution still
                # requires a separate, explicit risk confirmation in Install.
                self.manager.select_version(
                    version, release_asset=release_asset, allow_unpinned=True
                )
                self._selected_release_asset = dict(release_asset)
            else:
                self.manager.select_version(version)
                self._selected_release_asset = None
        except SystemTunnelError as exc:
            set_localized_text(self.status, str(exc))
            return

        if version in self.manager.supported_versions():
            metadata = self.manager.release_metadata(version)
        else:
            metadata = release_asset if isinstance(release_asset, dict) else {}
        self.selected_title.setText(f"sing-box v{version}")
        try:
            asset = self.manager.platform_asset
            platform_name = "Windows x64" if asset["archive"] == "zip" else "Linux x64"
            size = int(asset.get("size") or 0)
            if not size:
                platform_key = "Windows" if platform_name.startswith("Windows") else "Linux"
                size = int(metadata.get("asset_sizes", {}).get(platform_key, 0))
            trust = (
                "GitHub API SHA-256" if asset.get("sha256")
                else "HTTPS only · no publisher digest"
            ) if version not in self.manager.supported_versions() else "TorProxy-pinned SHA-256"
            set_localized_text(self.version_meta, 
                f"{self._format_date(metadata.get('published_at', ''))}  ·  {platform_name}  ·  "
                f"{size / (1024 * 1024):.1f} MiB  ·  {trust}"
            )
            self._platform_supported = True
        except SystemTunnelError as exc:
            set_localized_text(self.version_meta, str(exc))
            self._platform_supported = False
        self._refresh_state(status_override=status_override)

    def _set_readiness_value(self, label: QLabel, value: str, state: str = "pending") -> None:
        set_localized_text(label, value)
        label.setProperty("readinessState", state)
        label.style().unpolish(label)
        label.style().polish(label)

    def _refresh_state(self, status_override: dict | None = None) -> None:
        proxy_busy = bool(
            self.proxy
            and (
                getattr(self.proxy, "_system_tunnel_busy", False)
                or getattr(self.proxy, "_stopping", False)
                or getattr(self.proxy, "_connect_operation_busy", False)
            )
        )
        tor_ready = bool(
            self.proxy and self.proxy.running and self.proxy.connected and not proxy_busy
        )
        tor_text = "Connected and verified" if tor_ready else (
            "TorProxy is busy" if proxy_busy else "Waiting for Tor"
        )
        self._set_readiness_value(
            self.readiness_tor_value, tor_text, "ready" if tor_ready else "pending"
        )
        self._set_readiness_value(
            self.readiness_platform_value,
            "Supported" if self._platform_supported else "Unsupported",
            "ready" if self._platform_supported else "failed",
        )
        if self.manager is None:
            self._set_readiness_value(
                self.readiness_engine_value, "Tunnel manager unavailable", "failed"
            )
            self._start_stop_spinner.stop()
            self._apply_responsive_layout()
            return

        if self._busy and self._operation in {"start", "stop"}:
            starting = self._operation == "start"
            engine_text = "Starting system tunnel…" if starting else "Stopping system tunnel…"
            detail_text = (
                "Requesting permission and creating the TUN interface…"
                if starting
                else "Stopping sing-box and verifying route cleanup…"
            )
            self._set_readiness_value(self.readiness_engine_value, engine_text, "pending")
            set_localized_text(self.installed_state, detail_text)
            set_localized_text(
                self.btn_start_stop,
                "Starting system tunnel…" if starting else "Stopping and cleaning routes…",
            )
            self.btn_start_stop.setEnabled(False)
            self.btn_install.setEnabled(False)
            self.btn_test_connection.setEnabled(False)
            self.versions_list.setEnabled(False)
            self._start_stop_spinner.start()
            self._apply_responsive_layout()
            return

        try:
            status = (
                dict(status_override)
                if isinstance(status_override, dict)
                else self.manager.status()
            )
            installed_version = self.manager.installed_version
        except Exception as exc:
            logger.debug("Could not refresh system tunnel state: %s", exc)
            status_snapshot = {
                "active": False,
                "verified": False,
                "detail": str(exc or "Could not verify the system tunnel state."),
            }
            self._last_tunnel_status_snapshot = status_snapshot
            self._last_tunnel_status_checked_at = time.monotonic()
            if self.proxy is not None:
                self.proxy._system_tunnel_home_snapshot = {
                    "checked": True,
                    "installed_version": None,
                    "status": status_snapshot,
                }
                self.proxy._system_tunnel_status_checked_at = self._last_tunnel_status_checked_at
            self._start_stop_spinner.stop()
            set_localized_text(self.installed_state, "Tunnel state is unavailable · inspect the event log")
            set_localized_text(self.btn_start_stop, "Status unavailable")
            self.btn_start_stop.setEnabled(False)
            self.btn_test_connection.setEnabled(False)
            self.btn_start_stop.setIcon(qta.icon("fa6s.triangle-exclamation"))
            self._apply_responsive_layout()
            return

        self._last_tunnel_status_snapshot = dict(status)
        self._last_tunnel_status_checked_at = time.monotonic()
        if self.proxy is not None:
            self.proxy._system_tunnel_home_snapshot = {
                "checked": True,
                "installed_version": installed_version,
                "status": dict(status),
            }
            self.proxy._system_tunnel_status_checked_at = self._last_tunnel_status_checked_at

        selected_version = self._selected_version()
        if self._integrity_check_version != selected_version:
            self._integrity_check_version = selected_version
            self._integrity_check_result = None
        if self._integrity_check_result is None:
            self._set_readiness_value(self.readiness_engine_value, "Checking integrity…", "pending")
        elif self._integrity_check_result:
            self._set_readiness_value(self.readiness_engine_value, "Verified", "ready")
        else:
            self._set_readiness_value(self.readiness_engine_value, "Not installed or not verified", "failed")
        if self._integrity_check_result is None:
            set_localized_text(self.installed_state, "Verifying the local sing-box archive and engine files…")
            self.btn_install.setEnabled(False)
            self.btn_start_stop.setEnabled(False)
            self.btn_test_connection.setEnabled(False)
            self.versions_list.setEnabled(False)
            if not self._integrity_check_in_progress:
                self._integrity_check_in_progress = True
                self._integrity_check_worker = Worker(self.manager.is_installed)
                self._integrity_check_worker.signals.finished.connect(
                    self._on_integrity_check_finished
                )
                self._integrity_check_worker.signals.error.connect(
                    self._on_integrity_check_failed
                )
                self._pool.start(self._integrity_check_worker)
            self._apply_responsive_layout()
            return
        selected_installed = bool(self._integrity_check_result)

        if status.get("active"):
            set_localized_text(self.installed_state, 
                f"Tunnel active · sing-box v{installed_version or selected_version} · {status.get('detail', '')}"
            )
        elif not status.get("verified", True):
            set_localized_text(self.installed_state, 
                f"Tunnel state needs reconciliation · {status.get('detail', '')}"
            )
        elif selected_installed:
            set_localized_text(self.installed_state, 
                f"Installed and verified · sing-box v{selected_version}"
            )
        elif installed_version:
            set_localized_text(self.installed_state, 
                f"Installed v{installed_version} · v{selected_version} is selected and ready to install"
            )
        else:
            set_localized_text(self.installed_state, "Not installed · Download the selected engine to enable the tunnel.")

        self.versions_list.setEnabled(
            not self._busy and not proxy_busy and not status.get("active")
        )
        self.btn_test_connection.setEnabled(
            not self._busy and not proxy_busy and bool(status.get("active")) and tor_ready
        )
        self.btn_install.setEnabled(
            self._platform_supported and not self._busy and not proxy_busy
            and not status.get("active") and not selected_installed
        )
        set_localized_text(self.btn_install, 
            "Update selected version" if installed_version and selected_version != installed_version
            else "Install selected version"
        )

        if status.get("active") or not status.get("verified", True):
            set_localized_text(self.btn_start_stop, "Stop / reconcile tunnel")
            self.btn_start_stop.setEnabled(not self._busy and not proxy_busy)
        elif not self._platform_supported:
            set_localized_text(self.btn_start_stop, "Unsupported platform")
            self.btn_start_stop.setEnabled(False)
        elif not selected_installed:
            set_localized_text(self.btn_start_stop, "Install engine first")
            self.btn_start_stop.setEnabled(False)
        elif proxy_busy:
            set_localized_text(self.btn_start_stop, "TorProxy is busy")
            self.btn_start_stop.setEnabled(False)
        elif not tor_ready:
            set_localized_text(self.btn_start_stop, "Waiting for Tor")
            self.btn_start_stop.setEnabled(False)
        else:
            set_localized_text(self.btn_start_stop, "Start system tunnel")
            self.btn_start_stop.setEnabled(not self._busy and not proxy_busy)

        if status.get("active"):
            action_icon = "fa6s.stop"
        elif not status.get("verified", True):
            action_icon = "fa6s.arrows-rotate"
        else:
            action_icon = "fa6s.play"
        self._start_stop_spinner.stop()
        self.btn_start_stop.setIcon(qta.icon(action_icon, color=self._style_icon_color))
        self.btn_test_connection.setIcon(qta.icon("fa6s.flask", color=self._style_icon_color))
        self._apply_responsive_layout()

    def _on_integrity_check_finished(self, result: str) -> None:
        self._integrity_check_in_progress = False
        self._integrity_check_worker = None
        self._integrity_check_result = str(result).strip().lower() == "true"
        self._resume_pending_home_tunnel_action()
        if self.isVisible():
            self._refresh_state()

    def _on_integrity_check_failed(self, error: str) -> None:
        self._integrity_check_in_progress = False
        self._integrity_check_worker = None
        self._integrity_check_result = False
        set_localized_text(self.status, f"Could not verify the local sing-box installation: {error}")
        logger.warning("Background sing-box integrity check failed: %s", error)
        self._resume_pending_home_tunnel_action(error=str(error))
        if self.isVisible():
            self._refresh_state()

    def _resume_pending_home_tunnel_action(self, *, error: str = "") -> None:
        """Continue a first-click Home Start after engine integrity is known."""
        action = self._pending_home_tunnel_action
        if action is None:
            return

        state = self._pending_home_tunnel_state or self._cached_tunnel_status() or {}
        self._pending_home_tunnel_action = None
        self._pending_home_tunnel_state = None

        if self.proxy is not None:
            self.proxy._home_tunnel_preparing = False

        if error or self._integrity_check_result is not True:
            detail = (
                f"sing-box integrity verification failed: {error}"
                if error
                else "The installed sing-box engine is missing or failed integrity verification."
            )
            set_localized_text(self.status, detail)
            if self.proxy is not None:
                self.proxy._home_tunnel_action_error = (
                    f"{detail} Open Updates → Tunnel to inspect or reinstall the engine."
                )
                self.proxy._update_tunnel_hint()
            return

        if self.proxy is not None:
            self.proxy._home_tunnel_action_error = ""
        QTimer.singleShot(
            0,
            lambda selected_state=dict(state), selected_action=action:
                self._begin_tunnel_toggle(
                    selected_state,
                    requested_action=selected_action,
                ),
        )

    def _save_system_proxy_fallback(self, enabled: bool) -> None:
        """Persist the sing-box updater fallback without changing Tor's own preference."""
        try:
            CONFIG["tunnel_use_system_proxy"] = bool(enabled)
        except Exception as exc:
            logger.exception("Could not persist the sing-box system-proxy fallback preference.")
            self.chk_use_system_proxy.blockSignals(True)
            self.chk_use_system_proxy.setChecked(
                bool(CONFIG.get("tunnel_use_system_proxy", False))
            )
            self.chk_use_system_proxy.blockSignals(False)
            QMessageBox.warning(
                self, "Could not save preference",
                "The system-proxy fallback setting could not be saved: {}".format(exc),
            )

    def _resolve_network_route(self, purpose: str) -> tuple[str | None, bool] | None:
        """Prefer the ready Tor SOCKS listener; direct bootstrap always needs consent."""
        tor = getattr(self.proxy, "tor", None)
        state = str(getattr(tor, "state", "STOPPED") or "STOPPED").upper()
        state = state.split(".")[-1]
        if state == "READY":
            try:
                port = int(getattr(tor, "socks_port"))
                return tor_socks_proxy_url("127.0.0.1", port), False
            except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
                QMessageBox.warning(
                    self, "Tor proxy unavailable",
                    f"Tor reports READY, but its SOCKS endpoint could not be validated: {exc}",
                )
                return None
        if state in {"STARTING", "BOOTSTRAPPING", "STOPPING"}:
            QMessageBox.information(
                self, "Tor is still connecting",
                f"{purpose} was not started. Wait until Tor reaches READY.",
            )
            return None
        if self.chk_use_system_proxy.isChecked():
            return None, False
        reply = QMessageBox.question(
            self,
            "Allow direct bootstrap connection?",
            (
                f"Tor is not connected. {purpose} needs to contact the official SagerNet release service. "
                "Allow this download to connect directly, outside Tor? Your network provider may see "
                "the destination and traffic metadata. TorProxy will not fall back to a direct route "
                "if a Tor-routed download fails."
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return (None, True) if reply == QMessageBox.StandardButton.Yes else None

    def install_selected(self) -> None:
        if self._busy or self.manager is None:
            return
        version = self._selected_version()
        item = self.versions_list.currentItem()
        release_asset = item.data(Qt.ItemDataRole.UserRole + 2) if item is not None else None
        upstream_unpinned = (
            version not in self.manager.supported_versions()
            and isinstance(release_asset, dict)
        )
        if upstream_unpinned:
            digest = str(release_asset.get("sha256") or "")
            digest_note = (
                f"GitHub Releases API SHA-256: {digest}"
                if digest else
                "GitHub did not publish a SHA-256 digest for this asset. TorProxy can verify the HTTPS transfer, "
                "safe archive structure and local file hash, but cannot independently authenticate the publisher."
            )
            reply = QMessageBox.warning(
                self,
                "Install newer upstream sing-box release?",
                (
                    f"v{version} is newer than the releases pinned in this TorProxy build.\n\n"
                    "The exact platform archive will be downloaded from the official "
                    "github.com/SagerNet/sing-box release.\n\n"
                    f"{digest_note}\n\n"
                    "This release has not been independently reviewed or pinned by TorProxy. "
                    "A GitHub API digest is served by the same release service and is not an independent "
                    "publisher signature. Installing this version is your choice and risk. Continue?"
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            try:
                self.manager.select_version(
                    version, release_asset=release_asset, allow_unpinned=True
                )
            except SystemTunnelError as exc:
                QMessageBox.warning(self, "Tunnel engine", str(exc))
                return
        else:
            try:
                self.manager.select_version(version)
            except SystemTunnelError as exc:
                QMessageBox.warning(self, "Tunnel engine", str(exc))
                return

        route = self._resolve_network_route("sing-box tunnel-engine download")
        if route is None:
            return
        proxy_url, allow_direct = route
        use_system_proxy = proxy_url is None and not allow_direct
        progress_callback = lambda stage, current, total, message: self.progress_changed.emit(
            stage, current, total, message
        )
        self._run_operation(
            "install",
            self.manager.install_engine,
            version,
            progress_callback,
            proxy_url=proxy_url,
            allow_direct=allow_direct,
            use_system_proxy=use_system_proxy,
            release_asset=release_asset if upstream_unpinned else None,
            allow_unpinned=upstream_unpinned,
        )

    def _cached_tunnel_status(self) -> dict | None:
        """Return the freshest already-collected status without blocking the GUI thread."""
        page_status = self._last_tunnel_status_snapshot
        page_checked_at = float(self._last_tunnel_status_checked_at or 0.0)
        if self.proxy is not None:
            home_snapshot = getattr(self.proxy, "_system_tunnel_home_snapshot", {})
            home_status = home_snapshot.get("status") if isinstance(home_snapshot, dict) else None
            home_checked_at = float(
                getattr(self.proxy, "_system_tunnel_status_checked_at", 0.0) or 0.0
            )
            if (
                isinstance(home_status, dict)
                and home_snapshot.get("checked")
                and home_checked_at >= page_checked_at
            ):
                return dict(home_status)
        return dict(page_status) if isinstance(page_status, dict) else None

    def toggle_tunnel_from_home(self, requested_action: str | None = None) -> None:
        """Run the Home action using cached status; initialize only what Start needs."""
        if self._busy or self.manager is None or self.proxy is None:
            if self.proxy is not None:
                self.proxy._home_tunnel_preparing = False
                self.proxy._update_tunnel_hint()
            return
        state = self._cached_tunnel_status()
        if state is None:
            set_localized_text(self.status, "Checking the current system tunnel state…")
            self.proxy._refresh_system_tunnel_status_async()
            self.proxy._home_tunnel_preparing = False
            self.proxy._update_tunnel_hint()
            return

        action = str(requested_action or "").strip().lower()
        if action not in {"start", "stop", "reconcile"}:
            action = (
                "stop" if state.get("active")
                else "reconcile" if not state.get("verified", True)
                else "start"
            )

        if action == "start":
            # The page may have been constructed invisibly for this Home action.
            # Populate its release model now, but keep the main window on Home.
            if not self._versions_populated:
                self._versions_populated = True
                self._populate_versions(status_override=state)

            if self._integrity_check_result is None:
                self._pending_home_tunnel_action = "start"
                self._pending_home_tunnel_state = dict(state)
                self.proxy._home_tunnel_preparing = True
                self.proxy._home_tunnel_action_error = ""
                self.proxy._update_tunnel_hint()
                if not self._integrity_check_in_progress:
                    self._refresh_state(status_override=state)
                return

            if self._integrity_check_result is not True:
                self.proxy._home_tunnel_preparing = False
                self.proxy._home_tunnel_action_error = (
                    "The installed sing-box engine is missing or failed integrity verification. "
                    "Open Updates → Tunnel to inspect or reinstall it."
                )
                set_localized_text(self.status, self.proxy._home_tunnel_action_error)
                self.proxy._update_tunnel_hint()
                return

        if not state.get("active") and state.get("verified", True):
            installed_version = self.manager.installed_version
            if installed_version:
                for index in range(self.versions_list.count()):
                    item = self.versions_list.item(index)
                    if str(item.data(Qt.ItemDataRole.UserRole)) == installed_version:
                        self.versions_list.setCurrentItem(item)
                        break
        self.proxy._home_tunnel_preparing = False
        self._begin_tunnel_toggle(state, requested_action=action)

    def toggle_tunnel(self) -> None:
        if self._busy or self.manager is None or self.proxy is None:
            return
        state = self._cached_tunnel_status()
        if state is None:
            # The normal page lifecycle populates this cache before enabling the
            # button. Keep a safe fallback for callers that invoke the slot early.
            self._refresh_state()
            state = self._cached_tunnel_status()
        if state is None:
            set_localized_text(self.status, "Tunnel status is not available yet. Try again after the status check.")
            return
        self._begin_tunnel_toggle(state)

    def _begin_tunnel_toggle(
        self,
        state: dict,
        *,
        requested_action: str | None = None,
    ) -> None:
        """Validate prerequisites and dispatch exactly one tunnel transition."""
        if self._busy or self.manager is None or self.proxy is None:
            return
        if (
            getattr(self.proxy, "_system_tunnel_busy", False)
            or getattr(self.proxy, "_stopping", False)
            or getattr(self.proxy, "_connect_operation_busy", False)
        ):
            set_localized_text(self.status, "Wait for the current Tor or tunnel recovery operation to finish.")
            return
        action = str(requested_action or "").strip().lower()
        if action not in {"start", "stop", "reconcile"}:
            action = (
                "stop" if state.get("active")
                else "reconcile" if not state.get("verified", True)
                else "start"
            )

        if action in {"stop", "reconcile"}:
            self._run_operation("stop", self.manager.stop)
            return
        if self._integrity_check_result is not True:
            QMessageBox.information(
                self, "Tunnel engine not verified",
                "Wait for the background integrity check to finish, then try again.",
            )
            return
        if not self.proxy.running or not self.proxy.connected:
            QMessageBox.information(
                self, "Tor is not ready",
                "Connect to Tor and wait for the verified SOCKS and ControlPort state before starting the system tunnel.",
            )
            return
        tor = getattr(self.proxy, "tor", None)
        if tor is None:
            QMessageBox.warning(
                self, "Tor executable unavailable",
                "The Tor runtime is not initialized. Reconnect to Tor and try again.",
            )
            return
        self._run_operation(
            "start",
            self._start_tunnel_worker,
            int(tor.socks_port),
        )

    def _start_tunnel_worker(self, socks_port: int) -> str:
        """Resolve the Tor executables and start the TUN away from the GUI thread."""
        tor = getattr(self.proxy, "tor", None)
        if tor is None or not tor.update_path(CONFIG.get("tor_path")) or not tor.tor_path:
            raise SystemTunnelError(
                "A compatible Tor Expert Bundle executable could not be resolved."
            )
        executables = [path for path in (tor.tor_path, tor.lyrebird_path) if path]
        return self.manager.start(
            int(socks_port),
            tor_executables=executables,
        )

    def test_tunnel_traffic(self) -> None:
        """Run the optional connectivity diagnostic without changing privileged state."""
        if self._busy or self.manager is None or self.proxy is None:
            return
        state = self.manager.status()
        if not state.get("active") or not state.get("verified"):
            QMessageBox.information(
                self, "Tunnel is not active",
                "Start the system tunnel before testing its traffic.",
            )
            return
        tor = getattr(self.proxy, "tor", None)
        if not (self.proxy.running and self.proxy.connected and tor is not None):
            QMessageBox.information(
                self, "Tor is not ready",
                "Reconnect to Tor before testing tunnel traffic.",
            )
            return
        self._run_operation(
            "test",
            self.manager.test_connection,
            int(tor.socks_port),
        )

    def _run_operation(self, operation: str, method, *args, **kwargs) -> None:
        # The guard lives here as well as in the button slots: no second worker
        # can race the first one, even when another caller triggers the action.
        if self._busy or self._worker is not None:
            return
        self._busy = True
        self.chk_use_system_proxy.setEnabled(False)
        self._operation = operation
        is_tunnel_transition = operation in {"start", "stop"}
        if self.proxy is not None and is_tunnel_transition:
            self.proxy._home_tunnel_preparing = False
            self.proxy._home_tunnel_action_error = ""
            # This is the single source of truth for the transition direction
            # shown by Home and the Tunnel page until the operation completes.
            self.proxy._system_tunnel_transition = operation
            # Invalidate any Home status read that started before this action.
            # Its late result must not overwrite the state confirmed by Start/Stop.
            self.proxy._system_tunnel_status_generation = (
                int(getattr(self.proxy, "_system_tunnel_status_generation", 0) or 0) + 1
            )
            self.proxy._system_tunnel_busy = True
        self.progress.show()
        self.progress.setRange(0, 0)
        self.progress.setFormat("Working…")
        operation_messages = {
            "install": "Downloading and verifying the selected sing-box release…",
            "start": "Requesting permission and creating the TUN interface…",
            "stop": "Stopping sing-box and verifying route cleanup…",
            "test": "Testing Tor SOCKS and traffic through the active TUN…",
        }
        set_localized_text(self.status, operation_messages.get(operation, "Working…"))

        if is_tunnel_transition:
            action_text = "Starting system tunnel…" if operation == "start" else "Stopping and cleaning routes…"
            set_localized_text(self.btn_start_stop, action_text)
            self._apply_responsive_layout()
            self.btn_start_stop.setEnabled(False)
            self.btn_install.setEnabled(False)
            self.btn_test_connection.setEnabled(False)
            self.versions_list.setEnabled(False)
            self._start_stop_spinner.start()
            if self.proxy is not None:
                self.proxy._update_tunnel_hint()
        else:
            self._refresh_state()

        worker = Worker(method, *args, **kwargs)
        worker.signals.finished.connect(self._on_operation_finished)
        worker.signals.cancelled.connect(self._on_operation_cancelled)
        worker.signals.error.connect(self._on_operation_failed)
        self._worker = worker
        self._pool.start(worker)

    def _on_progress(self, stage: str, current: int, total: int, message: str) -> None:
        if not self._busy or self._operation != "install":
            return
        set_localized_text(self.status, message)
        if total > 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(min(100, int(current * 100 / total)))
            self.progress.setFormat(f"{self.progress.value()}%")
        else:
            self.progress.setRange(0, 0)

    def _on_operation_finished(self, result) -> None:
        operation = self._operation
        if operation == "install":
            self._integrity_check_version = None
            self._integrity_check_result = None
        message = str(result or "Operation completed.")
        confirmed_status = None
        if operation == "start":
            confirmed_status = {
                "active": True,
                "verified": True,
                "detail": message,
            }
        elif operation == "stop":
            confirmed_status = {
                "active": False,
                "verified": True,
                "detail": message,
            }
        self._finish_operation(status_override=confirmed_status)
        if operation == "check-latest":
            self._apply_latest_result(result)
            return
        set_localized_text(self.status, message)
        if self.proxy is not None:
            self.proxy.logs_widget.update_log(f"System tunnel {operation}: {message}", level="success")
        if operation == "install":
            self._populate_versions()

    def _on_operation_cancelled(self, reason: str) -> None:
        """Restore the live tunnel state without presenting a declined UAC prompt as an error."""
        operation = self._operation
        if operation == "install":
            self._integrity_check_version = None
            self._integrity_check_result = None
        self._finish_operation()
        messages = {
            "start": "Start cancelled · administrator approval was not granted; the tunnel was not started.",
            "stop": "Stop cancelled · administrator approval was not granted; the tunnel state was left unchanged.",
            "test": "Traffic test cancelled.",
            "install": "Installation cancelled.",
        }
        message = messages.get(operation, f"{operation.title()} cancelled.")
        set_localized_text(self.status, message)
        if self.proxy is not None:
            self.proxy.logs_widget.update_log(
                f"System tunnel {operation} cancelled: {reason}",
                level="info",
            )
        if operation == "install":
            self._populate_versions()

    def _on_operation_failed(self, error: str) -> None:
        operation = self._operation
        if operation == "install":
            self._integrity_check_version = None
            self._integrity_check_result = None
        self._finish_operation()
        detail = str(error or "Unknown system tunnel error.")
        set_localized_text(self.status, f"{operation.title()} failed: {detail}")
        if self.proxy is not None:
            self.proxy.logs_widget.update_log(f"System tunnel {operation} failed: {detail}", level="error")
        if operation == "install":
            self._populate_versions()
        from ui_.window.feedback import notify_if_page_inactive

        notify_if_page_inactive(
            self,
            self._parent,
            "System Tunnel operation failed",
            f"{operation.title()} failed. Reopen System Tunnel to review the details and retry.",
            "warning",
        )

    def _finish_operation(self, status_override: dict | None = None) -> None:
        self._busy = False
        self.chk_use_system_proxy.setEnabled(self._latest_worker is None)
        self._operation = ""
        self._worker = None
        self._start_stop_spinner.stop()
        if self.proxy is not None:
            self.proxy._system_tunnel_busy = False
            self.proxy._system_tunnel_transition = ""
        self.progress.hide()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        # Re-read once after the operation has returned. This refreshed snapshot
        # is also published to Home before its action is re-enabled.
        self._refresh_state(status_override=status_override)
        if self.proxy is not None:
            self.proxy._update_tunnel_hint()

    def check_latest_release(self) -> None:
        if self._busy or self._latest_worker is not None or self.manager is None:
            return
        route = self._resolve_network_route("sing-box latest-release check")
        if route is None:
            return
        proxy_url, allow_direct = route
        use_system_proxy = proxy_url is None and not allow_direct
        self.btn_check_latest.setEnabled(False)
        self.chk_use_system_proxy.setEnabled(False)
        set_localized_text(self.latest_label, "Checking the official sing-box stable release…")
        worker = Worker(
            self.manager.check_latest_release,
            proxy_url,
            allow_direct=allow_direct,
            use_system_proxy=use_system_proxy,
        )
        worker.signals.finished.connect(self._on_latest_check_finished)
        worker.signals.error.connect(self._on_latest_check_failed)
        self._latest_worker = worker
        self._pool.start(worker)

    def _on_latest_check_finished(self, result) -> None:
        self._latest_worker = None
        self.btn_check_latest.setEnabled(True)
        self.chk_use_system_proxy.setEnabled(not self._busy)
        self._apply_latest_result(result)

    def _on_latest_check_failed(self, error: str) -> None:
        self._latest_worker = None
        self.btn_check_latest.setEnabled(True)
        self.chk_use_system_proxy.setEnabled(not self._busy)
        set_localized_text(self.latest_label, 
            "Could not refresh the upstream release information. Installed and pinned versions remain available."
        )
        set_localized_text(self.status, str(error))

    def _apply_latest_result(self, result) -> None:
        # Worker normalizes its result signal to text; decode the literal safely.
        if isinstance(result, str):
            try:
                result = ast.literal_eval(result)
            except (ValueError, SyntaxError):
                result = None
        if not isinstance(result, dict):
            set_localized_text(self.latest_label, "The upstream release response was not valid.")
            return
        latest = str(result.get("version", "unknown"))
        published = self._format_date(str(result.get("published_at", "")))
        platform_asset = result.get("platform_asset")
        if self._upstream_unpinned_version:
            for index in range(self.versions_list.count() - 1, -1, -1):
                item = self.versions_list.item(index)
                if item.data(Qt.ItemDataRole.UserRole + 1) == "upstream-unpinned":
                    self.versions_list.takeItem(index)
            self._upstream_unpinned_version = None

        if result.get("supported"):
            message = f"Latest upstream stable: v{latest} · TorProxy-pinned and selectable"
        elif isinstance(platform_asset, dict):
            self._upstream_unpinned_version = latest
            digest = str(platform_asset.get("sha256") or "")
            digest_label = "GitHub API SHA-256 available" if digest else "HTTPS only · no API digest"
            item = QListWidgetItem(f"v{latest}   ·   New upstream · {digest_label}")
            item.setData(Qt.ItemDataRole.UserRole, latest)
            item.setData(Qt.ItemDataRole.UserRole + 1, "upstream-unpinned")
            item.setData(Qt.ItemDataRole.UserRole + 2, platform_asset)
            item.setToolTip(
                "This is the exact current-platform asset from the official SagerNet GitHub release. "
                "Select it and choose Install to review and accept the risk warning before downloading."
            )
            self.versions_list.insertItem(0, item)
            message = (
                f"New upstream stable v{latest} found ({published}). It can be installed after you "
                "review the warning and explicitly accept the risk. No TorProxy update is required."
            )
        else:
            message = (
                f"New upstream stable v{latest} found ({published}), but GitHub does not publish a "
                "matching Windows/Linux x64 asset for this device."
            )
        set_localized_text(self.latest_label, message)
        self._latest_info = result

    def open_release_page(self) -> None:
        QDesktopServices.openUrl(QUrl("https://github.com/SagerNet/sing-box/releases"))

    def _apply_local_styles(self, mode: str = "dark") -> None:
        """Use the compact surfaces and visual language of the Tor bundle manager."""
        p = desktop_palette(mode)
        accent, border, surface, field = p.accent, p.border, p.surface, p.field
        text, muted, icon_color = p.text, p.muted, p.text
        self._style_icon_color = icon_color
        self.setStyleSheet(f"""
            QLabel#pageTitle {{ color: {text}; font-size: 20px; font-weight: 750; background: transparent; }}
            QLabel#bundlePageIcon {{ background: transparent; border: none; }}
            QLabel#sectionTitle {{ color: {text}; font-size: 13px; font-weight: 700; background: transparent; }}
            QLabel#readinessHeading {{ color: {muted}; font-size: 9px; font-weight: 850; letter-spacing: 0.7px; }}
            QLabel#readinessLabel {{ color: {muted}; font-size: 8px; font-weight: 800; }}
            QLabel#readinessValue {{ color: {muted}; font-size: 10px; font-weight: 700; }}
            QLabel#readinessValue[readinessState="ready"] {{ color: {p.success}; }}
            QLabel#readinessValue[readinessState="failed"] {{ color: {p.danger}; }}
            QFrame#tunnelReadinessCard {{ background: {field}; border: 1px solid {border}; border-radius: 8px; }}
            QLabel#metadataLabel, QLabel#stateLabel {{ color: {muted}; font-size: 11px; background: transparent; }}
            QLabel#mutedText {{ color: {muted}; font-size: 10px; background: transparent; }}
            QLabel#statusMessage {{ color: {text}; font-size: 11px; background: transparent; }}
            QLabel#tunnelLatestNotice {{ background: {surface}; color: {muted}; border: 1px solid {border}; border-radius: 8px; padding: 7px 11px; font-size: 11px; }}
            QFrame#infoCard, QFrame#contentCard {{ background: {surface}; border: 1px solid {border}; border-radius: 9px; }}
            QScrollArea#systemTunnelBodyScroll {{ background: transparent; border: none; }}
            QWidget#systemTunnelBodyContent {{ background: transparent; }}
            QListWidget#releaseList {{ background: {field}; border: 1px solid {border}; border-radius: 7px; padding: 4px; color: {text}; outline: none; }}
            QListWidget#releaseList::item {{ min-height: 34px; padding: 6px 8px; border-radius: 5px; }}
            QListWidget#releaseList::item:hover {{ background: {p.hover}; }}
            QListWidget#releaseList::item:selected {{ background: {p.selected}; color: {text}; }}
            QPushButton {{ min-height: 28px; padding: 0 9px; border-radius: 6px; }}
            QPushButton#primaryButton {{ font-weight: 650; color: {text}; }}
            QPushButton#quietButton {{ min-height: 25px; }}
            QPushButton:disabled {{ color: {muted}; }}
            QProgressBar#bundleProgress {{ min-height: 7px; max-height: 7px; border: none; border-radius: 4px; background: {border}; }}
            QProgressBar#bundleProgress::chunk {{ background: {accent}; border: none; border-radius: 4px; }}
            QFrame#contentCard QLabel {{ background: transparent; }}
        """)
        self.title_icon.setPixmap(qta.icon("fa6s.network-wired", color=accent).pixmap(22, 22))
        self.btn_open_release.setIcon(qta.icon("fa6s.arrow-up-right-from-square", color=icon_color))
        self.btn_check_latest.setIcon(qta.icon("fa6s.rotate", color=icon_color))
        self.btn_install.setIcon(qta.icon("fa6s.download", color=text))
        self.btn_start_stop.setIcon(qta.icon("fa6s.play", color=icon_color))
        self.btn_test_connection.setIcon(qta.icon("fa6s.flask", color=icon_color))
        self._refresh_state()



__all__ = ["TunnelManagerWindow"]
