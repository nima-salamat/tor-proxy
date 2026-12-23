"""Modern Tor bundle manager with lazy artifact checks and stage-aware progress."""
from __future__ import annotations

import ast
import logging
import json
import os
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QThreadPool, Signal, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtGui import QPalette
import qtawesome as qta
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QFrame,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui_.window.design import desktop_palette
from config import BUNDLE_DIR, CONFIG, TOR_BUNDLE_BASE_URL
from ui_.window.dialogs import QMessageBox
from ui_.window.i18n import set_localized_text
from torproxy.bundle import BundleProgress
from updater import (
    delete_bundle,
    download_file,
    get_bundle_links,
    get_own_bundles,
    get_tor_versions,
    get_version_by_bundle,
    import_local_bundle as import_bundle_archive,
    tor_version_channel,
)
from torproxy.network import tor_socks_proxy_url
from utils import extract_tar_gz_file
from ui_.worker.worker import Worker

logger = logging.getLogger(__name__)


class UpdaterWindow(QWidget):
    """Manage official and local Tor bundles with explicit trust and network routes."""

    progress_event = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_ = parent
        self.thread_pool = QThreadPool(self)
        self.worker = None
        self.cancel_event: Event | None = None
        # Online release discovery and local bundle inventory are independent
        # operations. A slow official index must never lock the installed pane.
        self._busy = False
        self._local_mutation_busy = False
        self._discovery_busy = False
        self._discovery_worker = None
        self._discovery_cancel_event: Event | None = None
        self._artifact_check_worker = None
        self._artifact_check_cancel_event: Event | None = None
        self._application_closing = False
        self._available_versions: list[str] = []
        self._verified_bundles_cache: list[str] = []
        self._bundle_scan_in_progress = False
        self._bundle_scan_completed = False
        self._bundle_scan_worker = None
        self._last_download: tuple[str, str, bool] | None = None
        self._operation_route: tuple[str | None, bool] | None = None
        self._missing_bundle_notified = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 7, 12, 8)
        root.setSpacing(7)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(2, 0, 2, 0)
        title_row.setSpacing(9)
        title_icon = QLabel()
        title_icon.setObjectName("bundlePageIcon")
        title_icon.setFixedSize(26, 26)
        title_row.addWidget(title_icon)
        title = QLabel("Tor Bundles & Updates")
        title.setObjectName("pageTitle")
        title_row.addWidget(title, 1)

        source_label = QLabel("Official source")
        source_label.setObjectName("metadataLabel")
        source_label.setToolTip(
            "Primary official source. TorProxy also tries the archive.torproject.org mirror "
            "on network failures, without changing the selected network route."
        )
        title_row.addWidget(source_label)
        self.bundle_source_url = QLineEdit(TOR_BUNDLE_BASE_URL)
        self.bundle_source_url.setObjectName("bundleSourceUrl")
        self.bundle_source_url.setReadOnly(True)
        self.bundle_source_url.setFixedSize(272, 27)
        self.bundle_source_url.setToolTip(
            "Primary official Tor Expert Bundle release index. If it cannot be reached, "
            "TorProxy tries https://archive.torproject.org/tor-package-archive/torbrowser/ "
            "using the same explicitly selected network route."
        )
        title_row.addWidget(self.bundle_source_url)
        self.btn_copy_bundle_source = QPushButton()
        self.btn_copy_bundle_source.setObjectName("copySourceButton")
        self.btn_copy_bundle_source.setFixedSize(28, 27)
        self.btn_copy_bundle_source.setIcon(qta.icon("fa6s.copy", color="#334155"))
        self.btn_copy_bundle_source.setToolTip("Copy the official Tor release index URL")
        self.btn_copy_bundle_source.setAccessibleName("Copy official Tor release index URL")
        self.btn_copy_bundle_source.clicked.connect(self._copy_bundle_source_url)
        title_row.addWidget(self.btn_copy_bundle_source)

        root.addLayout(title_row)
        self._title_icon = title_icon
        self._title_source_label = source_label

        # Keep the title strip visible; let the platform, release lists and
        # operation details scroll together when the available height is short.
        self.body_scroll = QScrollArea(self)
        self.body_scroll.setObjectName("torBundlesBodyScroll")
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_host = QWidget(self.body_scroll)
        self.body_host.setObjectName("torBundlesBodyContent")
        self.body_host.setMinimumWidth(0)
        self.body_layout = QVBoxLayout(self.body_host)
        self.body_layout.setContentsMargins(0, 0, 2, 0)
        self.body_layout.setSpacing(7)
        self.body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.body_scroll.setWidget(self.body_host)
        root.addWidget(self.body_scroll, 1)

        platform_card = QFrame(self.body_host)
        platform_card.setObjectName("infoCard")
        platform_row = QHBoxLayout(platform_card)
        platform_row.setContentsMargins(12, 7, 12, 7)
        self.lbl_platform = QLabel(self._platform_summary())
        self.lbl_platform.setObjectName("metadataLabel")
        self.lbl_install_state = QLabel()
        self.lbl_install_state.setObjectName("stateLabel")
        self.lbl_install_state.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        platform_row.addWidget(self.lbl_platform, 1)
        platform_row.addWidget(self.lbl_install_state)
        self.body_layout.addWidget(platform_card)

        columns = QHBoxLayout()
        columns.setSpacing(10)
        self._columns_layout = columns
        self.body_layout.addLayout(columns, 1)

        available_card = QFrame()
        available_card.setObjectName("contentCard")
        available_layout = QVBoxLayout(available_card)
        available_layout.setContentsMargins(12, 10, 12, 10)
        available_layout.setSpacing(6)
        heading_row = QHBoxLayout()
        self._available_heading_layout = heading_row
        section_title = QLabel("Available releases")
        section_title.setObjectName("sectionTitle")
        heading_row.addWidget(section_title, 1)
        self.btn_get_versions = QPushButton("Refresh")
        self.btn_get_versions.setObjectName("primaryButton")
        self.btn_get_versions.setIcon(qta.icon("fa6s.arrows-rotate", color="#ffffff"))
        self.btn_get_versions.setToolTip("Refresh the official Tor release directory list.")
        self.btn_get_versions.clicked.connect(self.get_available_versions)
        self.chk_use_system_proxy = QCheckBox("Use system proxy")
        self.chk_use_system_proxy.setChecked(bool(CONFIG.get("updater_use_system_proxy", False)))
        self.chk_use_system_proxy.setToolTip(
            "Use the operating-system proxy only when Main Tor is disconnected. "
            "A READY Tor connection always remains the preferred route."
        )
        self.chk_use_system_proxy.toggled.connect(self._save_system_proxy_fallback)
        heading_row.addWidget(self.chk_use_system_proxy)
        heading_row.addWidget(self.btn_get_versions)
        available_layout.addLayout(heading_row)
        self.search_versions = QLineEdit()
        self.search_versions.setPlaceholderText("Search versions…")
        self.search_versions.setClearButtonEnabled(True)
        self.search_versions.textChanged.connect(self._filter_versions)
        available_layout.addWidget(self.search_versions)
        self.chk_prereleases = QCheckBox("Include alpha prereleases")
        self.chk_prereleases.setChecked(False)
        self.chk_prereleases.setToolTip(
            "Alpha prereleases are hidden by default. Enable this only when you intentionally want to test an unreleased Tor channel."
        )
        self.chk_prereleases.toggled.connect(self._filter_versions)
        available_layout.addWidget(self.chk_prereleases)
        self.updates_list = QListWidget()
        self.updates_list.setObjectName("releaseList")
        self.updates_list.setUniformItemSizes(True)
        self.updates_list.setWordWrap(True)
        self.updates_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.updates_list.setMinimumWidth(0)
        self.updates_list.setMinimumHeight(145)
        self.updates_list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.updates_list.setSelectionMode(QListWidget.SingleSelection)
        self.updates_list.itemClicked.connect(self.selected_version)
        available_layout.addWidget(self.updates_list, 1)
        self.lbl_discovery = QLabel("Refresh to retrieve the official Tor release directories.")
        self.lbl_discovery.setObjectName("mutedText")
        self.lbl_discovery.setWordWrap(True)
        self.lbl_discovery.setMinimumHeight(24)
        self.lbl_discovery.setToolTip("Refresh to retrieve official Tor release directories. Stable releases are sorted before alpha prereleases.")
        available_layout.addWidget(self.lbl_discovery)
        columns.addWidget(available_card, 3)

        installed_card = QFrame()
        installed_card.setObjectName("contentCard")
        installed_layout = QVBoxLayout(installed_card)
        installed_layout.setContentsMargins(12, 10, 12, 10)
        installed_layout.setSpacing(6)
        local_heading = QHBoxLayout()
        self._installed_heading_layout = local_heading
        local_title = QLabel("Installed bundles")
        local_title.setObjectName("sectionTitle")
        local_heading.addWidget(local_title, 1)
        self.btn_import_bundle = QPushButton("Import .tar.gz")
        self.btn_import_bundle.setObjectName("quietButton")
        self.btn_import_bundle.setIcon(qta.icon("fa6s.file-import", color="#dce8f4"))
        self.btn_import_bundle.setToolTip(
            "Import a local Tor Expert Bundle archive. A matching .asc file is used when signature verification is enabled."
        )
        self.btn_import_bundle.clicked.connect(self.choose_local_bundle)
        local_heading.addWidget(self.btn_import_bundle)
        self.btn_refresh_version = QPushButton("Rescan")
        self.btn_refresh_version.setIcon(qta.icon("fa6s.rotate", color="#dce8f4"))
        self.btn_refresh_version.setToolTip("Rescan installed Tor Expert Bundles.")
        self.btn_refresh_version.clicked.connect(self.refresh_version)
        local_heading.addWidget(self.btn_refresh_version)
        installed_layout.addLayout(local_heading)
        self.list_tor_versions = QListWidget()
        self.list_tor_versions.setObjectName("releaseList")
        self.list_tor_versions.setMinimumWidth(0)
        self.list_tor_versions.setMinimumHeight(145)
        self.list_tor_versions.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.list_tor_versions.setWordWrap(True)
        self.list_tor_versions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_tor_versions.setUniformItemSizes(False)
        self.list_tor_versions.setSelectionMode(QListWidget.SingleSelection)
        self.list_tor_versions.setToolTip(
            "Only bundles with a valid integrity marker, matching archive digest, compatible executable and safe layout are listed. Trust method is shown per bundle."
        )
        installed_layout.addWidget(self.list_tor_versions, 1)
        self.lbl_default = QLabel()
        self.lbl_default.setObjectName("mutedText")
        self.lbl_default.setWordWrap(True)
        self.lbl_default.setMinimumHeight(20)
        self.lbl_default.setMaximumHeight(40)
        installed_layout.addWidget(self.lbl_default)
        action_row = QHBoxLayout()
        self.btn_set_default_version = QPushButton("Use as default")
        self.btn_set_default_version.setObjectName("primaryButton")
        self.btn_set_default_version.setIcon(qta.icon("fa6s.check", color="#ffffff"))
        self.btn_set_default_version.clicked.connect(self.set_default_version)
        self.btn_set_default_version.setToolTip("Use the selected installed Tor bundle by default.")
        self.btn_delete_version = QPushButton("Delete")
        self.btn_delete_version.setObjectName("dangerButton")
        self.btn_delete_version.setIcon(qta.icon("fa6s.trash", color="#d94c4c"))
        self.btn_delete_version.clicked.connect(self.delete_version)
        self.btn_delete_version.setToolTip("Delete the selected installed Tor bundle.")
        action_row.addWidget(self.btn_set_default_version, 1)
        action_row.addWidget(self.btn_delete_version)
        installed_layout.addLayout(action_row)
        columns.addWidget(installed_card, 2)

        progress_card = QFrame()
        progress_card.setObjectName("contentCard")
        progress_layout = QVBoxLayout(progress_card)
        progress_layout.setContentsMargins(12, 5, 12, 5)
        progress_layout.setSpacing(3)
        status_row = QHBoxLayout()
        self._status_row_layout = status_row
        self.lbl_status = QLabel("Ready. Select a release to check whether a signed bundle is available.")
        self.lbl_status.setObjectName("statusMessage")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setMinimumHeight(24)
        status_row.addWidget(self.lbl_status, 1)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("quietButton")
        self.btn_cancel.setIcon(qta.icon("fa6s.xmark", color="#dce8f4"))
        self.btn_cancel.clicked.connect(self.cancel_operation)
        self.btn_cancel.hide()
        status_row.addWidget(self.btn_cancel)
        self.btn_retry = QPushButton("Retry")
        self.btn_retry.setObjectName("primaryButton")
        self.btn_retry.setIcon(qta.icon("fa6s.rotate-right", color="#ffffff"))
        self.btn_retry.clicked.connect(self._retry_last_download)
        self.btn_retry.hide()
        status_row.addWidget(self.btn_retry)
        self.btn_gpg_help = QPushButton("Get GnuPG")
        self.btn_gpg_help.setObjectName("quietButton")
        self.btn_gpg_help.setIcon(qta.icon("fa6s.download", color="#dce8f4"))
        self.btn_gpg_help.setToolTip("Open the official GnuPG download page.")
        self.btn_gpg_help.clicked.connect(self._open_gpg_setup)
        self.btn_gpg_help.hide()
        status_row.addWidget(self.btn_gpg_help)
        progress_layout.addLayout(status_row)
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("bundleProgress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(7)
        self.progress_bar.setFormat("Idle")
        progress_layout.addWidget(self.progress_bar)
        self.lbl_progress_details = QLabel("")
        self.lbl_progress_details.setObjectName("mutedText")
        self.lbl_progress_details.setWordWrap(True)
        self.lbl_progress_details.setMinimumHeight(18)
        self.lbl_progress_details.setToolTip("Transfer details, speed and estimated time remain available here during an operation.")
        progress_layout.addWidget(self.lbl_progress_details)
        self.body_layout.addWidget(progress_card)

        self.progress_event.connect(self._on_progress)
        self._apply_local_styles()
        self._apply_responsive_layout()
        self._update_install_state()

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
        """Stack bundle panes and switch action buttons to icons before they clip."""
        width = max(0, self.width())
        stacked = width < 880
        compact = width < 720
        very_compact = width < 600

        self._columns_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if stacked
            else QBoxLayout.Direction.LeftToRight
        )
        self._available_heading_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if very_compact
            else QBoxLayout.Direction.LeftToRight
        )
        self._installed_heading_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if very_compact
            else QBoxLayout.Direction.LeftToRight
        )
        self._status_row_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if very_compact
            else QBoxLayout.Direction.LeftToRight
        )

        self._title_source_label.setVisible(not compact)
        self.bundle_source_url.setVisible(not compact)
        self._apply_compact_checkbox_label(self.chk_use_system_proxy, compact)
        for button in (
            self.btn_get_versions,
            self.btn_import_bundle,
            self.btn_refresh_version,
            self.btn_set_default_version,
            self.btn_delete_version,
            self.btn_cancel,
            self.btn_retry,
            self.btn_gpg_help,
        ):
            self._apply_compact_button_label(button, compact)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_responsive_layout()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._bundle_scan_in_progress and not self._bundle_scan_completed:
            self.refresh_version()

    def _platform_summary(self) -> str:
        import platform

        os_name = "Windows" if os.name == "nt" else platform.system()
        machine = platform.machine() or "unknown CPU"
        return "This device: {} · {} · signed Expert Bundles only".format(os_name, machine)

    def _apply_local_styles(self, mode: str | None = None) -> None:
        """Compact bundle-manager styles with high-contrast controls in both themes."""
        p = desktop_palette(mode or CONFIG["mode"])
        accent, border, surface, field = p.accent, p.border, p.surface, p.field
        text, muted, placeholder, icon_color = p.text, p.muted, p.muted, p.text
        self.setStyleSheet(f"""
            QLabel#pageTitle {{ color: {text}; font-size: 20px; font-weight: 750; background: transparent; }}
            QLabel#bundlePageIcon {{ background: transparent; border: none; }}
            QLineEdit#bundleSourceUrl {{ min-height: 27px; max-height: 27px; font-size: 10px; }}
            QPushButton#copySourceButton {{
                min-height: 27px; max-height: 27px; min-width: 28px; max-width: 28px; padding: 0;
            }}
            QFrame#infoCard, QFrame#contentCard {{ background: {surface}; border: 1px solid {border}; border-radius: 9px; }}
            QLabel#sectionTitle {{ color: {text}; font-size: 13px; font-weight: 700; background: transparent; }}
            QLabel#metadataLabel, QLabel#stateLabel {{ color: {muted}; font-size: 11px; background: transparent; }}
            QLabel#mutedText {{ color: {muted}; font-size: 10px; background: transparent; }}
            QLabel#statusMessage {{ color: {text}; font-size: 11px; background: transparent; }}
            QListWidget#releaseList {{ background: {field}; border: 1px solid {border}; border-radius: 7px; padding: 4px; color: {text}; }}
            QListWidget#releaseList::item {{ min-height: 42px; padding: 7px 9px; border-radius: 6px; color: {text}; }}
            QListWidget#releaseList::item:hover {{ background: {p.hover}; color: {text}; }}
            QListWidget#releaseList::item:selected {{ background: {p.selected}; color: {text}; }}
            QPushButton {{ min-height: 28px; padding: 0 9px; border-radius: 6px; }}
            QPushButton#primaryButton {{ font-weight: 650; color: {text}; }}
            QPushButton#dangerButton {{ color: {p.danger}; }}
            QPushButton#quietButton {{ min-height: 25px; }}
            QLineEdit {{
                min-height: 29px; padding: 0 9px; border: 1px solid {border};
                border-radius: 6px; color: {text}; background: {field};
                selection-background-color: {p.primary}; selection-color: #ffffff;
            }}
            QCheckBox {{ color: {text}; background: transparent; spacing: 6px; font-size: 11px; }}
            QProgressBar {{ min-height: 7px; max-height: 7px; border: none; border-radius: 4px; background: {border}; }}
            QProgressBar::chunk {{ background: {accent}; border: none; border-radius: 4px; }}
            QFrame#contentCard QLabel {{ background: transparent; }}
        """)
        for widget in self.findChildren(QLineEdit):
            palette = widget.palette()
            from PySide6.QtGui import QColor
            palette.setColor(QPalette.ColorRole.Text, QColor(text))
            palette.setColor(QPalette.ColorRole.Base, QColor(field))
            palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(placeholder))
            widget.setPalette(palette)
        self._title_icon.setPixmap(qta.icon("fa6s.boxes-stacked", color=accent).pixmap(22, 22))
        self.btn_get_versions.setIcon(qta.icon("fa6s.arrows-rotate", color=text))
        self.btn_copy_bundle_source.setIcon(qta.icon("fa6s.copy", color=icon_color))
        self.btn_import_bundle.setIcon(qta.icon("fa6s.file-import", color=icon_color))
        self.btn_refresh_version.setIcon(qta.icon("fa6s.rotate", color=icon_color))
        self.btn_set_default_version.setIcon(qta.icon("fa6s.check", color=text))
        self.btn_delete_version.setIcon(qta.icon("fa6s.trash", color=p.danger))
        self.btn_cancel.setIcon(qta.icon("fa6s.xmark", color=icon_color))
        self.btn_retry.setIcon(qta.icon("fa6s.rotate-right", color=text))
        self.btn_gpg_help.setIcon(qta.icon("fa6s.download", color=icon_color))

    def _save_system_proxy_fallback(self, enabled: bool) -> None:
        """Persist whether the updater may use the OS proxy while Main Tor is offline."""
        try:
            CONFIG["updater_use_system_proxy"] = bool(enabled)
        except Exception as exc:
            logger.exception("Could not persist the updater system-proxy fallback preference.")
            self.chk_use_system_proxy.blockSignals(True)
            self.chk_use_system_proxy.setChecked(bool(CONFIG.get("updater_use_system_proxy", False)))
            self.chk_use_system_proxy.blockSignals(False)
            QMessageBox.warning(
                self, "Could not save preference",
                "The system-proxy fallback setting could not be saved: {}".format(exc),
            )

    def _copy_bundle_source_url(self) -> None:
        """Copy the official Tor release index without adding another page row."""
        QApplication.clipboard().setText(TOR_BUNDLE_BASE_URL)
        set_localized_text(self.lbl_status, "Copied the official Tor release index URL to the clipboard.")

    def _parse_result(self, data, expected_type):
        try:
            value = ast.literal_eval(data) if isinstance(data, str) else data
        except (ValueError, SyntaxError, TypeError):
            return expected_type()
        return value if isinstance(value, expected_type) else expected_type()

    def _sync_control_states(self, cancellable: bool = False) -> None:
        """Apply independent availability, local-scan and filesystem-mutation locks."""
        local_locked = self._local_mutation_busy or self._bundle_scan_in_progress

        # The online release index has its own worker and busy state. It never
        # disables controls in the Installed bundles card.
        self.btn_get_versions.setEnabled(not self._discovery_busy)
        self.chk_use_system_proxy.setEnabled(not self._discovery_busy and not self._busy)

        # A bundle import/download changes files on disk; a local rescan reads
        # those files. Only those operations lock the installed inventory.
        self.btn_import_bundle.setEnabled(not local_locked and not self._busy)
        self.btn_refresh_version.setEnabled(not local_locked)
        self.list_tor_versions.setEnabled(not local_locked)
        self.btn_set_default_version.setEnabled(not local_locked)
        self.btn_delete_version.setEnabled(not local_locked)

        # Artifact lookup/download controls remain scoped to Available releases.
        self.updates_list.setEnabled(not self._busy)
        self.search_versions.setEnabled(not self._busy)
        self.chk_prereleases.setEnabled(not self._busy)

        self.btn_cancel.setVisible(self._busy and cancellable)
        self.btn_cancel.setEnabled(self._busy and cancellable)
        self.btn_retry.setEnabled(not self._busy)
        self.btn_gpg_help.setEnabled(not self._busy)
        if self._busy:
            self.btn_retry.hide()
            self.btn_gpg_help.hide()

    def _set_busy(
        self,
        busy: bool,
        cancellable: bool = False,
        *,
        local_mutation: bool = False,
    ) -> None:
        """Lock the active transfer/check, without coupling it to release refresh."""
        self._busy = bool(busy)
        self._local_mutation_busy = bool(busy and local_mutation)
        self._sync_control_states(cancellable=cancellable)
        if not busy and not self.progress_bar.isHidden():
            self.progress_bar.setRange(0, 100)
        self._update_install_state()

    def _set_discovery_busy(self, busy: bool) -> None:
        """Toggle only the online Available releases refresh action."""
        self._discovery_busy = bool(busy)
        set_localized_text(
            self.btn_get_versions,
            "Refreshing…" if busy else "Refresh",
        )
        self._apply_compact_button_label(self.btn_get_versions, self.width() < 720)
        self.btn_get_versions.setToolTip(
            "Retrieving official Tor release directories…"
            if busy else
            "Refresh the official Tor release directory list."
        )
        self._sync_control_states()

    def _filter_versions(self, *_args) -> None:
        query = self.search_versions.text().strip().lower()
        include_alpha = self.chk_prereleases.isChecked()
        for index in range(self.updates_list.count()):
            item = self.updates_list.item(index)
            version = str(item.data(Qt.ItemDataRole.UserRole) or "")
            alpha = tor_version_channel(version).startswith("Alpha")
            item.setHidden(bool((not include_alpha and alpha) or (query and query not in version.lower())))

    @staticmethod
    def _bundle_signature_verified(path: str | Path) -> bool:
        try:
            metadata = json.loads((Path(path) / ".torproxy-verified.json").read_text(encoding="utf-8"))
            return (
                metadata.get("signature_verified") is True
                and metadata.get("verification_method", "openpgp") == "openpgp"
            )
        except (OSError, ValueError, AttributeError):
            return False

    @staticmethod
    def _bundle_verification_method(path: str | Path) -> str:
        try:
            metadata = json.loads(
                (Path(path) / ".torproxy-verified.json").read_text(encoding="utf-8")
            )
            return str(metadata.get("verification_method", ""))
        except (OSError, ValueError, AttributeError):
            return ""

    @classmethod
    def _bundle_trust_label(cls, path: str | Path) -> str:
        method = cls._bundle_verification_method(path)
        if method == "openpgp" and cls._bundle_signature_verified(path):
            return "SIGNED"
        if method == "local_unverified":
            return "LOCAL · UNSIGNED"
        return "HTTPS ONLY · UNSIGNED"

    def _resolve_network_route(
        self, purpose: str, *, remember: bool = True
    ) -> tuple[str | None, bool] | None:
        """Use live Tor SOCKS when ready; direct bootstrap requires a separate opt-in."""
        proxy_widget = getattr(self.parent_, "proxyWidget", None)
        tor_runner = getattr(proxy_widget, "tor", None)
        state = str(getattr(tor_runner, "state", "STOPPED") or "STOPPED").upper()
        state = state.split(".")[-1]
        if state == "READY":
            try:
                port = int(getattr(tor_runner, "socks_port"))
                route = (tor_socks_proxy_url("127.0.0.1", port), False)
                if remember:
                    self._operation_route = route
                return route
            except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
                QMessageBox.warning(
                    self, "Tor proxy unavailable",
                    "Tor reports READY, but its SOCKS endpoint could not be validated: {}".format(exc),
                )
                return None
        if state in {"STARTING", "BOOTSTRAPPING", "STOPPING"}:
            QMessageBox.information(
                self, "Tor is still connecting",
                "{} was not started. Wait until Tor reaches READY; TorProxy will not bypass a connecting Tor instance.".format(purpose),
            )
            return None
        if self.chk_use_system_proxy.isChecked():
            route = (None, False)
            if remember:
                self._operation_route = route
            return route
        reply = QMessageBox.question(
            self,
            "Allow direct bootstrap connection?",
            (
                "Tor is not connected. {} needs to contact the official Tor distribution service. "
                "Allow this operation to connect directly, outside Tor? Your network provider may see "
                "the destination and traffic metadata. No automatic direct fallback will occur if a Tor "
                "connection fails."
            ).format(purpose),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        route = (None, True) if reply == QMessageBox.StandardButton.Yes else None
        if remember and route is not None:
            self._operation_route = route
        return route

    def _notify_if_page_inactive(
        self, title: str, message: str, level: str = "info"
    ) -> bool:
        """Deliver async results without interrupting the page currently in use."""
        from ui_.window.feedback import notify_if_page_inactive

        return notify_if_page_inactive(self, self.parent_, title, message, level)

    def _update_install_state(self) -> None:
        if self._bundle_scan_in_progress and not self._verified_bundles_cache:
            set_localized_text(self.lbl_install_state, "CHECKING LOCAL BUNDLES")
            set_localized_text(self.lbl_default, 
                "Checking bundle metadata and archive digests; OpenPGP is "
                + ("enabled." if CONFIG["verify_tor_signatures"] else "disabled in Settings.")
            )
            return
        available = self._verified_bundles_cache
        selected = str(CONFIG["tor_path"] or "")
        active_path = None
        if selected:
            target = os.path.normcase(str(Path(selected).resolve()))
            active_path = next((
                path for path in available
                if os.path.normcase(str(Path(path).resolve())) == target
            ), None)
        if active_path:
            set_localized_text(self.lbl_install_state, 
                "SIGNED DEFAULT" if self._bundle_signature_verified(active_path)
                else self._bundle_trust_label(active_path) + " DEFAULT"
            )
        elif available:
            set_localized_text(self.lbl_install_state, "{} installed bundle(s)".format(len(available)))
        elif self._bundle_scan_in_progress:
            set_localized_text(self.lbl_install_state, "CHECKING LOCAL BUNDLES")
        else:
            set_localized_text(self.lbl_install_state, "No compatible bundle installed")
        if selected:
            method = self._bundle_verification_method(selected)
            trust = (
                "OpenPGP signature checked" if self._bundle_signature_verified(selected)
                else "manually imported; publisher signature not checked" if method == "local_unverified"
                else "HTTPS only; publisher signature not checked" if method == "https_only"
                else "signature not checked / external path"
            )
            set_localized_text(self.lbl_default, "Default: {} · {}".format(Path(selected).name, trust))
        else:
            set_localized_text(self.lbl_default, "Default: not configured")

    def refresh_version(self) -> None:
        if self._bundle_scan_in_progress or self._local_mutation_busy:
            return
        self._bundle_scan_in_progress = True
        self._bundle_scan_completed = False
        self._sync_control_states()
        set_localized_text(self.lbl_install_state, "CHECKING LOCAL BUNDLES")
        set_localized_text(self.lbl_default, "Checking installed bundle metadata and archive digests…")
        self._bundle_scan_worker = Worker(get_own_bundles)
        self._bundle_scan_worker.signals.finished.connect(self._on_bundle_scan_finished)
        self._bundle_scan_worker.signals.error.connect(self._on_bundle_scan_failed)
        self.thread_pool.start(self._bundle_scan_worker)

    def _on_bundle_scan_finished(self, data: str) -> None:
        bundles = self._parse_result(data, list)
        self._verified_bundles_cache = [item for item in bundles if isinstance(item, str)]
        self._bundle_scan_in_progress = False
        self._bundle_scan_completed = True
        self._sync_control_states()
        self.list_tor_versions.clear()
        configured = str(CONFIG["tor_path"] or "")
        for path in self._verified_bundles_cache:
            signed = self._bundle_signature_verified(path)
            trust_label = self._bundle_trust_label(path)
            method = self._bundle_verification_method(path)
            bundle_name = Path(path).name
            version = bundle_name.rsplit("-", 1)[-1] if "-" in bundle_name else bundle_name
            is_default = bool(
                configured
                and os.path.normcase(str(Path(configured).resolve()))
                == os.path.normcase(str(Path(path).resolve()))
            )
            default_suffix = "  ·  DEFAULT" if is_default else ""
            item = QListWidgetItem(
                f"Tor Expert Bundle · v{version}\n{trust_label}{default_suffix}"
            )
            item.setData(Qt.ItemDataRole.UserRole, path)
            detail = (
                "Detached OpenPGP signature matched the pinned Tor key."
                if signed else
                "Manually imported from a local archive; publisher signature was not checked."
                if method == "local_unverified" else
                "Downloaded over HTTPS; publisher signature was not checked."
            )
            item.setToolTip(path + "\n" + detail)
            self.list_tor_versions.addItem(item)
        self._update_install_state()
        if self._verified_bundles_cache:
            self._missing_bundle_notified = False
        else:
            from ui_.window.feedback import is_page_active

            page_active = is_page_active(self, self.parent_)
        if not self._verified_bundles_cache and not self._missing_bundle_notified and not page_active:
            # When the user is still on Bundles, the empty inventory and the
            # Home recovery status are already visible; do not add a duplicate
            # bell notification. Keep one only if the background scan finishes
            # after the user has navigated away.
            self._missing_bundle_notified = True
            message = (
                "No compatible Tor Expert Bundle is installed. Open Bundles to download one. OpenPGP publisher-signature verification is "
                + ("enabled." if CONFIG["verify_tor_signatures"] else "disabled in Settings → Advanced.")
            )
            self._notify_if_page_inactive(
                "Tor bundle required", message, "warning"
            )

    def _on_bundle_scan_failed(self, error: str) -> None:
        logger.error("Could not inspect installed Tor bundles: %s", error)
        self._bundle_scan_in_progress = False
        self._bundle_scan_completed = True
        self._sync_control_states()
        if not self._verified_bundles_cache:
            set_localized_text(self.lbl_install_state, "Bundle inspection failed")
            set_localized_text(self.lbl_default, "Could not verify local bundle metadata. Rescan or inspect the application log.")
            self._notify_if_page_inactive(
                "Bundle inspection failed",
                "TorProxy could not verify the local bundle metadata. Reopen Bundles and rescan.",
                "warning",
            )

    def set_default_version(self) -> None:
        if self._local_mutation_busy or self._bundle_scan_in_progress:
            return
        item = self.list_tor_versions.currentItem()
        if item is None:
            QMessageBox.information(self, "Select a bundle", "Select an installed bundle first.")
            return
        path = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if path not in self._verified_bundles_cache:
            QMessageBox.warning(self, "Bundle unavailable", "This bundle is not in the latest compatible scan. Rescan the list.")
            self.refresh_version()
            return
        signed = self._bundle_signature_verified(path)
        method = self._bundle_verification_method(path)
        if signed:
            title = "Set default Tor bundle"
            prompt = "Use this OpenPGP-verified bundle for future Tor starts?\n\n{}".format(Path(path).name)
        elif method == "local_unverified":
            title = "Use locally imported bundle without signature?"
            prompt = (
                "This archive was supplied manually and its publisher signature was NOT checked. "
                "A modified archive could execute malicious code. Use it only if you trust its source.\n\n{}"
            ).format(Path(path).name)
        else:
            title = "Use HTTPS-only bundle?"
            prompt = (
                "This bundle was downloaded via HTTPS, but Tor's OpenPGP publisher signature was NOT checked. "
                "A compromised distribution or connection could deliver malicious code. Use it only if you accept "
                "this reduced security guarantee.\n\n{}"
            ).format(Path(path).name)
        reply = QMessageBox.question(
            self, title, prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            tor_runner = getattr(getattr(self.parent_, "proxyWidget", None), "tor", None)
            if tor_runner is not None and not tor_runner.update_path(path):
                raise ValueError("The selected bundle failed a fresh executable and integrity check.")
            CONFIG["tor_path"] = path
            set_localized_text(self.lbl_status, "Default bundle saved. Restart Tor if a process is already running.")
            self.refresh_version()

            # A first-run Home screen may still be gated on the missing bundle.
            # Re-run its local prerequisites as soon as the user selects a
            # verified/default executable; no manual retry is needed.
            proxy_widget = getattr(self.parent_, "proxyWidget", None)
            retry_preparation = getattr(
                proxy_widget, "_start_core_preparation_async", None
            )
            if callable(retry_preparation):
                retry_preparation()
        except (OSError, ValueError, KeyError) as exc:
            logger.exception("Could not select the default Tor bundle.")
            QMessageBox.warning(self, "Could not select bundle", str(exc))

    def delete_version(self) -> None:
        if self._local_mutation_busy or self._bundle_scan_in_progress:
            return
        item = self.list_tor_versions.currentItem()
        if item is None:
            QMessageBox.information(self, "Select a bundle", "Select a local verified bundle to delete.")
            return
        path = str(item.data(Qt.ItemDataRole.UserRole) or "")
        reply = QMessageBox.question(
            self, "Delete Tor bundle",
            "Delete this verified local bundle and its downloaded archive?\n\n{}".format(Path(path).name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            configured = str(CONFIG["tor_path"] or "")
            if configured and os.path.normcase(str(Path(configured).resolve())) == os.path.normcase(str(Path(path).resolve())):
                CONFIG["tor_path"] = None
                tor_runner = getattr(getattr(self.parent_, "proxyWidget", None), "tor", None)
                if tor_runner is not None:
                    tor_runner.update_path(None)
            delete_bundle(path)
            self.refresh_version()
            set_localized_text(self.lbl_status, "Bundle deleted.")
        except (OSError, ValueError) as exc:
            logger.exception("Could not delete Tor bundle.")
            QMessageBox.warning(self, "Could not delete bundle", str(exc))

    def choose_local_bundle(self) -> None:
        """Select and safely import a local Tor Expert Bundle archive."""
        if self._busy or self._local_mutation_busy or self._bundle_scan_in_progress:
            return
        filename, _filter = QFileDialog.getOpenFileName(
            self, "Import Tor Expert Bundle", "",
            "Tor Expert Bundle archives (*.tar.gz);;All files (*)",
        )
        if not filename:
            return
        source = Path(filename)
        try:
            version = get_version_by_bundle(source.name)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Tor bundle", str(exc))
            return

        has_signature = source.with_name(source.name + ".asc").is_file()
        verify_signature = bool(CONFIG["verify_tor_signatures"] and has_signature)
        if verify_signature:
            trust_text = (
                "The matching .asc file was found. TorProxy will verify it against the pinned Tor signing key."
            )
        else:
            reason = "The matching .asc file is missing." if not has_signature else (
                "OpenPGP verification is disabled in Settings."
            )
            reply = QMessageBox.question(
                self, "Import without publisher verification?",
                "{} The archive will be marked LOCAL · UNSIGNED. Its publisher identity will not be "
                "authenticated. Only continue if you trust the source of this file.\n\n{}".format(reason, source.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            trust_text = "The local archive will be safely extracted and marked LOCAL · UNSIGNED."

        route: tuple[str | None, bool] = (None, False)
        if verify_signature:
            selected_route = self._resolve_network_route("Tor signing-key retrieval for local bundle verification")
            if selected_route is None:
                return
            route = selected_route
        proxy_url, allow_direct = route
        self.cancel_event = Event()
        self._set_busy(True, cancellable=True, local_mutation=True)
        set_localized_text(self.lbl_status, "Importing local Tor bundle…")
        set_localized_text(self.lbl_progress_details, trust_text)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("Importing local archive…")
        self.worker = Worker(
            self._import_local_bundle_worker, filename, version, self.cancel_event,
            self.progress_event.emit, verify_signature, proxy_url, allow_direct,
        )
        self.worker.signals.finished.connect(self._on_local_import_finished)
        self.worker.signals.error.connect(self._on_local_import_error)
        self.thread_pool.start(self.worker)

    @staticmethod
    def _import_local_bundle_worker(
        filename: str, version: str, cancel_event: Event, progress_callback,
        verify_signature: bool, proxy_url: str | None, allow_direct: bool,
    ) -> str:
        installed = import_bundle_archive(
            filename, verify_signature=verify_signature,
            proxy_url=proxy_url, allow_direct=allow_direct,
            progress_callback=progress_callback, cancel_event=cancel_event,
        )
        progress_callback(BundleProgress(
            version, "import", "installation_complete", percentage=100,
            message="Local archive import completed.",
        ))
        if verify_signature:
            return "Imported and OpenPGP-verified Tor Expert Bundle {}".format(Path(installed).name)
        return "Imported local Tor Expert Bundle {} · LOCAL UNSIGNED".format(Path(installed).name)

    def _on_local_import_finished(self, message: str) -> None:
        self._set_busy(False)
        self.cancel_event = None
        self._operation_route = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.progress_bar.setFormat("Imported")
        set_localized_text(self.lbl_status, message)
        set_localized_text(self.lbl_progress_details, 
            "Detached signature matched the pinned Tor key."
            if "OpenPGP-verified" in message else
            "Local archive imported and safely extracted; publisher signature was not checked."
        )
        self.refresh_version()
        self._update_install_state()
        self._notify_if_page_inactive(
            "Tor bundle imported",
            "The local bundle was imported. Reopen Bundles to review its trust status and set it as the default.",
        )

    def _on_local_import_error(self, error: str) -> None:
        self._set_busy(False)
        self.cancel_event = None
        self._operation_route = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Import failed")
        set_localized_text(self.lbl_status, "The local bundle was not installed.")
        set_localized_text(self.lbl_progress_details, str(error))
        logger.error("Local Tor bundle import failed: %s", error)
        self._notify_if_page_inactive(
            "Local Tor bundle import failed",
            "The bundle was not installed. Reopen Bundles to review the error and choose another archive.",
            "warning",
        )

    def get_available_versions(self) -> None:
        """Refresh only the remote release index; leave local bundle controls usable."""
        if self._application_closing or self._discovery_busy:
            return
        route = self._resolve_network_route("Tor release discovery", remember=False)
        if route is None:
            return
        proxy_url, allow_direct = route
        use_system_proxy = proxy_url is None and not allow_direct
        self._set_discovery_busy(True)
        set_localized_text(
            self.lbl_discovery,
            "Contacting the official Tor distribution index… The installed bundle list remains available.",
        )
        self._discovery_cancel_event = Event()
        self._discovery_worker = Worker(
            get_tor_versions,
            proxy_url=proxy_url,
            allow_direct=allow_direct,
            use_system_proxy=use_system_proxy,
            cancel_event=self._discovery_cancel_event,
        )
        self._discovery_worker.set_cancel_event(self._discovery_cancel_event)
        self._discovery_worker.signals.finished.connect(self.set_tor_versions)
        self._discovery_worker.signals.error.connect(self._on_release_discovery_error)
        self._discovery_worker.signals.cancelled.connect(self._on_release_discovery_cancelled)
        self.thread_pool.start(self._discovery_worker)

    def set_tor_versions(self, data) -> None:
        self._discovery_worker = None
        self._discovery_cancel_event = None
        versions = self._parse_result(data, list)
        versions = [item.strip().strip("/") for item in versions if isinstance(item, str)]
        valid_versions = []
        for version in versions:
            try:
                tor_version_channel(version)
                valid_versions.append(version)
            except ValueError:
                logger.warning("Ignoring invalid Tor version returned by discovery.")
        self._available_versions = valid_versions
        self.updates_list.clear()
        for version in valid_versions:
            channel = tor_version_channel(version)
            label = "{}  ·  {}".format(version, channel.upper())
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, version)
            item.setToolTip("Release directory found. Select to check a compatible Expert Bundle using the current Advanced signature-verification setting.")
            self.updates_list.addItem(item)
        set_localized_text(self.lbl_discovery, 
            "{} recognized release directories found. Stable releases appear before alpha prereleases.".format(
                len(valid_versions)
            )
        )
        self._filter_versions()
        self._discovery_worker = None
        self._set_discovery_busy(False)

    def _on_release_discovery_error(self, error: str) -> None:
        """Report a remote index failure without touching local or transfer state."""
        self._discovery_worker = None
        self._discovery_cancel_event = None
        self._set_discovery_busy(False)
        set_localized_text(
            self.lbl_discovery,
            "The official release list could not be retrieved. The last available list and installed bundles are unchanged.",
        )
        logger.error("Tor release discovery failed: %s", error)
        self._notify_if_page_inactive(
            "Tor release discovery failed",
            "The online release list could not be refreshed. Installed bundles were not changed.",
            "warning",
        )

    def _on_artifact_check_cancelled(self, reason: str = "") -> None:
        self._artifact_check_worker = None
        self._artifact_check_cancel_event = None
        self._set_busy(False)
        set_localized_text(self.lbl_status, "Release availability check cancelled.")
        if reason:
            set_localized_text(self.lbl_progress_details, str(reason))

    def _on_artifact_check_error(self, error: str) -> None:
        """Report an artifact lookup failure without overwriting release-list status."""
        self._artifact_check_worker = None
        self._artifact_check_cancel_event = None
        self._set_busy(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Artifact check failed")
        set_localized_text(
            self.lbl_status,
            "The selected release could not be checked. Check the network route and try again.",
        )
        logger.error("Tor bundle artifact check failed: %s", error)
        self._notify_if_page_inactive(
            "Tor bundle availability check failed",
            "The selected release could not be checked. The installed bundle list was not changed.",
            "warning",
        )

    def _on_release_discovery_cancelled(self, _reason: str = "") -> None:
        self._discovery_worker = None
        self._discovery_cancel_event = None
        self._set_discovery_busy(False)

    def cancel_background_operations(self) -> None:
        """Stop read-only release lookups before the application tears down Qt."""
        self._application_closing = True

        discovery_event = self._discovery_cancel_event
        discovery_worker = self._discovery_worker
        if discovery_event is not None:
            discovery_event.set()
        if discovery_worker is not None:
            discovery_worker.cancel()
            discovery_worker.detach_signals()
        self._discovery_cancel_event = None
        self._discovery_worker = None
        if self._discovery_busy:
            self._set_discovery_busy(False)

        artifact_event = self._artifact_check_cancel_event
        artifact_worker = self._artifact_check_worker
        if artifact_event is not None:
            artifact_event.set()
        if artifact_worker is not None:
            artifact_worker.cancel()
            artifact_worker.detach_signals()
            self._artifact_check_worker = None
            self._artifact_check_cancel_event = None
            self._set_busy(False)

    def resume_background_operations(self) -> None:
        """Allow read-only release lookups again if application exit is rolled back."""
        self._application_closing = False

    def selected_version(self, item: QListWidgetItem) -> None:
        if self._application_closing or self._busy:
            return
        version = str(item.data(Qt.ItemDataRole.UserRole) or "").strip()
        if not version:
            return
        route = self._resolve_network_route("Tor bundle availability check")
        if route is None:
            return
        proxy_url, allow_direct = route
        use_system_proxy = proxy_url is None and not allow_direct
        verify_signature = bool(CONFIG["verify_tor_signatures"])
        self._set_busy(True)
        self._artifact_check_cancel_event = Event()
        set_localized_text(self.lbl_status, 
            "Checking for a compatible Expert Bundle"
            + (" and detached signature…" if verify_signature else "…")
        )
        set_localized_text(self.lbl_progress_details, "A release directory alone does not mean a compatible archive is available.")
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("Checking artifact…")
        self._artifact_check_worker = Worker(
            self._check_selected_release,
            version,
            verify_signature,
            proxy_url,
            allow_direct,
            use_system_proxy,
            self._artifact_check_cancel_event,
        )
        self._artifact_check_worker.set_cancel_event(self._artifact_check_cancel_event)
        self._artifact_check_worker.signals.finished.connect(self._on_links_checked)
        self._artifact_check_worker.signals.error.connect(self._on_artifact_check_error)
        self._artifact_check_worker.signals.cancelled.connect(self._on_artifact_check_cancelled)
        self.worker = self._artifact_check_worker
        self.thread_pool.start(self._artifact_check_worker)

    def _check_selected_release(
        self,
        version: str,
        verify_signature: bool = True,
        proxy_url: str | None = None,
        allow_direct: bool = False,
        use_system_proxy: bool = False,
        cancel_event: Event | None = None,
    ):
        links = get_bundle_links(
            version,
            require_signature=verify_signature,
            proxy_url=proxy_url,
            allow_direct=allow_direct,
            use_system_proxy=use_system_proxy,
            cancel_event=cancel_event,
        )
        return version, links, bool(verify_signature), proxy_url, bool(allow_direct)

    def _on_links_checked(self, data: str) -> None:
        self._artifact_check_worker = None
        self._artifact_check_cancel_event = None
        result = self._parse_result(data, tuple)
        version = str(result[0]) if len(result) >= 1 else ""
        links = result[1] if len(result) >= 2 and isinstance(result[1], list) else []
        verify_signature = bool(result[2]) if len(result) >= 3 else bool(CONFIG["verify_tor_signatures"])
        self._operation_route = (
            result[3] if len(result) >= 4 else None,
            bool(result[4]) if len(result) >= 5 else False,
        )
        already_installed = any(
            Path(path).name.endswith("-" + version) for path in self._verified_bundles_cache
        )
        if already_installed:
            self._set_busy(False)
            self._operation_route = None
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self.progress_bar.setFormat("Already installed")
            set_localized_text(self.lbl_status, 
                "Tor Expert Bundle {} is already installed on this device.".format(version)
            )
            set_localized_text(self.lbl_progress_details, 
                "No download was started. Select the installed bundle on the right to make it the default."
            )
            self._notify_if_page_inactive(
                "Tor bundle already installed",
                "The selected version is already installed. Reopen Bundles to choose it as the default.",
            )
            return
        if not links:
            self._set_busy(False)
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Unavailable")
            set_localized_text(self.lbl_status, 
                "{} has no compatible Expert Bundle{} for this OS/CPU.".format(
                    version, " with a listed detached signature" if verify_signature else ""
                )
            )
            message = (
                "The release directory exists, but TorProxy did not find the expected Expert Bundle archive "
                + ("and its matching .asc signature for this platform." if verify_signature else " for this platform.")
                + " No download was attempted."
            )
            self._notify_if_page_inactive(
                "No compatible bundle", message, "warning"
            )
            return
        from ui_.window.feedback import is_page_active

        if not is_page_active(self, self.parent_):
            # Artifact discovery is asynchronous. Do not open a download/trust
            # confirmation over another page after the user has navigated away.
            self._set_busy(False)
            self._operation_route = None
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("Ready to download")
            set_localized_text(
                self.lbl_status,
                "A compatible Tor Expert Bundle is available for {}.".format(version),
            )
            set_localized_text(
                self.lbl_progress_details,
                "Reopen Bundles and select this release to review the trust details and confirm the download.",
            )
            self._notify_if_page_inactive(
                "Compatible Tor bundle available",
                "Reopen Bundles and select the release to review the trust details and confirm its download.",
            )
            return

        bundle = links[0]
        if verify_signature:
            title = "Download and verify Tor bundle"
            trust_note = (
                "OpenPGP verification is enabled. The detached signature must match Tor's pinned signing key; "
                "installation stops if the check fails."
            )
        else:
            title = "Download Tor bundle (OpenPGP off)"
            trust_note = (
                "OpenPGP verification is disabled in Settings. TorProxy will use the official HTTPS host and "
                "safe archive checks, but will NOT authenticate the publisher's signature. This is less secure."
            )
        reply = QMessageBox.question(
            self, title,
            "Download the {} release for this device?\n\n{}\n\n{}".format(
                tor_version_channel(version), bundle, trust_note
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        self._set_busy(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Ready")
        if reply != QMessageBox.StandardButton.Yes:
            self._operation_route = None
            set_localized_text(self.lbl_status, "Download cancelled before starting.")
            return
        self._operation_route = None
        self._start_download(bundle, version, verify_signature)

    def _start_download(self, bundle: str, version: str, verify_signature: bool | None = None) -> None:
        if self._busy:
            return
        route = self._resolve_network_route("Tor bundle download")
        if route is None:
            return
        proxy_url, allow_direct = route
        use_system_proxy = proxy_url is None and not allow_direct
        verify_signature = bool(CONFIG["verify_tor_signatures"]) if verify_signature is None else bool(verify_signature)
        self.cancel_event = Event()
        self._last_download = (bundle, version, verify_signature)
        self._set_busy(True, cancellable=True, local_mutation=True)
        set_localized_text(self.lbl_status, "Preparing Tor bundle download…")
        set_localized_text(self.lbl_progress_details, 
            "Publisher signature will be checked before extraction."
            if verify_signature else
            "OpenPGP is off: HTTPS transport and safe extraction are used, but publisher identity is not authenticated."
        )
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFormat("Preparing…")
        self.worker = Worker(
            self.download_bundle, bundle, version, self.cancel_event,
            self.progress_event.emit, verify_signature, proxy_url, allow_direct, use_system_proxy
        )
        self.worker.signals.finished.connect(self._on_download_finished)
        self.worker.signals.error.connect(self._on_download_error)
        self.thread_pool.start(self.worker)

    def download_bundle(
        self,
        bundle: str,
        version: str,
        cancel_event: Event,
        progress_callback,
        verify_signature: bool = True,
        proxy_url: str | None = None,
        allow_direct: bool = False,
        use_system_proxy: bool = False,
    ):
        logger.info("Downloading Tor Expert Bundle %s (OpenPGP verification=%s)", bundle, verify_signature)
        archive = download_file(
            bundle, version, progress_callback=progress_callback, cancel_event=cancel_event,
            verify_signature=verify_signature, proxy_url=proxy_url, allow_direct=allow_direct,
            use_system_proxy=use_system_proxy,
        )
        if cancel_event.is_set():
            raise RuntimeError("Tor bundle installation was cancelled.")
        base_path = os.path.join(BUNDLE_DIR, os.path.basename(bundle).replace(".tar.gz", ""))
        extract_tar_gz_file(
            archive, base_path, progress_callback=progress_callback,
            cancel_event=cancel_event, version=version, verify_signature=verify_signature,
            proxy_url=proxy_url, allow_direct=allow_direct,
            use_system_proxy=use_system_proxy,
        )
        message = (
            "OpenPGP signature verified and bundle installed."
            if verify_signature else
            "Bundle installed over HTTPS only; OpenPGP signature was NOT checked."
        )
        progress_callback(BundleProgress(
            version, "install", "installation_complete", percentage=100, message=message,
        ))
        return (
            "Installed and OpenPGP-verified Tor Expert Bundle {}".format(bundle)
            if verify_signature else
            "Installed Tor Expert Bundle {} via HTTPS only; OpenPGP signature was NOT checked.".format(bundle)
        )

    def _on_progress(self, event: BundleProgress) -> None:
        if not isinstance(event, BundleProgress):
            logger.warning("Ignoring malformed Tor bundle progress event.")
            return
        labels = {
            "checking_verification_runtime": "Checking signature-verification runtime",
            "signature_verification_skipped": "OpenPGP signature check skipped (Settings)",
            "archive_downloaded_https_only": "Archive downloaded over HTTPS; signature not checked",
            "downloading_archive": "Downloading Tor archive",
            "downloading_signature": "Downloading detached signature",
            "downloading_signing_key": "Retrieving pinned-key material",
            "copying_local_archive": "Copying local Tor archive",
            "verifying_signature": "Verifying OpenPGP signature",
            "signature_verified": "Signature verified",
            "archive_validated": "Archive saved; installation pending",
            "extracting_archive": "Safely extracting archive",
            "installation_complete": "Installation complete",
            "already_verified": "Existing archive verified",
        }
        set_localized_text(self.lbl_status, labels.get(event.stage, event.message or event.stage.replace("_", " ").title()))
        self.lbl_status.setToolTip(event.message)
        if event.stage in {"checking_verification_runtime", "verifying_signature", "extracting_archive"}:
            self.btn_cancel.setEnabled(False)
            self.progress_bar.setRange(0, 0)
            self.progress_bar.setFormat(labels.get(event.stage, "Working…"))
        elif event.total_bytes and event.percentage is not None:
            self.btn_cancel.setEnabled(event.stage in {"downloading_archive", "downloading_signature", "downloading_signing_key"})
            self.progress_bar.setRange(0, 100)
            # A transfer reaching 100% is not installation success; the stage label remains explicit.
            self.progress_bar.setValue(min(99, max(0, event.percentage)))
            self.progress_bar.setFormat("{}%".format(min(99, max(0, event.percentage))))
        else:
            self.btn_cancel.setEnabled(event.stage in {"downloading_archive", "downloading_signature", "downloading_signing_key"})
            self.progress_bar.setRange(0, 0)
            self.progress_bar.setFormat("Receiving bytes…" if event.stage.startswith("downloading_") else "Working…")
        size_text = "{} received".format(self._format_bytes(event.bytes_received))
        if event.total_bytes:
            size_text += " / {}".format(self._format_bytes(event.total_bytes))
        else:
            size_text += " · total size unknown"
        details = [size_text]
        if event.speed_bytes_per_second:
            details.append("{}/s".format(self._format_bytes(event.speed_bytes_per_second)))
        if event.eta_seconds is not None and event.total_bytes:
            details.append("~{} remaining".format(self._format_duration(event.eta_seconds)))
        if event.message:
            details.append(event.message)
        set_localized_text(self.lbl_progress_details, " · ".join(details))

    @staticmethod
    def _format_bytes(value: float | int) -> str:
        amount = float(value)
        for unit in ("B", "KB", "MB", "GB"):
            if amount < 1024 or unit == "GB":
                return "{:.1f} {}".format(amount, unit)
            amount /= 1024
        return "{:.1f} GB".format(amount)

    @staticmethod
    def _format_duration(seconds: int) -> str:
        seconds = max(0, int(seconds))
        if seconds < 60:
            return "{}s".format(seconds)
        if seconds < 3600:
            return "{}m {}s".format(seconds // 60, seconds % 60)
        return "{}h {}m".format(seconds // 3600, (seconds % 3600) // 60)

    def cancel_operation(self) -> None:
        if self.cancel_event is not None:
            self.cancel_event.set()
            self.btn_cancel.setEnabled(False)
            set_localized_text(self.lbl_status, "Cancellation requested; waiting for the current network read to return.")
            set_localized_text(self.lbl_progress_details, "The partial archive will not be installed or marked as verified.")

    def _on_download_finished(self, message: str) -> None:
        self._set_busy(False)
        self.cancel_event = None
        self.btn_retry.hide()
        self.btn_gpg_help.hide()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.progress_bar.setFormat("Complete")
        set_localized_text(self.lbl_status, message)
        set_localized_text(self.lbl_progress_details, 
            "Detached OpenPGP signature checked against Tor's pinned key."
            if "OpenPGP-verified" in message else
            "Downloaded from the official HTTPS host and safely extracted; publisher signature was not checked."
        )
        self._operation_route = None
        self.refresh_version()
        self._update_install_state()
        self._notify_if_page_inactive(
            "Tor bundle installed",
            "The bundle is installed. Reopen Bundles to review its trust status and set it as the default before connecting.",
        )

    def _on_download_error(self, error: str) -> None:
        logger.error("Tor bundle download/verification failed: %s", error)
        self._set_busy(False)
        self.cancel_event = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Failed")
        message = str(error)
        if "cancelled" in message.lower():
            self._operation_route = None
            set_localized_text(self.lbl_status, "Operation cancelled. Temporary download files were removed; no bundle was installed.")
            set_localized_text(self.lbl_progress_details, message)
            self.btn_retry.setVisible(self._last_download is not None)
            return
        self._operation_route = None
        set_localized_text(self.lbl_status, "Download or installation failed. The bundle was not reported as installed.")
        set_localized_text(self.lbl_progress_details, message)
        self.btn_retry.setVisible(self._last_download is not None)
        if "gnupg" in message.lower() and any(
            term in message.lower() for term in ("could not be found", "could not be started", "install gnu")
        ):
            self.btn_gpg_help.show()
        self._notify_if_page_inactive(
            "Tor bundle operation failed",
            "The bundle was not installed. Reopen Bundles to inspect the error and retry.",
            "warning",
        )

    def _retry_last_download(self) -> None:
        if self._busy or self._last_download is None:
            return
        bundle, version, verify_signature = self._last_download
        self._start_download(bundle, version, verify_signature)

    def _open_gpg_setup(self) -> None:
        # Only opens the official project page after an explicit user click.
        QDesktopServices.openUrl(QUrl("https://gnupg.org/download/"))

