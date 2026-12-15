"""Privacy UI for application-specific HTTP proxy and System Tunnel bypasses."""
from __future__ import annotations

import os
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import Qt, QSize, QThreadPool
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config import CONFIG
from torproxy.app_exclusions import (
    ApplicationExclusionError,
    load_app_exclusions,
    remove_app_exclusion,
    save_app_exclusions,
    upsert_app_exclusion,
)
from ui_.window.design import desktop_palette
from ui_.window.dialogs import QMessageBox, _FramelessDialog
from ui_.window.i18n import set_localized_text
from ui_.worker.worker import Worker


class ExcludeAppsHelpDialog(_FramelessDialog):
    """Compact, theme-aware explanation of the two independent routing options."""

    def __init__(self, parent=None):
        palette = desktop_palette(CONFIG["mode"])
        super().__init__(
            parent,
            "Exclude Apps Help",
            "fa6s.circle-question",
            palette.accent,
            width=520,
        )
        sections = (
            (
                "Bypass Proxy",
                "Only connections using TorProxy's local HTTP or SOCKS5 proxy are affected. TorProxy checks the selected process against the live local socket; if it cannot verify the process, it keeps the normal Tor route. A different proxy endpoint is not affected. Existing proxy sessions are closed when the rule changes so the app reconnects with the selected policy.",
            ),
            (
                "Bypass Tunnel",
                "The selected executable path is added to System Tunnel's direct route. Changes are saved immediately; when the tunnel is active, TorProxy asks before restarting only the tunnel. Tor and the HTTP proxy remain running, but active tunnel connections are interrupted briefly.",
            ),
            (
                "Important",
                "Within TorProxy's HTTP/SOCKS routes, Blocked Hosts take priority over Exclude Hosts and Bypass Proxy. Onion destinations stay on Tor through the proxy even if a direct-exclusion rule would otherwise match. Bypass Tunnel is different: it sends that process outside System Tunnel entirely, so Tunnel host rules cannot inspect or block that process. Do not enable it for applications whose traffic must follow or be restricted by Tunnel host rules. A separate OS firewall or VPN policy may still restrict direct access.",
            ),
        )
        for heading, description in sections:
            section = QFrame(self.body_host)
            section.setObjectName("excludeAppsHelpSection")
            layout = QVBoxLayout(section)
            layout.setContentsMargins(11, 9, 11, 9)
            layout.setSpacing(4)
            title = QLabel(heading, section)
            title.setObjectName("excludeAppsHelpHeading")
            detail = QLabel(description, section)
            detail.setObjectName("excludeAppsHelpText")
            detail.setWordWrap(True)
            detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(title)
            layout.addWidget(detail)
            self.body_layout.addWidget(section)

        self.setStyleSheet(self.styleSheet() + f"""
            QFrame#excludeAppsHelpSection {{
                background: {palette.field};
                border: 1px solid {palette.border};
                border-radius: 8px;
            }}
            QLabel#excludeAppsHelpHeading {{
                color: {palette.accent};
                background: transparent;
                font-size: 9pt;
                font-weight: 750;
            }}
            QLabel#excludeAppsHelpText {{
                color: {palette.text};
                background: transparent;
                font-size: 8.5pt;
            }}
        """)
        self.add_footer_spacer()
        self.add_button("Done", primary=True, callback=self.accept)
        self.adjustSize()
        self._remember_preferred_size()


