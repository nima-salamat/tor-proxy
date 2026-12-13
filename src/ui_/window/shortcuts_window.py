"""Dedicated in-app keyboard-shortcuts page."""
from __future__ import annotations

from contextlib import nullcontext

import qtawesome as qta
from PySide6.QtCore import QEvent, QSize, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QPushButton,
    QSizePolicy,
    QDialog,
    QVBoxLayout,
    QWidget,
)

from ui_.window.design import desktop_palette
from config import CONFIG
from ui_.window.dialogs import QMessageBox, ShortcutCaptureDialog
from ui_.window.i18n import get_language_manager


class ShortcutRowFrame(QFrame):
    """Help shortcut row with explicit physical group placement for LTR/RTL."""

    _HORIZONTAL_INSET = 8
    _VERTICAL_INSET = 9
    _GROUP_GAP = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self._content_widget = None
        self._actions_widget = None
        self._is_rtl = False
        policy = QSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setMinimumWidth(0)

    def set_group_widgets(self, content_widget, actions_widget, *, is_rtl: bool) -> None:
        self._content_widget = content_widget
        self._actions_widget = actions_widget
        content_widget.setParent(self)
        actions_widget.setParent(self)
        self.set_persian(is_rtl)
        self.updateGeometry()

    def set_persian(self, is_rtl: bool) -> None:
        self._is_rtl = bool(is_rtl)
        if self._content_widget is not None:
            self._content_widget.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft
                if self._is_rtl
                else Qt.LayoutDirection.LeftToRight
            )
        if self._actions_widget is not None:
            self._actions_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self._apply_group_geometry()
        self.updateGeometry()

    def hasHeightForWidth(self) -> bool:
        return True

    def _group_heights(self, content_width: int) -> tuple[int, int]:
        content = self._content_widget
        actions = self._actions_widget
        content_height = 0
        actions_height = 0
        if content is not None:
            content_height = (
                content.heightForWidth(max(0, content_width))
                if content.hasHeightForWidth()
                else content.sizeHint().height()
            )
        if actions is not None:
            actions_height = actions.sizeHint().height()
        return content_height, actions_height

    def heightForWidth(self, width: int) -> int:
        inner_width = max(0, int(width) - 2 * self._HORIZONTAL_INSET)
        actions_width = 0
        if self._actions_widget is not None:
            actions_width = min(
                self._actions_widget.sizeHint().width(),
                max(0, inner_width // 2),
            )
        gap = min(self._GROUP_GAP, max(0, inner_width - actions_width))
        content_width = max(0, inner_width - actions_width - gap)
        content_height, actions_height = self._group_heights(content_width)
        return max(content_height, actions_height, 24) + 2 * self._VERTICAL_INSET

    def sizeHint(self) -> QSize:
        return QSize(600, self.heightForWidth(600))

    def minimumSizeHint(self) -> QSize:
        # Do not bake a narrow (240 px) layout into the minimum height. That
        # minimum is propagated through the QScrollArea and creates phantom
        # scroll range on wide windows, even when all shortcut rows fit.
        # Use the current width; before the first layout pass, fall back to the
        # row's preferred width and refresh the hint after its first resize.
        width = self.width()
        if width <= 0:
            width = self.sizeHint().width()
        return QSize(0, self.heightForWidth(max(1, width)))

    def resizeEvent(self, event) -> None:
        width_changed = event.oldSize().width() != event.size().width()
        super().resizeEvent(event)
        self._apply_group_geometry()
        if width_changed:
            # The row's minimum height depends on its available text width.
            # Notify the parent layout when that width changes so the scroll
            # content can discard an obsolete narrow-width minimum.
            self.updateGeometry()

    def _apply_group_geometry(self) -> None:
        if self._content_widget is None or self._actions_widget is None:
            return
        left = self._HORIZONTAL_INSET
        top = self._VERTICAL_INSET
        width = max(0, self.width() - 2 * self._HORIZONTAL_INSET)
        height = max(0, self.height() - 2 * self._VERTICAL_INSET)
        actions_width = min(
            self._actions_widget.sizeHint().width(),
            max(0, width // 2),
        )
        gap = min(self._GROUP_GAP, max(0, width - actions_width))
        content_width = max(0, width - actions_width - gap)

        if self._is_rtl:
            self._actions_widget.setGeometry(left, top, actions_width, height)
            self._content_widget.setGeometry(
                left + actions_width + gap, top, content_width, height
            )
        else:
            self._content_widget.setGeometry(left, top, content_width, height)
            self._actions_widget.setGeometry(
                left + content_width + gap, top, actions_width, height
            )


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
        self._scroll_height_update_pending = False
        self.scroll_area = None
        self.scroll_content = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(16)

        header = QHBoxLayout()
        header.setDirection(QHBoxLayout.Direction.LeftToRight)
        header.setSpacing(14)

        self.page_icon = QLabel(self)
        self.page_icon.setObjectName("shortcutsPageIcon")
        self.page_icon.setFixedSize(38, 38)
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
        self.scroll_area = scroll
        scroll.setObjectName("shortcutsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        # Keep the scrollbar on the physical right edge even when page content is RTL.
        scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget(scroll)
        self.scroll_content = content
        content.setObjectName("shortcutsContent")
        content.setLayoutDirection(self._page_layout_direction())
        self.content_layout = QVBoxLayout(content)
        self.content_layout.setContentsMargins(0, 0, 8, 0)
        self.content_layout.setSpacing(2)
        self.content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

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
        scroll.setWidget(content)
        scroll.verticalScrollBar().rangeChanged.connect(
            lambda _minimum, _maximum: self._schedule_scroll_height_update()
        )
        # Limit the viewport to the actual shortcut list height. If the list
        # is taller than the page's available space, the scroll area still
        # shrinks naturally and provides a scrollbar; short lists no longer
        # leave an empty pane below their final row.
        root.addWidget(scroll)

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
        self._schedule_scroll_height_update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_scroll_height_update()

    def _schedule_scroll_height_update(self):
        if self._scroll_height_update_pending:
            return
        self._scroll_height_update_pending = True
        QTimer.singleShot(0, self._update_scroll_height)

    def _update_scroll_height(self):
        self._scroll_height_update_pending = False
        scroll = self.scroll_area
        content = self.scroll_content
        if scroll is None or content is None:
            return

        layout = content.layout()
        if layout is None:
            return

        width = max(1, scroll.viewport().width())
        if layout.hasHeightForWidth():
            content_height = layout.totalHeightForWidth(width)
            if content_height <= 0:
                content_height = layout.heightForWidth(width)
        else:
            content_height = layout.sizeHint().height()

        if content_height <= 0:
            content_height = content.sizeHint().height()

        # QScrollArea has no frame, but include it for platform style safety.
        desired_height = max(1, int(content_height) + 2 * scroll.frameWidth())
        if scroll.maximumHeight() != desired_height:
            scroll.setMaximumHeight(desired_height)
            scroll.updateGeometry()
            root_layout = self.layout()
            if root_layout is not None:
                root_layout.invalidate()

    def _lock_layout_directions(self, layout):
        """Mirror Help page layouts while keeping keyboard shortcuts LTR."""
        horizontal = self._horizontal_layout_direction()
        if isinstance(layout, QHBoxLayout):
            # Keep keyboard shortcut/keycap groups LTR; the content group
            # follows the page reading direction. Physical row columns are set
            # explicitly by the parent QGridLayout.
            keep_left_to_right = layout.objectName() in {
                "shortcutsRowActionsLayout",
                "shortcutsKeycapsLayout",
            }
            layout.setDirection(
                QBoxLayout.Direction.LeftToRight
                if keep_left_to_right
                else horizontal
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
            if child_widget is None:
                continue
            object_name = child_widget.objectName()
            keep_ltr = (
                object_name in {
                    "shortcutsRow",
                    "shortcutsRowActions",
                    "shortcutsKeycap",
                    "shortcutsPlus",
                }
                or isinstance(child_widget, QPushButton)
            )
            child_widget.setLayoutDirection(
                Qt.LayoutDirection.LeftToRight
                if keep_ltr
                else self._page_layout_direction()
            )
            widget_layout = child_widget.layout()
            if widget_layout is not None:
                self._lock_layout_directions(widget_layout)

    def refresh_localized_geometry(self):
        """Apply the selected language direction across the entire Help page."""
        direction = self._page_layout_direction()
        is_rtl = direction == Qt.LayoutDirection.RightToLeft
        self.setLayoutDirection(direction)

        root_layout = self.layout()
        if root_layout is not None:
            self._lock_layout_directions(root_layout)

        # Keep the scrollbar physically on the right, independently from the
        # reading direction used by the Help page's content.
        scroll = self.findChild(QScrollArea, "shortcutsScroll")
        if scroll is not None:
            scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            scroll.verticalScrollBar().setLayoutDirection(
                Qt.LayoutDirection.LeftToRight
            )
            scroll_content = scroll.widget()
            if scroll_content is not None:
                scroll_content.setLayoutDirection(direction)
                content_layout = scroll_content.layout()
                if content_layout is not None:
                    self._lock_layout_directions(content_layout)

        for label in self.findChildren(QLabel):
            name = label.objectName()
            if name in {"shortcutsKeycap", "shortcutsPlus"}:
                label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                continue

            alignment = label.alignment()
            if alignment & Qt.AlignmentFlag.AlignHCenter:
                continue
            vertical = alignment & (
                Qt.AlignmentFlag.AlignTop
                | Qt.AlignmentFlag.AlignVCenter
                | Qt.AlignmentFlag.AlignBottom
            )
            if not vertical:
                vertical = Qt.AlignmentFlag.AlignVCenter
            horizontal = (
                Qt.AlignmentFlag.AlignRight
                if is_rtl
                else Qt.AlignmentFlag.AlignLeft
            )
            label.setAlignment(horizontal | vertical)

        if root_layout is not None:
            root_layout.invalidate()
            root_layout.activate()
        for row, _key_caps in self._shortcut_rows:
            if isinstance(row, ShortcutRowFrame):
                row.set_persian(is_rtl)
        self.updateGeometry()
        self._schedule_scroll_height_update()

    def _add_category(self, heading, entries):
        category = QLabel(heading, self)
        category.setObjectName("shortcutsCategory")
        self.content_layout.addWidget(category)
        for title, description, keys, icon_name in entries:
            row = ShortcutRowFrame(self)
            row.setObjectName("shortcutsRow")
            row.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

            # The icon and copy form one group; its direction follows the UI
            # language so Persian puts the icon at the far right of the text.
            content_widget = QWidget(row)
            content_widget.setObjectName("shortcutsRowContent")
            content_widget.setLayoutDirection(self._page_layout_direction())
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
            actions_widget = QWidget(row)
            actions_widget.setObjectName("shortcutsRowActions")
            # Keep keycap/shortcut ordering physical LTR. The enclosing row
            # determines whether this group sits on the left or right.
            actions_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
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
            row.set_group_widgets(
                content_widget,
                actions_widget,
                is_rtl=self._is_persian_language(),
            )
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
        self._schedule_scroll_height_update()

    def apply_theme(self, mode):
        p = desktop_palette(mode)
        accent, border, surface, panel = p.accent, p.border, p.canvas, p.field
        text, muted, hover = p.text, p.muted, p.hover
        self.setStyleSheet(f"""
            QWidget {{ background: {surface}; color: {text}; }}
            QLabel#shortcutsPageTitle {{ color: {text}; background: transparent; font-size: 14pt; font-weight: 700; }}
            QLabel#shortcutsPageSubtitle {{ color: {muted}; background: transparent; font-size: 9pt; }}
            QLabel#shortcutsPageIcon {{ background: {p.selected}; border-radius: 8px; }}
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
        self.page_icon.setPixmap(qta.icon("fa6s.keyboard", color=accent).pixmap(20, 20))
        for label, icon_name in self._icon_specs:
            label.setPixmap(qta.icon(icon_name, color=accent).pixmap(18, 18))
        change_button = getattr(self, "change_shortcut_button", None)
        if change_button is not None:
            change_button.setIcon(qta.icon("fa6s.keyboard", color=accent))
