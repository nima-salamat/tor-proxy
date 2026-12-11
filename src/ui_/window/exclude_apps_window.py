"""Privacy UI for application-specific HTTP proxy and System Tunnel bypasses."""
from __future__ import annotations

import os
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import Qt, QSize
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
from ui_.window.dialogs import QMessageBox
from ui_.window.i18n import set_localized_text


class ExcludeAppsWindow(QWidget):
    """Select executables that should bypass TorProxy's HTTP proxy and/or TUN."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parent = parent
        self._loading = False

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
        heading_text.setSpacing(3)
        self.title_label = QLabel("Exclude Apps", self)
        self.title_label.setProperty("desktopRole", "title")
        self.subtitle_label = QLabel(
            "Choose which applications should connect directly instead of using TorProxy routing.",
            self,
        )
        self.subtitle_label.setProperty("desktopRole", "subtitle")
        self.subtitle_label.setWordWrap(True)
        heading_text.addWidget(self.title_label)
        heading_text.addWidget(self.subtitle_label)
        heading.addLayout(heading_text, 1)

        self.app_count = QLabel("0 apps", self)
        self.app_count.setObjectName("excludedAppsCount")
        heading.addWidget(self.app_count, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(heading)

        self.proxy_hint = QLabel(
            "Proxy: applies to local connections that use TorProxy's HTTP or SOCKS5 proxy. Apps using another proxy are unaffected.",
            self,
        )
        self.proxy_hint.setObjectName("excludedAppsHint")
        self.proxy_hint.setWordWrap(True)
        root.addWidget(self.proxy_hint)

        self.tunnel_hint = QLabel(
            "Tunnel: matches the executable path and takes effect the next time System Tunnel starts. A separate firewall policy may still block direct traffic.",
            self,
        )
        self.tunnel_hint.setObjectName("excludedAppsHint")
        self.tunnel_hint.setWordWrap(True)
        root.addWidget(self.tunnel_hint)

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
            QLabel#excludedAppsHint {{
                color: {palette.muted}; background: {palette.surface};
                border: 1px solid {palette.border}; border-radius: 7px;
                padding: 8px 10px; font-size: 9px;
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
        self.add_button.setIcon(qta.icon("fa6s.plus", color=palette.accent))
        self.remove_button.setIcon(qta.icon("fa6s.trash", color=palette.muted))

    def refresh(self):
        try:
            entries = load_app_exclusions()
        except ApplicationExclusionError as exc:
            self._loading = True
            self.table.setRowCount(0)
            self._loading = False
            self.app_count.setText("Unavailable")
            set_localized_text(self.status_label, str(exc))
            return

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
                "Saved. Existing proxy sessions for the changed app are disconnected so it reconnects using the new route. Restart System Tunnel to load tunnel exclusions."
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

        added = 0
        existing = 0
        errors = []
        try:
            known_paths = {
                os.path.normcase(os.path.realpath(entry["path"]))
                for entry in load_app_exclusions()
            }
        except ApplicationExclusionError as exc:
            QMessageBox.warning(self, "Could not load application exclusions", str(exc))
            return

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
        try:
            save_app_exclusions(entries)
        except (ApplicationExclusionError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not save application exclusions", str(exc))
            self.refresh()
            return
        self.status_label.setText(
            "Saved. Existing proxy sessions for the changed app are disconnected so it reconnects using the new route. Restart System Tunnel to load tunnel exclusions."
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
        try:
            remove_app_exclusion(path)
        except (ApplicationExclusionError, OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not remove application", str(exc))
            return
        self.refresh()
