"""Dedicated in-app keyboard-shortcuts page."""
from __future__ import annotations

from contextlib import nullcontext

import qtawesome as qta
from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QPushButton,
    QDialog,
    QVBoxLayout,
    QWidget,
)

from config import CONFIG
from ui_.window.dialogs import QMessageBox, ShortcutCaptureDialog
from ui_.window.i18n import get_language_manager


class ShortcutsWindow(QWidget):
    """Explain app shortcuts with keycap controls, not a text message box."""

    def __init__(self, parent=None):
        super().__init__(parent)
        # The main application stays LTR, but this page follows the reading
        # direction of its current language.
        self.setLayoutDirection(self._page_layout_direction())
        self._parent = parent
        self._shortcut_rows = []
        self._icon_specs = []
        self._global_shortcut_row = None
        self._global_shortcut_key_layout = None
        self._global_shortcut_key_caps = []
        self._direction_refresh_pending = False

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 22)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setDirection(QHBoxLayout.Direction.LeftToRight)
        header.setSpacing(14)

        self.page_icon = QLabel(self)
        self.page_icon.setObjectName("shortcutsPageIcon")
        self.page_icon.setFixedSize(50, 50)
        self.page_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.page_icon)

        title_column = QVBoxLayout()
        title_column.setSpacing(4)
        self.page_title = QLabel("Keyboard shortcuts", self)
        self.page_title.setObjectName("shortcutsPageTitle")
        self.page_subtitle = QLabel(
            "A quick reference for navigating TorProxy and controlling the application.",
            self,
        )
        self.page_subtitle.setObjectName("shortcutsPageSubtitle")
        self.page_subtitle.setWordWrap(True)
        title_column.addWidget(self.page_title)
        title_column.addWidget(self.page_subtitle)
        header.addLayout(title_column, 1)

        self.f1_hint = QLabel("F1  ·  SHORTCUTS", self)
        self.f1_hint.setObjectName("shortcutsHeaderHint")
        self.f1_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(self.f1_hint, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header)

        separator = QFrame(self)
        separator.setObjectName("shortcutsDivider")
        separator.setFrameShape(QFrame.Shape.HLine)
        separator.setFixedHeight(1)
        root.addWidget(separator)

        scroll = QScrollArea(self)
        scroll.setObjectName("shortcutsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        # Keep the scrollbar on the physical right edge even when page content is RTL.
        scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        content.setObjectName("shortcutsContent")
        content.setLayoutDirection(self._page_layout_direction())
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 8, 0)
        self.content_layout.setSpacing(2)

        self._add_category(
            "NAVIGATION",
            [
                ("Home", "Open the connection dashboard", ("Ctrl", "H"), "fa6s.house"),
                ("Settings", "Configure Tor and application behavior", ("Ctrl", "S"), "fa6s.gear"),
                ("Block Host", "Manage blocked host rules", ("Ctrl", "B"), "fa6s.shield-halved"),
                ("Exclude Host", "Manage bypass rules", ("Ctrl", "E"), "fa6s.route"),
                ("Bundles", "Browse Tor releases and local bundles", ("Ctrl", "U"), "fa6s.boxes-stacked"),
                ("Keyboard shortcuts", "Open this reference page", ("F1",), "fa6s.keyboard"),
            ],
        )
        self._add_category(
            "APPLICATION",
            [
                ("Exit TorProxy", "Confirm and close the application", ("Ctrl", "Q"), "fa6s.right-from-bracket"),
            ],
        )
        self._add_category(
            "GLOBAL",
            [
                (
                    "Show / hide TorProxy",
                    "Toggle the main window from anywhere. This shortcut is configurable.",
                    tuple(str(CONFIG["global_shortcut"]).split("+")),
                    "fa6s.eye",
                ),
            ],
        )
        self.content_layout.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        self.footer_label = QLabel(
            "Navigation shortcuts work while TorProxy is focused.  {} is global on Windows.".format(
                CONFIG["global_shortcut"]
            ),
            self,
        )
        self.footer_label.setObjectName("shortcutsFooter")
        self.footer_label.setWordWrap(True)
        root.addWidget(self.footer_label)

        self.apply_theme(CONFIG["mode"])
        self._install_layout_direction_guards()
        self.refresh_localized_geometry()

    def _is_persian_language(self):
        app = QApplication.instance()
        manager = get_language_manager(app)
        return bool(manager is not None and manager.language == "fa")

    def _page_layout_direction(self):
        return (
            Qt.LayoutDirection.RightToLeft
            if self._is_persian_language()
            else Qt.LayoutDirection.LeftToRight
        )

    def _horizontal_layout_direction(self):
        return (
            QBoxLayout.Direction.RightToLeft
            if self._is_persian_language()
            else QBoxLayout.Direction.LeftToRight
        )

    def _install_layout_direction_guards(self):
        """Refresh this page when its language or inherited direction changes."""
        for widget in [self, *self.findChildren(QWidget)]:
            widget.installEventFilter(self)

    def _schedule_direction_refresh(self):
        if self._direction_refresh_pending:
            return
        self._direction_refresh_pending = True
        QTimer.singleShot(0, self._finish_direction_refresh)

    def _finish_direction_refresh(self):
        self._direction_refresh_pending = False
        self.refresh_localized_geometry()

    def eventFilter(self, watched, event):
        if event.type() in (
            QEvent.Type.LayoutDirectionChange,
            QEvent.Type.ParentChange,
        ):
            self._schedule_direction_refresh()
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_direction_refresh()

    def _lock_layout_directions(self, layout):
        """Apply the page direction while keeping key names LTR."""
        if isinstance(layout, QHBoxLayout):
            is_ltr_layout = layout.objectName() in {
                "shortcutsKeycapsLayout",
                "shortcutsRowContentLayout",
                "shortcutsRowLayout",
                "shortcutsRowActionsLayout",
            }
            layout.setDirection(
                QBoxLayout.Direction.LeftToRight
                if is_ltr_layout
                else self._horizontal_layout_direction()
            )
        elif isinstance(layout, QVBoxLayout):
            layout.setDirection(QBoxLayout.Direction.TopToBottom)

        for index in range(layout.count()):
            item = layout.itemAt(index)
            child_layout = item.layout()
            if child_layout is not None:
                self._lock_layout_directions(child_layout)
                continue
            child_widget = item.widget()
            if child_widget is not None:
                is_keycap = child_widget.objectName() == "shortcutsKeycap"
                is_plus = child_widget.objectName() == "shortcutsPlus"
                child_widget.setLayoutDirection(
                    Qt.LayoutDirection.LeftToRight
                    if is_keycap or is_plus
                    else self._page_layout_direction()
                )
                widget_layout = child_widget.layout()
                if widget_layout is not None:
                    self._lock_layout_directions(widget_layout)

    def refresh_localized_geometry(self):
        """Use RTL rows in Persian and LTR rows in English."""
        direction = self._page_layout_direction()
        horizontal = self._horizontal_layout_direction()
        is_rtl = direction == Qt.LayoutDirection.RightToLeft
        self.setLayoutDirection(direction)

        root_layout = self.layout()
        if root_layout is not None:
            self._lock_layout_directions(root_layout)

        scroll = self.findChild(QScrollArea, "shortcutsScroll")
        if scroll is not None:
            scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            scroll_content = scroll.widget()
            if scroll_content is not None:
                scroll_content.setLayoutDirection(direction)

        self.page_title.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            if is_rtl
            else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.page_subtitle.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            if is_rtl
            else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.footer_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            if is_rtl
            else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )

        for row, _key_caps in self._shortcut_rows:
            # Keep every physical row LTR; explicitly order its two groups so
            # Qt cannot mirror a nested RTL layout a second time.
            row.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            row_layout = row.layout()
            content_widget = row.findChild(QWidget, "shortcutsRowContent")
            actions_widget = row.findChild(QWidget, "shortcutsRowActions")
            if row_layout is not None:
                row_layout.setDirection(QBoxLayout.Direction.LeftToRight)

            if content_widget is not None:
                content_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                content_layout = content_widget.layout()
                icon = content_widget.findChild(QLabel, "shortcutsRowIcon")
                copy_layout = content_widget.findChild(QVBoxLayout, "shortcutsRowCopyLayout")
                if content_layout is not None and icon is not None and copy_layout is not None:
                    content_layout.setDirection(QBoxLayout.Direction.LeftToRight)
                    content_layout.removeWidget(icon)
                    content_layout.removeItem(copy_layout)
                    if is_rtl:
                        content_layout.addLayout(copy_layout, 1)
                        content_layout.addWidget(
                            icon, 0, Qt.AlignmentFlag.AlignVCenter
                        )
                    else:
                        content_layout.addWidget(
                            icon, 0, Qt.AlignmentFlag.AlignVCenter
                        )
                        content_layout.addLayout(copy_layout, 1)

            if actions_widget is not None:
                actions_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                actions_layout = actions_widget.layout()
                if actions_layout is not None:
                    actions_layout.setDirection(QBoxLayout.Direction.LeftToRight)

            if row_layout is not None and content_widget is not None and actions_widget is not None:
                row_layout.removeWidget(content_widget)
                row_layout.removeWidget(actions_widget)
                if is_rtl:
                    row_layout.addWidget(actions_widget, 0)
                    row_layout.addWidget(content_widget, 1)
                else:
                    row_layout.addWidget(content_widget, 1)
                    row_layout.addWidget(actions_widget, 0)
                row_layout.invalidate()

            for object_name in ("shortcutsRowTitle", "shortcutsRowDescription"):
                label = row.findChild(QLabel, object_name)
                if label is not None:
                    label.setAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                        if is_rtl
                        else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                    )

            key_layout = row.findChild(QHBoxLayout, "shortcutsKeycapsLayout")
            if key_layout is not None:
                key_layout.setDirection(QBoxLayout.Direction.LeftToRight)
            for keycap in row.findChildren(QLabel, "shortcutsKeycap"):
                keycap.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                keycap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            for plus in row.findChildren(QLabel, "shortcutsPlus"):
                plus.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                plus.setAlignment(Qt.AlignmentFlag.AlignCenter)

        for category in self.findChildren(QLabel, "shortcutsCategory"):
            category.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                if is_rtl
                else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )

        if root_layout is not None:
            root_layout.invalidate()
            root_layout.activate()
        for row, _key_caps in self._shortcut_rows:
            row_layout = row.layout()
            if row_layout is not None:
                row_layout.invalidate()
                row_layout.activate()
        self.updateGeometry()

    def _add_category(self, heading, entries):
        category = QLabel(heading, self)
        category.setObjectName("shortcutsCategory")
        self.content_layout.addWidget(category)
        for title, description, keys, icon_name in entries:
            row = QFrame(self)
            row.setObjectName("shortcutsRow")
            # Prevent the row widget's RTL mirroring from cancelling its layout direction.
            row.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            layout = QHBoxLayout(row)
            layout.setObjectName("shortcutsRowLayout")
            # The physical order is applied explicitly for each language below.
            layout.setDirection(QBoxLayout.Direction.LeftToRight)
            layout.setContentsMargins(8, 9, 8, 9)
            layout.setSpacing(12)

            # The icon and copy form one group; its direction follows the UI
            # language so Persian puts the icon at the far right of the text.
            content_widget = QWidget(row)
            content_widget.setObjectName("shortcutsRowContent")
            # The inner group stays LTR; its child order is flipped for Persian
            # so the icon sits on the far right of the copy.
            content_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            content_layout = QHBoxLayout(content_widget)
            content_layout.setObjectName("shortcutsRowContentLayout")
            content_layout.setDirection(QBoxLayout.Direction.LeftToRight)
            content_layout.setContentsMargins(0, 0, 0, 0)
            content_layout.setSpacing(12)

            icon_label = QLabel(content_widget)
            icon_label.setObjectName("shortcutsRowIcon")
            icon_label.setFixedSize(24, 24)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            content_layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignVCenter)
            self._icon_specs.append((icon_label, icon_name))

            copy = QVBoxLayout()
            copy.setObjectName("shortcutsRowCopyLayout")
            copy.setContentsMargins(0, 0, 0, 0)
            copy.setSpacing(2)
            name_label = QLabel(title, content_widget)
            name_label.setObjectName("shortcutsRowTitle")
            name_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                if self._is_persian_language()
                else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            desc_label = QLabel(description, content_widget)
            desc_label.setObjectName("shortcutsRowDescription")
            desc_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                if self._is_persian_language()
                else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            desc_label.setWordWrap(True)
            copy.addWidget(name_label)
            copy.addWidget(desc_label)
            content_layout.addLayout(copy, 1)
            layout.addWidget(content_widget, 1)

            actions_widget = QWidget(row)
            actions_widget.setObjectName("shortcutsRowActions")
            actions_widget.setLayoutDirection(self._page_layout_direction())
            actions_layout = QHBoxLayout(actions_widget)
            actions_layout.setObjectName("shortcutsRowActionsLayout")
            actions_layout.setDirection(QBoxLayout.Direction.LeftToRight)
            actions_layout.setContentsMargins(0, 0, 0, 0)
            actions_layout.setSpacing(4)

            key_layout = QHBoxLayout()
            key_layout.setObjectName("shortcutsKeycapsLayout")
            key_layout.setDirection(QBoxLayout.Direction.LeftToRight)
            key_layout.setContentsMargins(0, 0, 0, 0)
            key_layout.setSpacing(4)
            key_caps = []
            for index, key in enumerate(keys):
                if index:
                    plus = QLabel("+", actions_widget)
                    plus.setObjectName("shortcutsPlus")
                    plus.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    key_layout.addWidget(plus)
                key_cap = QLabel(key, actions_widget)
                key_cap.setObjectName("shortcutsKeycap")
                key_cap.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                key_cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
                key_layout.addWidget(key_cap)
                key_caps.append(key_cap)
            actions_layout.addLayout(key_layout)
            if title == "Show / hide TorProxy":
                self._global_shortcut_row = row
                self._global_shortcut_key_layout = key_layout
                self._global_shortcut_key_caps = key_caps
                self.change_shortcut_button = QPushButton("Change", actions_widget)
                self.change_shortcut_button.setObjectName("changeGlobalShortcut")
                self.change_shortcut_button.setIcon(
                    qta.icon("fa6s.keyboard", color="#287db5")
                )
                self.change_shortcut_button.setToolTip(
                    "Record a new global shortcut (Enter applies, Esc cancels)"
                )
                self.change_shortcut_button.clicked.connect(self.change_global_shortcut)
                actions_layout.addWidget(
                    self.change_shortcut_button, 0, Qt.AlignmentFlag.AlignVCenter
                )
            layout.addWidget(actions_widget, 0)
            self.content_layout.addWidget(row)
            self._shortcut_rows.append((row, key_caps))

    def change_global_shortcut(self):
        """Capture a new binding without firing any existing shortcut actions."""
        owner = self._parent
        dialog = ShortcutCaptureDialog(
            owner if owner is not None else self,
            str(CONFIG["global_shortcut"]),
        )

        capture_scope = (
            owner.shortcut_capture_scope()
            if owner is not None and hasattr(owner, "shortcut_capture_scope")
            else nullcontext()
        )
        try:
            with capture_scope:
                result = dialog.exec()
        except Exception as exc:
            QMessageBox.warning(
                owner if owner is not None else self,
                "Shortcut capture could not be started",
                str(exc),
            )
            return

        if result != QDialog.DialogCode.Accepted or not dialog.shortcut:
            return

        try:
            if owner is not None and hasattr(owner, "_set_global_shortcut"):
                normalized = owner._set_global_shortcut(dialog.shortcut)
            else:
                from torproxy.hotkeys import parse_hotkey

                normalized = parse_hotkey(dialog.shortcut).text
                CONFIG["global_shortcut"] = normalized
            self.update_global_shortcut(normalized)
        except Exception as exc:
            QMessageBox.warning(
                owner if owner is not None else self,
                "Shortcut could not be applied",
                str(exc),
            )

    def update_global_shortcut(self, shortcut):
        """Keep the help page in sync with the setting's live global shortcut."""
        keys = tuple(part for part in str(shortcut).split("+") if part)
        key_layout = self._global_shortcut_key_layout
        row = self._global_shortcut_row
        if key_layout is None or row is None:
            return
        while key_layout.count():
            item = key_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        key_caps = []
        for index, key in enumerate(keys):
            if index:
                plus = QLabel("+", row)
                plus.setObjectName("shortcutsPlus")
                plus.setAlignment(Qt.AlignmentFlag.AlignCenter)
                key_layout.addWidget(plus)
            key_cap = QLabel(key, row)
            key_cap.setObjectName("shortcutsKeycap")
            key_cap.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            key_cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            key_layout.addWidget(key_cap)
            key_caps.append(key_cap)
        self._global_shortcut_key_caps = key_caps
        self.refresh_localized_geometry()
        self.footer_label.setText(
            "Navigation shortcuts work while TorProxy is focused.  {} is global on Windows.".format(
                shortcut
            )
        )
        self.updateGeometry()

    def apply_theme(self, mode):
        dark = mode == "dark"
        accent = "#287db5"
        border = "#3b4552" if dark else "#d7dee7"
        surface = "#272c33" if dark else "#ffffff"
        panel = "#202630" if dark else "#f4f7fb"
        text = "#e8edf3" if dark else "#253041"
        muted = "#9ba7b5" if dark else "#657386"
        hover = "rgba(71, 163, 242, 0.10)" if dark else "rgba(24, 118, 191, 0.07)"
        self.setStyleSheet(f"""
            QWidget {{ background: {surface}; color: {text}; }}
            QLabel#shortcutsPageTitle {{ color: {text}; background: transparent; font-size: 23px; font-weight: 800; }}
            QLabel#shortcutsPageSubtitle {{ color: {muted}; background: transparent; font-size: 12px; }}
            QLabel#shortcutsPageIcon {{ background: rgba(40, 125, 181, 0.14); border: 1px solid {border}; border-radius: 14px; }}
            QLabel#shortcutsHeaderHint {{ color: {accent}; background: {panel}; border: 1px solid {border}; border-radius: 8px; padding: 8px 12px; font-size: 10px; font-weight: 800; }}
            QFrame#shortcutsDivider {{ background: {border}; border: none; }}
            QScrollArea#shortcutsScroll, QWidget#shortcutsContent {{ background: transparent; border: none; }}
            QLabel#shortcutsCategory {{ color: {accent}; background: transparent; font-size: 10px; font-weight: 850; padding: 14px 8px 4px; }}
            QFrame#shortcutsRow {{ background: transparent; border: none; border-bottom: 1px solid {border}; border-radius: 6px; }}
            QFrame#shortcutsRow:hover {{ background: {hover}; }}
            QWidget#shortcutsRowContent, QWidget#shortcutsRowActions,
            QFrame#shortcutsRow:hover QWidget#shortcutsRowContent,
            QFrame#shortcutsRow:hover QWidget#shortcutsRowActions {{
                background: transparent; border: none;
            }}
            QLabel#shortcutsRowIcon, QFrame#shortcutsRow:hover QLabel#shortcutsRowIcon {{ background: transparent; border: none; }}
            QLabel#shortcutsRowTitle {{ color: {text}; background: transparent; font-size: 12px; font-weight: 700; }}
            QLabel#shortcutsRowDescription {{ color: {muted}; background: transparent; font-size: 10px; }}
            QLabel#shortcutsKeycap {{ color: {text}; background: {panel}; border: 1px solid {border}; border-bottom: 2px solid {border}; border-radius: 5px; padding: 4px 7px; min-width: 18px; font-size: 10px; font-weight: 800; }}
            QPushButton#changeGlobalShortcut {{ min-height: 32px; padding: 0 10px; spacing: 5px; border-radius: 7px; border: 1px solid {border}; background: {panel}; color: {text}; font-weight: 700; }}
            QPushButton#changeGlobalShortcut:hover {{ background: {hover}; border-color: {accent}; }}
            QLabel#shortcutsPlus {{ color: {muted}; background: transparent; font-size: 10px; }}
            QLabel#shortcutsFooter {{ color: {muted}; background: transparent; font-size: 10px; padding-top: 3px; }}
        """)
        self.page_icon.setPixmap(qta.icon("fa6s.keyboard", color=accent).pixmap(26, 26))
        for label, icon_name in self._icon_specs:
            label.setPixmap(qta.icon(icon_name, color=accent).pixmap(18, 18))
