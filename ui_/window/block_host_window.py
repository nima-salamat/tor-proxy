"""Modern UI for blocked host rules."""
from __future__ import annotations

import qtawesome as qta
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config import CONFIG
from ui_.window.design import desktop_palette, host_rule_menu_styles, host_rule_styles
from ui_.window.dialogs import QMessageBox
from proxy import load_blocked, remove_blocked, add_to_blocked_hosts, get_blocked


class BlcokHostsWindow(QWidget):
    """Manage block rules with searchable list, clear empty states and safe deletion."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._parent = parent
        load_blocked()
        self._rule_icon_name = "fa6s.shield-halved"

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(10)

        heading = QHBoxLayout()
        self.page_icon = QLabel()
        self.page_icon.setObjectName("hostPageIcon")
        self.page_icon.setFixedSize(38, 38)
        self.page_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(self.page_icon)

        heading_text = QVBoxLayout()
        heading_text.setSpacing(3)
        title = QLabel("Blocked Hosts")
        title.setProperty("desktopRole", "title")
        subtitle = QLabel("Rules that prevent selected hosts from using the TorProxy route.")
        subtitle.setProperty("desktopRole", "subtitle")
        subtitle.setWordWrap(True)
        heading_text.addWidget(title)
        heading_text.addWidget(subtitle)
        heading.addLayout(heading_text, 1)
        self.rule_count = QLabel("0 rules")
        self.rule_count.setObjectName("hostRuleCount")
        heading.addWidget(self.rule_count, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(heading)

        self.search_box = QLineEdit(self)
        self.search_box.setObjectName("hostSearchBox")
        self.search_box.setPlaceholderText("Search blocked hosts…")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.addAction(
            qta.icon("fa6s.magnifying-glass", color="#8c98a8"),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search_box.textChanged.connect(self._filter_rules)
        root.addWidget(self.search_box)

        self.list_panel = QFrame(self)
        self.list_panel.setObjectName("hostListPanel")
        panel_layout = QVBoxLayout(self.list_panel)
        panel_layout.setContentsMargins(10, 10, 10, 10)
        panel_layout.setSpacing(8)
        self.hosts_list = QListWidget(self.list_panel)
        self.hosts_list.setObjectName("hostRulesList")
        self.hosts_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.hosts_list.setUniformItemSizes(True)
        self.hosts_list.setSpacing(3)
        self.hosts_list.setIconSize(self._icon_size())
        self.hosts_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.hosts_list.customContextMenuRequested.connect(self.show_context_menu)
        panel_layout.addWidget(self.hosts_list, 1)
        self.empty_hint = QLabel("No blocked hosts yet. Add a hostname below to create your first rule.")
        self.empty_hint.setObjectName("hostEmptyHint")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setWordWrap(True)
        panel_layout.addWidget(self.empty_hint)
        root.addWidget(self.list_panel, 1)

        add_panel = QFrame(self)
        add_panel.setObjectName("hostAddPanel")
        add_layout = QHBoxLayout(add_panel)
        add_layout.setContentsMargins(12, 10, 12, 10)
        add_layout.setSpacing(10)
        add_copy = QVBoxLayout()
        add_copy.setSpacing(2)
        add_title = QLabel("Add a host rule")
        add_title.setObjectName("hostAddTitle")
        add_desc = QLabel("Examples: *.ir, *.x.com, *-api.example.com; =host matches exactly.")
        add_desc.setProperty("desktopRole", "subtitle")
        add_desc.setWordWrap(True)
        add_copy.addWidget(add_title)
        add_copy.addWidget(add_desc)
        add_layout.addLayout(add_copy, 1)
        self.inp_host = QLineEdit(add_panel)
        self.inp_host.setObjectName("hostEntry")
        self.inp_host.setPlaceholderText("*.example.com or *-api.example.com")
        self.inp_host.setToolTip("host.com: host and subdomains; =host.com: exact host; *.host.com: subdomains only; *-api.host.com: wildcard within one DNS label.")
        self.inp_host.setClearButtonEnabled(True)
        self.inp_host.returnPressed.connect(self.add_to_list)
        add_layout.addWidget(self.inp_host, 1)
        self.btn_add = QPushButton("Add rule", add_panel)
        self.btn_add.setObjectName("hostPrimaryButton")
        self.btn_add.setIcon(qta.icon("fa6s.plus", color="#ffffff"))
        self.btn_add.clicked.connect(self.add_to_list)
        add_layout.addWidget(self.btn_add)
        root.addWidget(add_panel)

        self.status_label = QLabel("Changes are saved to the current host-rule list.")
        self.status_label.setObjectName("hostStatusLabel")
        root.addWidget(self.status_label)

        self.apply_theme(CONFIG["mode"])
        self._update_hosts_list()

    @staticmethod
    def _icon_size():
        from PySide6.QtCore import QSize
        return QSize(18, 18)

    def apply_theme(self, mode):
        p = desktop_palette(mode)
        self.setStyleSheet(host_rule_styles(p))
        self.page_icon.setPixmap(qta.icon(self._rule_icon_name, color=p.accent).pixmap(19, 19))
        self.btn_add.setIcon(qta.icon("fa6s.plus", color="#ffffff"))
        self._update_hosts_list_icons()

    def _update_hosts_list_icons(self):
        color = desktop_palette(CONFIG["mode"]).accent
        for index in range(self.hosts_list.count()):
            self.hosts_list.item(index).setIcon(qta.icon(self._rule_icon_name, color=color))

    def _update_hosts_list(self):
        self.hosts_list.clear()
        color = desktop_palette(CONFIG["mode"]).accent
        for host in get_blocked():
            self.hosts_list.addItem(QListWidgetItem(qta.icon(self._rule_icon_name, color=color), host))
        self._filter_rules(self.search_box.text() if hasattr(self, "search_box") else "")

    def _filter_rules(self, query):
        needle = str(query).strip().casefold()
        total = self.hosts_list.count()
        visible = 0
        for index in range(total):
            item = self.hosts_list.item(index)
            shown = needle in item.text().casefold()
            item.setHidden(not shown)
            visible += int(shown)
        self.rule_count.setText(f"{visible} / {total} rules" if needle else f"{total} rules")
        if total == 0:
            self.empty_hint.setText("No blocked hosts yet. Add a hostname below to create your first rule.")
            self.empty_hint.show()
        elif visible == 0:
            self.empty_hint.setText("No rules match this search. Try another hostname.")
            self.empty_hint.show()
        else:
            self.empty_hint.hide()

    def show_context_menu(self, pos):
        item = self.hosts_list.itemAt(pos)
        if item is None:
            return
        p = desktop_palette(CONFIG["mode"])
        menu = QMenu(self)
        menu.setStyleSheet(host_rule_menu_styles(p))
        remove_action = menu.addAction(qta.icon("fa6s.trash", color=p.danger), "Remove rule")
        chosen = menu.exec(self.hosts_list.mapToGlobal(pos))
        if chosen == remove_action:
            self._confirm_remove(item.text())

    def _confirm_remove(self, host):
        reply = QMessageBox.question(
            self, "Remove blocked host",
            f"Remove '{host}' from blocked hosts?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            remove_blocked(host)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Could not remove rule", str(exc))
            return
        self._update_hosts_list()
        self.status_label.setText(
            f"Removed {host}. Saved. New SOCKS5 and HTTP proxy connections use it immediately; System Tunnel reloads it on its next start."
        )

    def add_to_list(self):
        host = self.inp_host.text().strip()
        if not host:
            self.status_label.setText("Enter a hostname first.")
            self.inp_host.setFocus()
            return
        try:
            added = add_to_blocked_hosts(host)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Invalid host rule", str(exc))
            self.inp_host.setFocus()
            return
        if added:
            self._update_hosts_list()
            self.inp_host.clear()
            self.inp_host.setFocus()
            self.status_label.setText(
                f"Added {host}. Saved. New SOCKS5 and HTTP proxy connections use it immediately; System Tunnel loads it on its next start."
            )
        else:
            self.status_label.setText(f"{host} is already in the blocked-host list.")