class ExcludeAppsWindow(QWidget):
    """Select executables that should bypass TorProxy's HTTP proxy and/or TUN."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parent = parent
        self._loading = False
        self._saved_entries: list[dict[str, object]] = []
        self._tunnel_restart_pool = QThreadPool(self)
        self._tunnel_restart_pool.setMaxThreadCount(1)
        self._tunnel_restart_worker = None
        self._tunnel_restart_home = None

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(10)

        heading = QHBoxLayout()
        self.page_icon = QLabel(self)
        self.page_icon.setObjectName("excludedAppsIcon")
        self.page_icon.setFixedSize(38, 38)
        self.page_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(self.page_icon)

        heading_text = QVBoxLayout()
        heading_text.setSpacing(0)
        self.title_label = QLabel("Exclude Apps", self)
        self.title_label.setProperty("desktopRole", "title")
        heading_text.addWidget(self.title_label)
        heading.addLayout(heading_text, 1)

        self.help_button = QPushButton(self)
        self.help_button.setObjectName("excludedAppsHelpButton")
        self.help_button.setFixedSize(30, 30)
        self.help_button.setIconSize(QSize(16, 16))
        self.help_button.setToolTip("Explain application exclusions")
        self.help_button.setAccessibleName("Exclude Apps Help")
        self.help_button.clicked.connect(self._show_help)
        heading.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)

        self.app_count = QLabel("0 apps", self)
        self.app_count.setObjectName("excludedAppsCount")
        heading.addWidget(self.app_count, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(heading)

        self.table = QTableWidget(0, 3, self)
        self.table.setObjectName("excludedAppsTable")
        self.table.setHorizontalHeaderLabels(
            ["Application", "Bypass Proxy", "Bypass Tunnel"]
        )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(56)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setMinimumHeight(190)
        self.table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.table, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.add_button = QPushButton("Add application…", self)
        self.add_button.setObjectName("excludedAppsPrimaryButton")
        self.add_button.setIcon(qta.icon("fa6s.plus"))
        self.add_button.clicked.connect(self.add_applications)
        actions.addWidget(self.add_button)
        self.remove_button = QPushButton("Remove selected", self)
        self.remove_button.setObjectName("excludedAppsSecondaryButton")
        self.remove_button.setIcon(qta.icon("fa6s.trash"))
        self.remove_button.clicked.connect(self.remove_selected)
        self.remove_button.setEnabled(False)
        actions.addWidget(self.remove_button)
        actions.addStretch(1)
        root.addLayout(actions)

        self.table.itemSelectionChanged.connect(
            lambda: self.remove_button.setEnabled(self.table.currentRow() >= 0)
        )
        self.status_label = QLabel(
            "No application exclusions have been configured.", self
        )
        self.status_label.setObjectName("excludedAppsStatus")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.apply_theme(CONFIG["mode"])
        self.refresh()

    def apply_theme(self, mode):
        palette = desktop_palette(mode)
        self.setStyleSheet(f"""
            QLabel#excludedAppsCount {{
                color: {palette.accent}; background: {palette.field};
                border: 1px solid {palette.border}; border-radius: 7px;
                padding: 4px 8px; font-size: 9px; font-weight: 750;
            }}
            QPushButton#excludedAppsHelpButton {{
                color: {palette.muted}; background: {palette.surface};
                border: 1px solid {palette.border}; border-radius: 15px;
                padding: 0;
            }}
            QPushButton#excludedAppsHelpButton:hover {{
                color: {palette.accent}; background: {palette.hover};
                border-color: {palette.accent};
            }}
            QLabel#excludedAppsStatus {{
                color: {palette.muted}; background: transparent;
                font-size: 9px; padding: 2px 1px;
            }}
            QTableWidget#excludedAppsTable {{
                color: {palette.text}; background: {palette.surface};
                alternate-background-color: {palette.field};
                border: 1px solid {palette.border}; border-radius: 8px;
                selection-background-color: {palette.selected};
                selection-color: {palette.text};
                outline: none;
            }}
            QTableWidget#excludedAppsTable::item {{
                padding: 7px 8px; border: none;
            }}
            QTableWidget#excludedAppsTable::item:selected {{
                background: {palette.selected};
            }}
            QHeaderView::section {{
                color: {palette.muted}; background: {palette.header};
                border: none; border-bottom: 1px solid {palette.border};
                padding: 8px 7px; font-size: 9px; font-weight: 700;
            }}
            QPushButton#excludedAppsPrimaryButton,
            QPushButton#excludedAppsSecondaryButton {{
                min-height: 32px; padding: 0 11px; border: 1px solid {palette.border};
                border-radius: 7px; background: {palette.surface};
                color: {palette.text}; font-weight: 650;
            }}
            QPushButton#excludedAppsPrimaryButton {{
                color: {palette.accent}; border-color: {palette.accent};
            }}
            QPushButton#excludedAppsPrimaryButton:hover,
            QPushButton#excludedAppsSecondaryButton:hover {{
                background: {palette.hover};
            }}
            QPushButton:disabled {{ color: {palette.disabled}; }}
        """)
        self.page_icon.setPixmap(
            qta.icon("fa6s.list-check", color=palette.accent).pixmap(QSize(20, 20))
        )
        self.help_button.setIcon(qta.icon("fa6s.circle-question", color=palette.muted))
        self.add_button.setIcon(qta.icon("fa6s.plus", color=palette.accent))
        self.remove_button.setIcon(qta.icon("fa6s.trash", color=palette.muted))

    def _show_help(self):
        """Show routing details in the application's shared frameless dialog."""
        ExcludeAppsHelpDialog(self).exec()

    def refresh(self):
        try:
            entries = load_app_exclusions()
        except ApplicationExclusionError as exc:
            self._loading = True
            self.table.setRowCount(0)
            self._loading = False
            self._saved_entries = []
            self.app_count.setText("Unavailable")
            set_localized_text(self.status_label, str(exc))
            return

        self._saved_entries = [dict(entry) for entry in entries]
        self._loading = True
        self.table.setRowCount(0)
        for entry in entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            path = entry["path"]
            application = QTableWidgetItem(Path(path).name or path)
            application.setData(Qt.ItemDataRole.UserRole, path)
            application.setToolTip(path)
            application.setFlags(
                Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            )
            self.table.setItem(row, 0, application)

            for column, enabled in (
                (1, entry["bypass_proxy"]),
                (2, entry["bypass_tunnel"]),
            ):
                option = QTableWidgetItem()
                option.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                option.setCheckState(
                    Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked
                )
                option.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, option)
            self.table.setRowHeight(row, 56)
        self._loading = False
        self.app_count.setText(f"{len(entries)} apps")
        self.remove_button.setEnabled(self.table.currentRow() >= 0)
        if entries:
            self.status_label.setText(
                "Saved. Existing proxy sessions for changed apps are disconnected to use the new route. Tunnel exclusions are applied after an accepted tunnel restart or its next start."
            )
        else:
            self.status_label.setText(
                "No application exclusions have been configured."
            )

    def add_applications(self):
        if os.name == "nt":
            file_filter = "Application executables (*.exe *.com)"
        else:
            file_filter = "Executable files (*)"
        paths, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            "Select application executables",
            str(Path.home()),
            file_filter,
        )
        if not paths:
            return

        try:
            previous_entries = load_app_exclusions()
        except ApplicationExclusionError as exc:
            QMessageBox.warning(self, "Could not load application exclusions", str(exc))
            return

        known_paths = {
            os.path.normcase(os.path.realpath(entry["path"]))
            for entry in previous_entries
        }
        added = 0
        existing = 0
        errors = []
        for path in paths:
            try:
                key = os.path.normcase(os.path.realpath(path))
                if key in known_paths:
                    existing += 1
                    continue
                created, _entries = upsert_app_exclusion(
                    path,
                    bypass_proxy=True,
                    bypass_tunnel=True,
                )
                added += int(created)
                known_paths.add(key)
            except (ApplicationExclusionError, OSError, ValueError) as exc:
                errors.append(f"{Path(path).name}: {exc}")

        try:
            current_entries = load_app_exclusions()
        except ApplicationExclusionError as exc:
            QMessageBox.warning(self, "Could not reload application exclusions", str(exc))
            self.refresh()
            return

        self.refresh()
        if errors:
            QMessageBox.warning(
                self,
                "Some applications could not be added",
                "\n".join(errors[:8]),
            )
        elif added:
            message = (
                f"Added {added} application(s). Both bypass options are enabled by default; "
                "change either checkbox independently."
            )
            if existing:
                message += f" {existing} already existed and kept its current options."
            self.status_label.setText(message)
        elif existing:
            self.status_label.setText(
                f"{existing} selected application(s) already existed; their current options were kept."
            )
        if added:
            self._apply_policy_change(previous_entries, current_entries)

    def _on_item_changed(self, _item):
        if self._loading:
            return
        entries = []
        for row in range(self.table.rowCount()):
            application = self.table.item(row, 0)
            proxy_option = self.table.item(row, 1)
            tunnel_option = self.table.item(row, 2)
            if application is None or proxy_option is None or tunnel_option is None:
                continue
            entries.append({
                "path": str(application.data(Qt.ItemDataRole.UserRole) or ""),
                "bypass_proxy": proxy_option.checkState() == Qt.CheckState.Checked,
                "bypass_tunnel": tunnel_option.checkState() == Qt.CheckState.Checked,
            })
        previous_entries = [dict(entry) for entry in self._saved_entries]
        try:
            current_entries = save_app_exclusions(entries)
        except (ApplicationExclusionError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not save application exclusions", str(exc))
            self.refresh()
            return
        self._saved_entries = [dict(entry) for entry in current_entries]
        self._apply_policy_change(previous_entries, current_entries)

    @staticmethod
    def _entries_by_path(entries):
        return {
            os.path.normcase(os.path.realpath(entry["path"])): dict(entry)
            for entry in entries
        }

    def _apply_policy_change(self, previous_entries, current_entries):
        """Apply changed app routes to live proxy sessions and, with approval, the TUN."""
        previous = self._entries_by_path(previous_entries)
        current = self._entries_by_path(current_entries)
        tunnel_changed = False

        for key in set(previous) | set(current):
            old = previous.get(key)
            new = current.get(key)
            old_proxy = bool(old and old.get("bypass_proxy"))
            new_proxy = bool(new and new.get("bypass_proxy"))
            old_tunnel = bool(old and old.get("bypass_tunnel"))
            new_tunnel = bool(new and new.get("bypass_tunnel"))
            if old_proxy != new_proxy:
                entry = old or new
                # save_app_exclusions() notifies the live HTTP and SOCKS listeners;
                # those listeners close only this application's existing sessions.
                self.status_label.setText(
                    "Saved. Existing proxy sessions for the changed app are being reconnected using the new route."
                )
            if old_tunnel != new_tunnel:
                tunnel_changed = True

        if tunnel_changed:
            self._offer_live_tunnel_restart()

    def _offer_live_tunnel_restart(self):
        settings_window = self._parent
        application_window = getattr(settings_window, "_parent", None)
        home = getattr(application_window, "proxyWidget", None)
        manager = getattr(home, "system_tunnel_manager", None)
        if manager is None:
            self.status_label.setText(
                "Saved. System Tunnel will load the new application exclusions the next time it starts."
            )
            return

        try:
            state = manager.status()
        except Exception as exc:
            self.status_label.setText(
                f"Saved, but the active tunnel state could not be checked: {exc}"
            )
            return

        if not state.get("active"):
            if not state.get("verified", True):
                self.status_label.setText(
                    "Saved, but System Tunnel state is not verified. Inspect tunnel recovery before restarting it."
                )
            else:
                self.status_label.setText(
                    "Saved. System Tunnel will load the new application exclusions the next time it starts."
                )
            return
        if not state.get("verified"):
            self.status_label.setText(
                "Saved, but the active System Tunnel could not be verified. No automatic restart was attempted."
            )
            return

        if (
            getattr(home, "_system_tunnel_busy", False)
            or getattr(home, "_stopping", False)
            or getattr(home, "_connect_operation_busy", False)
            or self._tunnel_restart_worker is not None
        ):
            self.status_label.setText(
                "Saved. A Tor or tunnel operation is already running; restart System Tunnel after it finishes to apply this change."
            )
            return

        reply = QMessageBox.question(
            self,
            "Apply application exclusions to System Tunnel now?",
            "System Tunnel is active. Restart only the tunnel now to apply the updated application rules? Existing tunnel connections will be interrupted briefly; Tor and the HTTP proxy will stay running.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            self.status_label.setText(
                "Saved. The new Tunnel exclusions will apply the next time System Tunnel starts."
            )
            return

        tor = getattr(home, "tor", None)
        try:
            socks_port = int(getattr(tor, "socks_port", 0) or 0)
        except (TypeError, ValueError, OverflowError):
            socks_port = 0
        tor_path = str(getattr(tor, "tor_path", "") or "")
        lyrebird_path = str(getattr(tor, "lyrebird_path", "") or "")
        tor_executables = [
            path for path in (tor_path, lyrebird_path)
            if path and Path(path).is_file()
        ]
        if (
            not 1 <= socks_port <= 65535
            or not tor_path
            or not Path(tor_path).is_file()
            or not tor_executables
        ):
            self.status_label.setText(
                "Saved, but Tor's verified SOCKS endpoint or executable paths are unavailable. Restart the tunnel manually after Tor is ready."
            )
            return

        home._system_tunnel_busy = True
        self._tunnel_restart_home = home
        self.status_label.setText(
            "Restarting System Tunnel to apply the new application exclusions…"
        )
        worker = Worker(
            self._restart_system_tunnel_worker,
            manager,
            int(socks_port),
            tor_executables,
        )
        worker.signals.finished.connect(self._on_tunnel_restart_finished)
        worker.signals.error.connect(self._on_tunnel_restart_failed)
        worker.signals.cancelled.connect(self._on_tunnel_restart_failed)
        self._tunnel_restart_worker = worker
        self._tunnel_restart_pool.start(worker)

    @staticmethod
    def _restart_system_tunnel_worker(manager, socks_port, tor_executables):
        state = manager.status()
        if not state.get("active") or not state.get("verified"):
            raise RuntimeError(
                str(state.get("detail") or "System Tunnel is no longer active and verified.")
            )

        stop_detail = manager.stop()
        try:
            start_detail = manager.start(
                socks_port,
                tor_executables=tor_executables,
            )
        except Exception as exc:
            raise RuntimeError(
                "System Tunnel was stopped, but could not be restarted with the new application rules. "
                f"Tor and the HTTP proxy remain running. Details: {exc}"
            ) from exc
        return f"{stop_detail} {start_detail} Application exclusions are now active."

    def _finish_tunnel_restart(self):
        home = self._tunnel_restart_home
        self._tunnel_restart_home = None
        self._tunnel_restart_worker = None
        if home is not None:
            home._system_tunnel_busy = False
            refresh_hint = getattr(home, "_update_tunnel_hint", None)
            if callable(refresh_hint):
                refresh_hint()

    def _on_tunnel_restart_finished(self, result):
        self._finish_tunnel_restart()
        self.status_label.setText(str(result))
        settings_window = self._parent
        application_window = getattr(settings_window, "_parent", None)
        home = getattr(application_window, "proxyWidget", None)
        logs = getattr(home, "logs_widget", None)
        if logs is not None:
            logs.update_log(str(result), level="success")

    def _on_tunnel_restart_failed(self, detail):
        self._finish_tunnel_restart()
        message = f"System Tunnel could not apply the new application rules: {detail}"
        self.status_label.setText(message)
        settings_window = self._parent
        application_window = getattr(settings_window, "_parent", None)
        home = getattr(application_window, "proxyWidget", None)
        logs = getattr(home, "logs_widget", None)
        if logs is not None:
            logs.update_log(message, level="error")
        from ui_.window.feedback import notify_if_page_inactive

        notify_if_page_inactive(
            self,
            application_window,
            "System Tunnel could not apply application rules",
            "Application exclusions were saved, but the tunnel could not be restarted. Reopen Exclude Apps or the Event Log to review the details.",
            "warning",
        )

    def remove_selected(self):
        row = self.table.currentRow()
        if row < 0:
            return
        application = self.table.item(row, 0)
        if application is None:
            return
        path = str(application.data(Qt.ItemDataRole.UserRole) or "")
        reply = QMessageBox.question(
            self,
            "Remove excluded application",
            "Remove this application from application exclusions?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        previous_entries = [dict(entry) for entry in self._saved_entries]
        try:
            current_entries = remove_app_exclusion(path)
        except (ApplicationExclusionError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not remove application", str(exc))
            return
        self.refresh()
        self._apply_policy_change(previous_entries, current_entries)
