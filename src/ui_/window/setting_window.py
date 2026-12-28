from PySide6.QtWidgets import (
    QApplication,
    QAbstractButton,
    QAbstractSpinBox,
    QLabel,
    QWidget,
    QButtonGroup,
    QVBoxLayout,
    QHBoxLayout,
    QBoxLayout,
    QGridLayout,
    QPushButton,
    QComboBox,
    QTextEdit,
    QLineEdit,
    QMenu,
    QStackedWidget,
    QListWidget,
    QFrame,
    QScrollArea,
    QProgressBar,
    QSpinBox,
    QToolButton
)
from PySide6.QtCore import QElapsedTimer, QThread, QUrl, Qt, QThreadPool, QTimer, QPoint, QSize
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPalette, QPainter, QPen, QPixmap, QTextCursor
import qtawesome as qta

try:
    from shiboken6 import isValid as _is_valid_qobject
except ImportError:  # PySide6 normally ships Shiboken alongside its Qt bindings.
    def _is_valid_qobject(widget) -> bool:
        return widget is not None

from ui_.window.design import (
    VISUAL_THEMES, desktop_palette, desktop_theme_overrides, navigation_styles,
    visual_theme_key,
)
from config import CONFIG, IS_WINDOWS
from ui_.widgets.theme_checkbox import ThemeAwareCheckBox
from ui_.window.numeric_controls import NoWheelSpinBox
from ui_.widgets.overlays import RoundedPopupMenu

import logging
import time
from functools import partial

logger = logging.getLogger(__name__)

_BRIDGE_COPY_FEEDBACK_DURATION_MS = 1500


def _settings_navigation_mode(width: int, current: str | None = None) -> str:
    """Choose a navigation layout with a dead band around each breakpoint."""
    width = int(width)
    if current == "rail":
        if width < 844:
            return "grid"
        return "row" if width < 1164 else "rail"
    if current == "row":
        if width >= 1196:
            return "rail"
        if width < 844:
            return "grid"
        return "row"
    if current == "grid":
        if width >= 1196:
            return "rail"
        if width >= 876:
            return "row"
        return "grid"
    return "rail" if width >= 1180 else "row" if width >= 860 else "grid"


from torproxy.socks_gateway_credentials import (
    SocksGatewayCredentialError,
    read_socks_gateway_credentials,
    write_socks_gateway_credentials,
    generate_socks_gateway_credentials,
)
from torproxy.bridges import (
    SUPPORTED_BRIDGE_TRANSPORTS,
    bridge_identity_fingerprint,
    normalize_sni_hostname,
    parse_bridge_text,
)
from ui_.window.dialogs import QMessageBox
from ui_.worker.worker import Worker
from ui_.window.theme import resolve_system_theme
from ui_.window.i18n import set_application_language
from ui_.window.i18n import set_localized_text, translate_text
from ui_.window.developer_settings import DeveloperUnlockSequence
from ui_.emojis import WRONG, CORRECT

class _BridgeTextEdit(QTextEdit):
    """Text editor that formats valid pasted bridge records immediately."""

    def insertFromMimeData(self, source):
        pasted = source.text() if source is not None else ""
        parsed = parse_bridge_text(pasted)
        if parsed.records and not parsed.invalid_records:
            # A bridge is stored as one canonical record per line regardless of
            # whether the clipboard had newlines or joined records with spaces.
            self.insertPlainText("\n".join(parsed.records))
            return
        super().insertFromMimeData(source)


class VisualThemeComboBox(QComboBox):
    """Visual Theme selector using TorProxy's shared rounded popup menu."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._popup_mode = str(CONFIG.get("mode", "dark"))
        self._popup_actions = {}
        self._popup_menu = RoundedPopupMenu(self)
        self._popup_menu.setObjectName("visualThemeSelectorMenu")
        self._popup_menu.aboutToShow.connect(self._sync_popup_selection)
        self._popup_menu.aboutToHide.connect(self._set_popup_closed)
        self.setProperty("popupOpen", False)

    @property
    def popup_menu(self):
        """Expose the shared menu for focused tests and theme coordination."""
        return self._popup_menu

    def _create_theme_swatch(self, key: str, mode: str) -> QIcon:
        palette = desktop_palette(mode, key)
        pixmap = QPixmap(18, 18)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(palette.border), 1.0))
        painter.setBrush(QColor(palette.accent))
        painter.drawEllipse(2, 2, 14, 14)
        painter.end()
        return QIcon(pixmap)

    def set_popup_theme(self, mode: str, visual_theme: str | None = None) -> None:
        """Apply the exact rounded-menu surface and item treatment used elsewhere."""
        self._popup_mode = str(mode or "dark")
        palette = desktop_palette(self._popup_mode, visual_theme or visual_theme_key())
        self._popup_menu.set_surface_colors(palette.surface, palette.border)
        self._popup_menu.setStyleSheet(f"""
            QMenu#visualThemeSelectorMenu {{
                background: {palette.surface};
                color: {palette.text};
                border: 1px solid {palette.border};
                border-radius: 11px;
                padding: 6px;
                margin: 0;
            }}
            QMenu#visualThemeSelectorMenu::item {{
                color: {palette.text};
                background: transparent;
                padding: 8px 15px 8px 12px;
                margin: 1px 3px;
                min-height: 22px;
                border-radius: 7px;
            }}
            QMenu#visualThemeSelectorMenu::item:selected {{
                color: {palette.text};
                background: {palette.selected};
            }}
            QMenu#visualThemeSelectorMenu::item:checked {{
                color: {palette.text};
                background: {palette.selected};
            }}
            QMenu#visualThemeSelectorMenu::item:disabled {{
                color: {palette.disabled};
            }}
            QMenu#visualThemeSelectorMenu::indicator {{
                width: 14px;
                height: 14px;
            }}
            QMenu#visualThemeSelectorMenu::separator {{
                height: 1px;
                background: {palette.border};
                margin: 5px 11px;
            }}
        """)
        self._sync_popup_actions()

    def _sync_popup_actions(self) -> None:
        menu = self._popup_menu
        if not self._popup_actions:
            for key, theme in VISUAL_THEMES.items():
                action = menu.addAction(
                    self._create_theme_swatch(key, self._popup_mode),
                    theme.name,
                )
                action.setData(key)
                action.setCheckable(True)
                action.triggered.connect(
                    lambda _checked=False, selected=key: self._activate_theme(selected)
                )
                self._popup_actions[key] = action
        else:
            # Keep QAction identities stable while a popup is open. Theme
            # changes can happen from the selected action itself; deleting
            # that QAction during its triggered signal is unsafe on some Qt
            # platform plugins.
            for key, theme in VISUAL_THEMES.items():
                action = self._popup_actions.get(key)
                if action is None:
                    continue
                action.setText(theme.name)
                action.setIcon(self._create_theme_swatch(key, self._popup_mode))
                action.setData(key)
        self._sync_popup_selection()

    def _sync_popup_selection(self) -> None:
        current = self.currentData()
        for key, action in self._popup_actions.items():
            action.setChecked(key == current)
            font = action.font()
            font.setBold(key == current)
            action.setFont(font)

    def _activate_theme(self, key: str) -> None:
        index = self.findData(key)
        if index < 0:
            return
        self.setCurrentIndex(index)
        self._sync_popup_selection()
        self.activated.emit(index)

    def _set_popup_open(self) -> None:
        if self.property("popupOpen") is True:
            return
        self.setProperty("popupOpen", True)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _set_popup_closed(self) -> None:
        if self.property("popupOpen") is False:
            return
        self.setProperty("popupOpen", False)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def showPopup(self) -> None:
        """Open the same rounded, palette-aware menu used by the app chrome."""
        if not self._popup_actions:
            self._sync_popup_actions()
        self._sync_popup_selection()
        menu = self._popup_menu
        menu.adjustSize()
        menu_width = max(self.width(), menu.sizeHint().width())
        popup_height = menu.sizeHint().height()
        below = self.mapToGlobal(QPoint(0, self.height() + 5))
        popup_position = below
        screen = self.screen()
        if screen is not None:
            available = screen.availableGeometry()
            menu_width = min(menu_width, available.width())
            menu.setFixedWidth(menu_width)
            x = min(
                max(below.x(), available.left()),
                max(available.left(), available.right() - menu_width + 1),
            )
            y = below.y()
            if y + popup_height > available.bottom() + 1:
                above = self.mapToGlobal(QPoint(0, -popup_height - 5))
                if above.y() >= available.top():
                    y = above.y()
                else:
                    y = max(
                        available.top(),
                        available.bottom() - popup_height + 1,
                    )
            popup_position = QPoint(x, y)
        else:
            menu.setFixedWidth(menu_width)
        self._set_popup_open()
        menu.popup(popup_position)

    def hidePopup(self) -> None:
        if self._popup_menu.isVisible():
            self._popup_menu.hide()
        self._set_popup_closed()


class _SettingsPageLoadingWidget(QWidget):
    """Small in-page loading surface for a Settings destination not built yet."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settingsPageLoading")
        self.setMinimumHeight(190)
        self._retry_callback = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(10)
        layout.addStretch(1)

        self.message_label = QLabel("Loading this settings page…", self)
        self.message_label.setObjectName("settingsPageLoadingLabel")
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.progress = QProgressBar(self)
        self.progress.setObjectName("settingsPageLoadingProgress")
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(150, 6)
        layout.addWidget(self.progress, 0, Qt.AlignmentFlag.AlignHCenter)

        self.error_label = QLabel(self)
        self.error_label.setObjectName("settingsPageLoadingError")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.retry_button = QPushButton(self)
        set_localized_text(self.retry_button, "Retry")
        self.retry_button.setObjectName("settingsPageRetryButton")
        self.retry_button.clicked.connect(self._retry)
        self.retry_button.hide()
        layout.addWidget(self.retry_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

    def set_loading(self) -> None:
        self._retry_callback = None
        set_localized_text(self.message_label, "Loading this settings page…")
        self.progress.show()
        self.error_label.hide()
        self.retry_button.hide()

    def set_failed(self, detail: str, retry_callback) -> None:
        self._retry_callback = retry_callback
        set_localized_text(
            self.message_label,
            "This settings page could not be loaded.",
        )
        self.progress.hide()
        self.error_label.setText(str(detail or "An unknown initialization error occurred."))
        self.error_label.show()
        self.retry_button.show()

    def _retry(self) -> None:
        callback = self._retry_callback
        if callable(callback):
            callback()


class SettingWindow(QWidget):
    TOR_PAGE_INDEX = 1
    BRIDGES_PAGE_INDEX = 2
    PROXY_PAGE_INDEX = 3
    PRIVACY_PAGE_INDEX = 4
    BLOCKED_HOSTS_PAGE_INDEX = PRIVACY_PAGE_INDEX
    EXCLUDED_HOSTS_PAGE_INDEX = PRIVACY_PAGE_INDEX
    RECOVERY_PAGE_INDEX = 5
    ADVANCED_PAGE_INDEX = RECOVERY_PAGE_INDEX

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settingsWindowRoot")
        # Keep the QSS surface transparent; paintEvent supplies a literal
        # canvas color that is independent of Qt's active/inactive palette group.
        self.setStyleSheet(
            "QWidget#settingsWindowRoot { background: transparent; border: none; }"
        )
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._settings_canvas_color = desktop_palette(
            CONFIG.get("mode", "dark")
        ).canvas
        self._parent = parent
        self._tunnel_recovery_pool = QThreadPool(self)
        self._tunnel_recovery_worker = None
        self._tunnel_recovery_busy = False
        self._http_proxy_toggle_pending = False
        self._http_proxy_toggle_previous = bool(CONFIG["http_proxy_enabled"])
        self._http_proxy_test_busy = False
        self._http_proxy_test_worker = None
        self._http_proxy_test_pool = QThreadPool(self)
        self._http_proxy_test_pool.setMaxThreadCount(1)
        self._tor_log_limit_pool = QThreadPool(self)
        self._tor_log_limit_pool.setMaxThreadCount(1)
        self._tor_log_limit_worker = None
        self._tor_log_limit_inflight_mb: int | None = None
        self._tor_log_limit_timer = QTimer(self)
        self._tor_log_limit_timer.setSingleShot(True)
        self._tor_log_limit_timer.setInterval(300)
        self._tor_log_limit_timer.timeout.connect(self._apply_tor_log_limit_async)
        # Listener ports can be resolved before the Proxy tab is opened.
        self._listener_port_inputs: dict[str, QLineEdit] = {}
        self._listener_port_status_labels: dict[str, QLabel] = {}
        main_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self)
        main_layout.setContentsMargins(12, 10, 12, 10)
        main_layout.setSpacing(10)

        self._developer_unlock_sequence = DeveloperUnlockSequence()
        self._developer_settings_page = None
        self._developer_previous_page: int | None = None

        # A small, consistent brand target is present on every Settings tab.
        # Eight quick clicks reveal the separate developer-only preview page.
        self._settings_brand_header = QWidget(self)
        self._settings_brand_header.setObjectName("settingsBrandHeader")
        brand_layout = QHBoxLayout(self._settings_brand_header)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(0)
        self.settings_brand_button = QToolButton(self._settings_brand_header)
        self.settings_brand_button.setObjectName("settingsBrandButton")
        self.settings_brand_button.setText("TorProxy")
        self.settings_brand_button.setIcon(
            qta.icon(
                "fa6s.code",
                color=desktop_palette(CONFIG.get("mode", "dark")).accent,
            )
        )
        self.settings_brand_button.setIconSize(QSize(17, 17))
        self.settings_brand_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.settings_brand_button.setAutoRaise(True)
        self.settings_brand_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_brand_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.settings_brand_button.setAccessibleName("TorProxy")
        self.settings_brand_button.clicked.connect(self._on_settings_brand_clicked)
        brand_layout.addWidget(self.settings_brand_button, 0, Qt.AlignmentFlag.AlignLeft)
        brand_layout.addStretch(1)
        main_layout.addWidget(self._settings_brand_header)

        self._settings_navigation = QWidget(self)
        self._settings_navigation.setObjectName("settingsNavigation")
        self._settings_navigation.setAutoFillBackground(False)
        self._settings_navigation.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True
        )
        navigation = QGridLayout(self._settings_navigation)
        self._settings_navigation_layout = navigation
        navigation.setContentsMargins(5, 5, 5, 5)
        navigation.setSpacing(3)
        self._settings_nav_layout_mode = None
        self._settings_navigation_reflow_timer = QTimer(self)
        self._settings_navigation_reflow_timer.setSingleShot(True)
        self._settings_navigation_reflow_timer.setInterval(240)
        self._settings_navigation_reflow_timer.timeout.connect(
            self._reflow_settings_navigation
        )
        self.settings_nav_group = QButtonGroup(self)
        self.settings_nav_group.setExclusive(True)
        self.settings_nav_buttons = []
        self.settings_nav_icon_names = (
            "fa6s.sliders",
            "fa6s.circle-nodes",
            "fa6s.link",
            "fa6s.network-wired",
            "fa6s.shield-halved",
            "fa6s.broom",
        )
        self.settings_nav_titles = (
            "General",
            "Tor",
            "Bridges",
            "Proxy",
            "Privacy",
            "Recovery",
        )
        for index, (title, icon_name) in enumerate(
            zip(self.settings_nav_titles, self.settings_nav_icon_names)
        ):
            button = QPushButton(title, self)
            button.setObjectName("settingsNavButton")
            button.setIcon(qta.icon(icon_name, color="#eff1f4" if CONFIG["mode"] == "dark" else "#202832"))
            button.setMinimumHeight(38)
            button.setToolTip(title)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, page=index: self._set_settings_page(page))
            self.settings_nav_group.addButton(button, index)
            self.settings_nav_buttons.append(button)
        main_layout.addWidget(self._settings_navigation)

        self.page_setting = QStackedWidget(self)
        self.page_setting.setObjectName("settingsPages")
        # The stack is transparent so the Settings root paints one continuous
        # canvas behind both the navigation and the currently visible page.
        self.page_setting.setStyleSheet(
            "QStackedWidget#settingsPages { background: transparent; border: none; }"
        )
        self.page_setting.setAutoFillBackground(False)
        self.page_setting.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, True
        )
        main_layout.addWidget(self.page_setting, 1)
        self.first_page, self.first_page_layout = self._create_scroll_page()
        self.tor_page, self.tor_page_layout = self._create_scroll_page()
        self.bridges_page, self.bridges_page_layout = self._create_scroll_page()
        self.proxy_page, self.proxy_page_layout = self._create_scroll_page()

        # Reserve Privacy tab slots; construct each rule view only on demand.
        self._privacy_placeholder = QWidget(self.page_setting)
        self._privacy_placeholder.setObjectName("deferredPrivacyPage")
        self.page_setting.addWidget(self._privacy_placeholder)
        self.privacy_page = None
        self.privacy_tabs = None
        self._privacy_target = "blocked"
        self._privacy_tab_placeholders: dict[int, _SettingsPageLoadingWidget] = {}
        self._privacy_tab_initializing: set[int] = set()
        self._privacy_tab_failures: dict[int, str] = {}
        self._privacy_import_pool = QThreadPool(self)
        self._privacy_import_pool.setMaxThreadCount(1)
        self._privacy_import_pool.setExpiryTimeout(10000)
        try:
            self._privacy_import_pool.setThreadPriority(QThread.Priority.LowPriority)
        except (AttributeError, RuntimeError, TypeError):
            logger.debug("Could not lower Privacy import worker priority.", exc_info=True)
        self._privacy_import_workers: dict[int, Worker] = {}
        self._settings_stylesheet_cache: dict[tuple[str, str], str] = {}
        self.block_hosts_page = None
        self.exclude_hosts_page = None
        self.exclude_apps_page = None
        self.advanced_page, self.advanced_page_layout = self._create_scroll_page()

        # Preserve feature aliases while keeping Bridges physically separate
        # from Tor runtime and pool settings.
        self.second_page = self.proxy_page
        self.second_page_layout = self.proxy_page_layout
        self.services_page = self.tor_page
        self.services_page_layout = self.tor_page_layout
        self._settings_initialized: set[int] = set()
        self._settings_initializing: set[int] = set()
        self._settings_failed: dict[int, str] = {}
        self._settings_loading_widgets: dict[int, _SettingsPageLoadingWidget] = {}
        self._settings_page_layouts = {
            self.TOR_PAGE_INDEX: self.tor_page_layout,
            self.BRIDGES_PAGE_INDEX: self.bridges_page_layout,
            self.PROXY_PAGE_INDEX: self.proxy_page_layout,
            self.RECOVERY_PAGE_INDEX: self.advanced_page_layout,
        }
        self._privacy_build_candidate = None
        self._settings_requested_page: int | None = None
        self._settings_build_timer = QTimer(self)
        self._settings_build_timer.setSingleShot(True)
        self._settings_build_timer.timeout.connect(self._initialize_requested_settings_page)
        self._install_settings_loading_placeholders()
        self.settings_nav_buttons[0].setChecked(True)
        initial_bridges = parse_bridge_text(str(CONFIG["bridges"] or ""))
        self._saved_bridge_records = initial_bridges.records
        self._bridge_transport = str(CONFIG.get("bridge_transport", "direct") or "direct")
        self._bridge_profiles = dict(CONFIG.get("bridge_profiles", {}) or {})
        self._bridge_transport_switching = False
        self._bridge_input_invalid = False
        self._bridge_normalizing = False
        self._bridge_usage_enabled = bool(CONFIG["bridge"])
        self._bridge_tor_ready = False
        self._active_bridge_fingerprints: set[str] = set()
        self._bridge_status_labels = {}
        try:
            tor_runner = self._parent.proxyWidget.tor
            tor_runner.bridge_usage_changed.connect(self.update_bridge_usage)
            self.update_bridge_usage({
                "enabled": bool(tor_runner.bridge),
                "ready": str(tor_runner.state).upper() == "READY",
                "active_fingerprints": (),
            })
        except (AttributeError, RuntimeError):
            logger.debug("Live bridge status is not available yet.", exc_info=True)
        self._bridge_normalize_timer = QTimer(self)
        self._bridge_normalize_timer.setSingleShot(True)
        self._bridge_normalize_timer.setInterval(650)
        self._bridge_normalize_timer.timeout.connect(self._canonicalize_bridge_editor)

        # Build General immediately, then warm every other destination when
        # Settings first becomes visible. They remain independent page contents
        # and are never rebuilt when the user switches between destinations.
        self._ensure_settings_page_initialized(0)
        self.apply_theme(CONFIG["mode"])
        self.refresh_localized_geometry()

    def _reflow_settings_navigation(self) -> None:
        """Use a horizontal category row at common sizes and a rail on wide windows."""
        width = max(0, int(self.width()))
        mode = _settings_navigation_mode(width, self._settings_nav_layout_mode)
        if mode == self._settings_nav_layout_mode:
            return

        self._settings_nav_layout_mode = mode
        self.layout().setDirection(
            QBoxLayout.Direction.LeftToRight
            if mode == "rail"
            else QBoxLayout.Direction.TopToBottom
        )
        grid = self._settings_navigation_layout
        for button in self.settings_nav_buttons:
            grid.removeWidget(button)

        if mode == "rail":
            columns = 1
            self._settings_navigation.setMinimumWidth(174)
            self._settings_navigation.setMaximumWidth(205)
            grid.setVerticalSpacing(7)
            grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        else:
            columns = len(self.settings_nav_buttons) if mode == "row" else 3
            self._settings_navigation.setMinimumWidth(0)
            self._settings_navigation.setMaximumWidth(16777215)
            grid.setVerticalSpacing(4)
            grid.setAlignment(Qt.AlignmentFlag(0))

        for index, button in enumerate(self.settings_nav_buttons):
            grid.addWidget(button, index // columns, index % columns)
        for column in range(len(self.settings_nav_buttons)):
            grid.setColumnStretch(column, int(column < columns))
        self._settings_navigation.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Rebuild the navigation grid only after the resize burst settles.
        timer = getattr(self, "_settings_navigation_reflow_timer", None)
        if timer is not None and self.isVisible():
            timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        # A hidden Settings page may have missed the window's resize debounce.
        timer = getattr(self, "_settings_navigation_reflow_timer", None)
        if timer is not None:
            timer.start(0)
        else:
            self._reflow_settings_navigation()
        if self._settings_requested_page is not None:
            self._settings_build_timer.start(0)

    def hideEvent(self, event):
        super().hideEvent(event)
        self._settings_build_timer.stop()
        developer_page = getattr(self, "_developer_settings_page", None)
        if (
            developer_page is not None
            and self.page_setting.currentWidget() is developer_page
        ):
            self._close_developer_settings()

    def _install_settings_loading_placeholders(self) -> None:
        """Put an in-page loading indicator in every destination not built yet."""
        for index, layout in self._settings_page_layouts.items():
            host = self.page_setting.widget(index)
            loading = _SettingsPageLoadingWidget(host)
            layout.addWidget(loading)
            self._settings_loading_widgets[index] = loading

        privacy_placeholder = self.page_setting.widget(self.PRIVACY_PAGE_INDEX)
        privacy_layout = QVBoxLayout(privacy_placeholder)
        privacy_layout.setContentsMargins(0, 0, 0, 0)
        privacy_layout.setSpacing(0)
        privacy_loading = _SettingsPageLoadingWidget(privacy_placeholder)
        privacy_layout.addWidget(privacy_loading, 1)
        self._settings_loading_widgets[self.PRIVACY_PAGE_INDEX] = privacy_loading

    def _schedule_settings_page_initialization(self, index: int) -> None:
        if index in self._settings_initialized or index in self._settings_initializing:
            return
        if index in self._settings_failed:
            loading = self._settings_loading_widgets.get(index)
            if loading is not None:
                loading.set_failed(
                    self._settings_failed[index], partial(self._retry_settings_page, index)
                )
            return
        self._settings_requested_page = index
        if self.isVisible():
            self._settings_build_timer.start(0)

    def _clear_settings_page_layout(self, layout, keep_widget=None) -> None:
        """Remove partially built controls before retrying a failed page."""
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                if widget is keep_widget:
                    continue
                widget.hide()
                widget.deleteLater()
                continue
            child_layout = item.layout()
            if child_layout is not None:
                self._clear_settings_page_layout(child_layout, keep_widget)
                child_layout.deleteLater()

    def _retry_settings_page(self, index: int) -> None:
        if index in self._settings_initializing or index in self._settings_initialized:
            return
        if index == self.PRIVACY_PAGE_INDEX:
            candidate = self._privacy_build_candidate
            self._privacy_build_candidate = None
            if candidate is not None:
                candidate.hide()
                candidate.deleteLater()
        else:
            layout = self._settings_page_layouts.get(index)
            loading = self._settings_loading_widgets.get(index)
            if layout is not None:
                self._clear_settings_page_layout(layout, keep_widget=loading)
        self._settings_failed.pop(index, None)
        loading = self._settings_loading_widgets.get(index)
        if loading is not None:
            loading.set_loading()
        self._schedule_settings_page_initialization(index)

    def _initialize_requested_settings_page(self) -> None:
        """Build only the latest requested destination, on the GUI thread."""
        if not self.isVisible():
            return

        index = self._settings_requested_page
        self._settings_requested_page = None
        if (index is None or index != self.page_setting.currentIndex()
                or index in self._settings_initialized or index in self._settings_failed):
            return

        self._settings_initializing.add(index)
        timer = QElapsedTimer()
        timer.start()
        try:
            self._ensure_settings_page_initialized(index)
        except Exception as exc:
            detail = str(exc) or exc.__class__.__name__
            self._settings_failed[index] = detail
            if index == self.PRIVACY_PAGE_INDEX:
                candidate = self._privacy_build_candidate
                self._privacy_build_candidate = None
                if candidate is not None:
                    candidate.hide()
                    candidate.deleteLater()
            else:
                if index == self.BRIDGES_PAGE_INDEX:
                    # A failed bridge-page build may already have populated
                    # this cache before the loader deletes the partial Qt tree.
                    # Drop those wrappers before any queued usage update runs.
                    self._bridge_status_labels = {}
                layout = self._settings_page_layouts.get(index)
                loading = self._settings_loading_widgets.get(index)
                if layout is not None:
                    self._clear_settings_page_layout(layout, keep_widget=loading)
            loading = self._settings_loading_widgets.get(index)
            if loading is not None:
                loading.set_failed(
                    detail,
                    partial(self._retry_settings_page, index),
                )
            logger.exception(
                "Could not initialize Settings page %s (%s).",
                index,
                self.settings_nav_titles[index],
            )
        else:
            elapsed_ms = timer.elapsed()
            logger.debug(
                "Settings page '%s' initialized in %d ms.",
                self.settings_nav_titles[index],
                elapsed_ms,
            )
            if elapsed_ms >= 50:
                logger.warning(
                    "Settings page '%s' took %d ms to initialize on the GUI thread.",
                    self.settings_nav_titles[index],
                    elapsed_ms,
                )
            if self.page_setting.currentIndex() == index:
                self._activate_settings_page(index)
        finally:
            self._settings_initializing.discard(index)

    def _create_scroll_page(self):
        content = QWidget()
        content.setObjectName("settingsPageContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(14, 10, 14, 12)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll = QScrollArea(self.page_setting)
        scroll.setObjectName("settingsScrollArea")
        # Keep the scroll-area shell LTR so its vertical scrollbar remains on
        # the physical right edge; the page content itself follows the language.
        scroll.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        scroll.verticalScrollBar().setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.page_setting.addWidget(scroll)
        return scroll, layout

    def _remove_settings_loading_widget(self, index: int) -> None:
        loading = self._settings_loading_widgets.pop(index, None)
        if loading is None:
            return
        if index != self.PRIVACY_PAGE_INDEX:
            layout = self._settings_page_layouts.get(index)
            if layout is not None:
                layout.removeWidget(loading)
            loading.hide()
            loading.deleteLater()

    @staticmethod
    def _replace_settings_page_widget(stack, index: int, placeholder, replacement) -> None:
        """Replace one stacked page without losing the currently selected widget.

        QStackedWidget may change currentIndex when its current widget is removed.
        Re-inserting a replacement at the same numeric position does not guarantee
        that the replacement becomes current again, which can leave a newly-built
        lazy page hidden behind its loading placeholder until the user navigates
        away and back.
        """
        current_widget = stack.currentWidget()
        stack.removeWidget(placeholder)
        stack.insertWidget(index, replacement)

        # Preserve the selected widget by identity, not by its transient index.
        if current_widget is placeholder:
            stack.setCurrentWidget(replacement)
        elif current_widget is not None and stack.indexOf(current_widget) >= 0:
            stack.setCurrentWidget(current_widget)

        placeholder.deleteLater()

    def _ensure_settings_page_initialized(self, index: int) -> None:
        """Build one Settings destination once on the GUI thread."""
        if index in self._settings_initialized:
            return

        initializers = {
            0: self.initialize_first_page,
            self.TOR_PAGE_INDEX: self.initialize_tor_page,
            self.BRIDGES_PAGE_INDEX: self.initialize_bridges_page,
            self.PROXY_PAGE_INDEX: self.initialize_second_page,
            self.RECOVERY_PAGE_INDEX: self.initialize_advanced_page,
        }
        initializer = initializers.get(index)
        if initializer is not None:
            initializer()
        elif index == self.PRIVACY_PAGE_INDEX:
            from PySide6.QtWidgets import QTabWidget

            page = QWidget(self.page_setting)
            self._privacy_build_candidate = page
            page.setObjectName("settingsPrivacyPage")
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(0)
            tabs = QTabWidget(page)
            tabs.setObjectName("privacyRuleTabs")
            tabs.setDocumentMode(True)
            tabs.setMovable(False)
            tabs.setUsesScrollButtons(False)

            language = str(CONFIG.get("language", "en"))
            tab_titles = ("Blocked Hosts", "Excluded Hosts", "Excluded Apps")
            tab_placeholders = {}
            for tab_index, title in enumerate(tab_titles):
                loading = _SettingsPageLoadingWidget(tabs)
                loading.setMinimumHeight(190)
                tabs.addTab(loading, translate_text(title, language))
                tab_placeholders[tab_index] = loading
            tabs.currentChanged.connect(self._on_privacy_tab_changed)
            page_layout.addWidget(tabs, 1)

            # Construct only the selected rule view. The other tabs retain tiny
            # placeholders until the user actually opens them.
            placeholder = self.page_setting.widget(index)
            if placeholder is None:
                raise RuntimeError(f"Missing Privacy placeholder at index {index}.")
            self._replace_settings_page_widget(
                self.page_setting, index, placeholder, page
            )
            self._privacy_build_candidate = None

            self.privacy_page = page
            self.privacy_tabs = tabs
            self._privacy_tab_placeholders = tab_placeholders
            self._privacy_tab_initializing.clear()
            self._privacy_tab_failures.clear()
        else:
            return

        if initializer is not None and index != 0:
            # Content QSS is scoped to the active destination after activation.
            # Apply only non-QSS palette roles while the page is assembled.
            palette = desktop_palette(CONFIG["mode"])
            self._apply_control_theme(self.page_setting.widget(index), palette)
            self._sync_theme_action_icons(palette, index)
        self._settings_initialized.add(index)
        self._settings_failed.pop(index, None)
        self._remove_settings_loading_widget(index)
        self.refresh_localized_geometry()

    def _on_settings_brand_clicked(self) -> None:
        """Unlock developer previews after eight quick clicks on the Settings brand."""
        if self._developer_unlock_sequence.register_click():
            self._show_developer_settings()

    def _show_developer_settings(self) -> None:
        """Create and display the hidden developer preview page on demand."""
        page = self._developer_settings_page
        if page is not None and self.page_setting.currentWidget() is page:
            return

        if page is None:
            from ui_.window.developer_settings import DeveloperSettingsPage

            page = DeveloperSettingsPage(
                self.page_setting,
                on_back=self._close_developer_settings,
            )
            self.page_setting.addWidget(page)
            self._developer_settings_page = page

        self._developer_previous_page = self.page_setting.currentIndex()
        self._settings_build_timer.stop()
        self._settings_requested_page = None
        self._settings_brand_header.hide()
        self._settings_navigation.hide()
        self.page_setting.setCurrentWidget(page)
        page.refresh_language(str(CONFIG.get("language", "en") or "en"))
        page.apply_theme(str(CONFIG.get("mode", "dark") or "dark"))

    def _close_developer_settings(self) -> None:
        """Return to the last regular Settings destination."""
        page = getattr(self, "_developer_settings_page", None)
        if page is not None:
            page.dismiss_preview()

        self._settings_brand_header.show()
        self._settings_navigation.show()
        previous = self._developer_previous_page
        self._developer_previous_page = None
        if previous is None or not 0 <= previous < self.page_setting.count():
            previous = 0
        self._set_settings_page(previous)

    def _set_settings_page(self, index, *, privacy_target: str | None = None):
        if not 0 <= index < self.page_setting.count():
            return
        if index == self.PRIVACY_PAGE_INDEX and privacy_target in {"blocked", "excluded", "apps"}:
            self._privacy_target = privacy_target

        # Show the destination's existing loading surface while it is built.
        self.page_setting.setCurrentIndex(index)
        for page_index, button in enumerate(self.settings_nav_buttons):
            button.setChecked(page_index == index)
        self._sync_settings_nav_icons()
        self.refresh_localized_geometry()

        self._settings_requested_page = None
        build_timer = getattr(self, "_settings_build_timer", None)
        if build_timer is not None:
            build_timer.stop()
        # Lightweight navigation-only integrations may call this helper with
        # a partial owner. Real SettingWindow instances always have the cache.
        if hasattr(self, "_settings_stylesheet_cache"):
            self._apply_active_settings_stylesheet(CONFIG.get("mode", "dark"))
        if index not in self._settings_initialized:
            loading = self._settings_loading_widgets.get(index)
            if loading is not None and index not in self._settings_failed:
                loading.set_loading()
            self._schedule_settings_page_initialization(index)
            return

        self._activate_settings_page(index)

    def _activate_settings_page(self, index: int) -> None:
        """Refresh only the active Settings destination and its visible controls."""
        if index == self.PRIVACY_PAGE_INDEX and self.privacy_tabs is not None:
            privacy_index = {
                "blocked": 0,
                "excluded": 1,
                "apps": 2,
            }.get(self._privacy_target, 0)
            previous_tab = self.privacy_tabs.currentIndex()
            self.privacy_tabs.setCurrentIndex(privacy_index)
            if previous_tab == privacy_index:
                self._on_privacy_tab_changed(privacy_index)

        self.page_setting.setCurrentIndex(index)
        active_root = self._active_settings_theme_root()
        if active_root is not None:
            self._apply_active_settings_stylesheet(CONFIG["mode"])

        if index == self.PROXY_PAGE_INDEX and hasattr(self, "chk_http_proxy_enabled"):
            self._refresh_http_proxy_status()
        for page_index, button in enumerate(self.settings_nav_buttons):
            button.setChecked(page_index == index)
        self._sync_settings_nav_icons()
        self.refresh_localized_geometry()

        if index == self.TOR_PAGE_INDEX and hasattr(self, "tor_services_panel"):
            self.tor_services_panel.apply_theme(CONFIG["mode"])
            refresh = getattr(self.tor_services_panel, "refresh_health", None)
            if callable(refresh):
                refresh()
        elif index == self.PRIVACY_PAGE_INDEX:
            # The selected tab is initialized by _on_privacy_tab_changed. Its
            # constructor already loads the initial snapshot and applies theme.
            pass

    def _active_settings_theme_root(self):
        """Return the visible content subtree that needs non-QSS palette roles."""
        index = self.page_setting.currentIndex()
        if index == self.PRIVACY_PAGE_INDEX and self.privacy_tabs is not None:
            return self.privacy_tabs.currentWidget()
        return self.page_setting.currentWidget()

    def _on_privacy_tab_changed(self, tab: int) -> None:
        """Bring a lazily hidden Privacy subpage up to the current theme on demand."""
        index = max(0, min(2, int(tab)))
        self._privacy_target = ("blocked", "excluded", "apps")[index]
        if self.page_setting.currentIndex() != self.PRIVACY_PAGE_INDEX:
            return

        page = (
            self.block_hosts_page if index == 0
            else self.exclude_hosts_page if index == 1
            else self.exclude_apps_page
        )
        if page is None:
            self._schedule_privacy_tab_initialization(index)
            return

        mode = CONFIG.get("mode", "dark")
        signature = (str(mode), visual_theme_key())
        if getattr(page, "_torproxy_theme_signature", None) != signature:
            apply_theme = getattr(page, "apply_theme", None)
            if callable(apply_theme):
                apply_theme(mode)
            page._torproxy_theme_signature = signature
        self._apply_settings_dynamic_theme_layer(page, mode)
        self._apply_control_theme(page, desktop_palette(mode))

    def _schedule_privacy_tab_initialization(self, index: int) -> None:
        if index in self._privacy_tab_initializing:
            return
        if self.privacy_tabs is None or index not in self._privacy_tab_placeholders:
            return
        placeholder = self._privacy_tab_placeholders[index]
        detail = self._privacy_tab_failures.get(index)
        if detail:
            placeholder.set_failed(detail, partial(self._retry_privacy_tab, index))
            return
        placeholder.set_loading()
        self._style_settings_loading_widget(placeholder, desktop_palette(CONFIG["mode"]))
        self._privacy_tab_initializing.add(index)
        # Importing page modules is ordinary Python work. Keep it away from
        # the GUI thread; only the QWidget constructor runs after this finishes.
        worker = Worker(self._import_privacy_tab_module, index)
        worker.signals.finished.connect(self._on_privacy_tab_module_imported)
        worker.signals.error.connect(
            partial(self._on_privacy_tab_module_import_failed, index)
        )
        self._privacy_import_workers[index] = worker
        self._privacy_import_pool.start(
            worker, int(QThread.Priority.LowPriority.value)
        )

    @staticmethod
    def _import_privacy_tab_module(index: int) -> str:
        """Import one Privacy page module without creating any Qt widget."""
        import importlib

        specs = {
            0: ("ui_.window.block_host_window", "BlcokHostsWindow"),
            1: ("ui_.window.exclude_host_window", "ExcludeHostsWindow"),
            2: ("ui_.window.exclude_apps_window", "ExcludeAppsWindow"),
        }
        try:
            module_name, class_name = specs[int(index)]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Unsupported Privacy page index: {index}") from exc
        module = importlib.import_module(module_name)
        page_type = getattr(module, class_name, None)
        if not isinstance(page_type, type) or not issubclass(page_type, QWidget):
            raise ImportError(
                f"Privacy page module {module_name!r} has no {class_name} QWidget class."
            )
        return str(int(index))

    def _on_privacy_tab_module_imported(self, result: str) -> None:
        try:
            index = int(result)
        except (TypeError, ValueError):
            logger.error("Privacy page import returned an invalid index: %r", result)
            return
        self._privacy_import_workers.pop(index, None)
        if (
            getattr(self, "_closing", False)
            or self.privacy_tabs is None
            or self.page_setting.currentIndex() != self.PRIVACY_PAGE_INDEX
            or self.privacy_tabs.currentIndex() != index
        ):
            self._privacy_tab_initializing.discard(index)
            return
        # The module is now cached; this callback is delivered to the GUI thread.
        QTimer.singleShot(0, partial(self._initialize_privacy_tab, index))

    def _on_privacy_tab_module_import_failed(self, index: int, error: str) -> None:
        self._privacy_import_workers.pop(index, None)
        self._privacy_tab_initializing.discard(index)
        placeholder = self._privacy_tab_placeholders.get(index)
        if placeholder is None:
            return
        detail = str(error or "Privacy page module import failed.")
        self._privacy_tab_failures[index] = detail
        placeholder.set_failed(detail, partial(self._retry_privacy_tab, index))
        logger.warning("Could not import Privacy subpage %s: %s", index, detail)

    def _retry_privacy_tab(self, index: int) -> None:
        if index in self._privacy_tab_initializing:
            return
        if self._privacy_tab_widget(index) is not None:
            return
        self._privacy_tab_failures.pop(index, None)
        self._schedule_privacy_tab_initialization(index)

    def _privacy_tab_widget(self, index: int):
        return (
            self.block_hosts_page if index == 0
            else self.exclude_hosts_page if index == 1
            else self.exclude_apps_page if index == 2
            else None
        )

    def _initialize_privacy_tab(self, index: int) -> None:
        self._privacy_tab_initializing.discard(index)
        if self.privacy_tabs is None or self._privacy_tab_widget(index) is not None:
            return
        if (
            self.page_setting.currentIndex() != self.PRIVACY_PAGE_INDEX
            or self.privacy_tabs.currentIndex() != index
        ):
            return
        placeholder = self._privacy_tab_placeholders.get(index)
        if placeholder is None:
            return

        page = None
        try:
            if index == 0:
                from ui_.window.block_host_window import BlcokHostsWindow
                page = BlcokHostsWindow(self)
                page.setObjectName("settingsBlockedHostsPage")
            elif index == 1:
                from ui_.window.exclude_host_window import ExcludeHostsWindow
                page = ExcludeHostsWindow(self)
                page.setObjectName("settingsExcludedHostsPage")
            elif index == 2:
                from ui_.window.exclude_apps_window import ExcludeAppsWindow
                page = ExcludeAppsWindow(self)
                page.setObjectName("settingsExcludedAppsPage")
            else:
                return

            tab_text = self.privacy_tabs.tabText(index)
            current_index = self.privacy_tabs.currentIndex()
            self.privacy_tabs.blockSignals(True)
            try:
                self.privacy_tabs.removeTab(index)
                self.privacy_tabs.insertTab(index, page, tab_text)
                if current_index == index:
                    self.privacy_tabs.setCurrentIndex(index)
            finally:
                self.privacy_tabs.blockSignals(False)
            placeholder.deleteLater()
            self._privacy_tab_placeholders.pop(index, None)

            if index == 0:
                self.block_hosts_page = page
                parent_attribute = "block_host_window"
            elif index == 1:
                self.exclude_hosts_page = page
                parent_attribute = "exclude_host_window"
            else:
                self.exclude_apps_page = page
                parent_attribute = "exclude_apps_window"
            if self._parent is not None:
                setattr(self._parent, parent_attribute, page)

            mode = CONFIG.get("mode", "dark")
            page._torproxy_theme_signature = (str(mode), visual_theme_key())
            self._apply_settings_dynamic_theme_layer(page, mode)
            self._apply_control_theme(page, desktop_palette(mode))
        except Exception as exc:
            detail = str(exc) or exc.__class__.__name__
            self._privacy_tab_failures[index] = detail
            if page is not None:
                page.hide()
                page.deleteLater()
            placeholder.set_failed(detail, partial(self._retry_privacy_tab, index))
            logger.exception("Could not initialize Privacy subpage %s.", index)

    def show_blocked_hosts(self):
        self._set_settings_page(
            self.PRIVACY_PAGE_INDEX,
            privacy_target="blocked",
        )

    def show_excluded_hosts(self):
        self._set_settings_page(
            self.PRIVACY_PAGE_INDEX,
            privacy_target="excluded",
        )

    def show_excluded_apps(self):
        self._set_settings_page(
            self.PRIVACY_PAGE_INDEX,
            privacy_target="apps",
        )

    def refresh_localized_geometry(self) -> None:
        """Apply RTL only inside Settings while keeping protocol editors LTR."""
        direction = (
            Qt.LayoutDirection.RightToLeft
            if str(CONFIG.get("language", "en")).lower() == "fa"
            else Qt.LayoutDirection.LeftToRight
        )
        horizontal = (
            QBoxLayout.Direction.RightToLeft
            if direction == Qt.LayoutDirection.RightToLeft
            else QBoxLayout.Direction.LeftToRight
        )
        self.setLayoutDirection(direction)
        self._settings_navigation.setLayoutDirection(direction)
        self.page_setting.setLayoutDirection(direction)
        if getattr(self, "privacy_tabs", None) is not None:
            language = "fa" if direction == Qt.LayoutDirection.RightToLeft else "en"
            self.privacy_tabs.setTabText(0, translate_text("Blocked Hosts", language))
            self.privacy_tabs.setTabText(1, translate_text("Excluded Hosts", language))
            self.privacy_tabs.setTabText(2, translate_text("Excluded Apps", language))

        timer = getattr(self, "_settings_navigation_reflow_timer", None)
        if timer is not None:
            timer.stop()
        self._reflow_settings_navigation()
        # Layouts are a separate Qt object tree, so keep one layout pass and
        # one widget pass. Repeated findChildren() calls used to walk the same
        # large Settings hierarchy several times on every navigation change.
        for layout in self.findChildren(QHBoxLayout):
            parent_widget = layout.parentWidget()
            if parent_widget is not None and parent_widget.isWindow():
                continue
            layout.setDirection(horizontal)

        technical_editors = (QLineEdit, QTextEdit, QAbstractSpinBox, QComboBox)
        for widget in self.findChildren(QWidget):
            # Floating QR/help dialogs are separate surfaces, not Settings content.
            if widget.isWindow():
                continue
            if isinstance(widget, QScrollArea):
                # RTL belongs to the scroll content, never to the scroll-area shell.
                widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                widget.verticalScrollBar().setLayoutDirection(
                    Qt.LayoutDirection.LeftToRight
                )
            elif isinstance(widget, technical_editors + (QAbstractButton,)):
                # Keep protocol values and icon/caption placement LTR in RTL pages.
                widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            else:
                widget.setLayoutDirection(direction)

            if isinstance(widget, QLabel):
                name = widget.objectName()
                if name in {"bridgeEndpoint", "bridgeRecordOptions"}:
                    widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                    widget.setAlignment(
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                    )
                    continue
                alignment = widget.alignment()
                if alignment & Qt.AlignmentFlag.AlignHCenter:
                    continue
                vertical = alignment & (
                    Qt.AlignmentFlag.AlignTop
                    | Qt.AlignmentFlag.AlignVCenter
                    | Qt.AlignmentFlag.AlignBottom
                )
                if not vertical:
                    vertical = Qt.AlignmentFlag.AlignVCenter
                horizontal_alignment = (
                    Qt.AlignmentFlag.AlignRight
                    if direction == Qt.LayoutDirection.RightToLeft
                    else Qt.AlignmentFlag.AlignLeft
                )
                widget.setAlignment(horizontal_alignment | vertical)

        root_layout = self.layout()
        if root_layout is not None:
            root_layout.invalidate()
            root_layout.activate()
        self.updateGeometry()
        developer_page = getattr(self, "_developer_settings_page", None)
        if developer_page is not None:
            developer_page.refresh_language(str(CONFIG.get("language", "en") or "en"))

    def _sync_settings_nav_icons(self, mode=None):
        """Keep selected Settings destinations high-contrast in every theme."""
        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        for button, icon_name in zip(self.settings_nav_buttons, self.settings_nav_icon_names):
            icon_color = "#ffffff" if button.isChecked() else p.text
            button.setIcon(qta.icon(icon_name, color=icon_color))

    @staticmethod
    def _paint_settings_canvas(painter, rect, color: str) -> None:
        """Paint the shared Settings canvas using a literal theme color."""
        painter.fillRect(rect, QColor(color))

    def paintEvent(self, event) -> None:
        # Never use palette(window) for this surface: Qt may choose a different
        # palette group as the parent window activates/deactivates.
        painter = QPainter(self)
        self._paint_settings_canvas(
            painter, self.rect(), self._settings_canvas_color
        )
        painter.end()

    def _apply_settings_chrome_theme(self, p, mode) -> None:
        """Theme the Settings canvas and navigation without palette state."""
        if self._settings_canvas_color != p.canvas:
            self._settings_canvas_color = p.canvas
            self.update()

        signature = (str(mode), visual_theme_key())
        if getattr(self._settings_navigation, "_torproxy_theme_style_key", None) != signature:
            self._settings_navigation.setStyleSheet(f"""
                QWidget#settingsNavigation {{ background: {p.header}; border: 1px solid {p.border}; border-radius: 9px; }}
                QPushButton#settingsNavButton {{
                    min-height: 34px; padding: 0 6px; spacing: 6px; font-size: 9pt;
                    border: 1px solid transparent; border-radius: 7px;
                    background: transparent; color: {p.text}; font-weight: 650;
                }}
                {navigation_styles(p, "QPushButton#settingsNavButton")}
                QPushButton#settingsNavButton:checked {{
                    color: #ffffff; background: {p.primary};
                    border: 1px solid {p.primary}; font-weight: 750;
                }}
                QPushButton#settingsNavButton:checked:hover,
                QPushButton#settingsNavButton:checked:pressed {{
                    color: #ffffff; background: {p.primary_hover};
                    border-color: {p.primary_hover};
                }}
            """)
            self._settings_navigation._torproxy_theme_style_key = signature

        if self.privacy_tabs is not None and getattr(
            self.privacy_tabs, "_torproxy_theme_style_key", None
        ) != signature:
            self.privacy_tabs.setStyleSheet(f"""
                QTabWidget#privacyRuleTabs::pane {{
                    background: transparent; border: 1px solid {p.border};
                    border-radius: 9px; top: -1px;
                }}
                QTabWidget#privacyRuleTabs QTabBar::tab {{
                    color: {p.muted}; background: transparent; border: 1px solid transparent;
                    border-radius: 7px; padding: 7px 13px; margin: 0 3px 4px 0;
                    min-height: 28px; font-weight: 650;
                }}
                QTabWidget#privacyRuleTabs QTabBar::tab:selected {{
                    color: {p.accent}; background: {p.selected}; border-color: {p.border};
                    font-weight: 750;
                }}
                QTabWidget#privacyRuleTabs QTabBar::tab:hover:!selected {{
                    background: {p.hover}; border-color: {p.border};
                }}
            """)
            self.privacy_tabs._torproxy_theme_style_key = signature

    @staticmethod
    def _apply_settings_dynamic_theme_layer(root, mode: str, *, local_stylesheet=None) -> None:
        """Layer current palette rules over one active Settings content subtree."""
        previous = getattr(root, "_torproxy_settings_dynamic_overrides", "")
        current = root.styleSheet()
        if previous and current.startswith(previous):
            current = current[len(previous):].lstrip()
        if local_stylesheet is not None:
            current = local_stylesheet

        overrides = desktop_theme_overrides(mode)
        combined = overrides + (f"\n{current}" if current else "")
        if root.styleSheet() != combined:
            root.setStyleSheet(combined)
        root._torproxy_settings_dynamic_overrides = overrides

    def _apply_active_settings_stylesheet(self, mode, p=None) -> None:
        """Apply cached content QSS and current palette only to the active destination."""
        p = p or desktop_palette(mode)
        self._apply_settings_chrome_theme(p, mode)
        active_root = self._active_settings_theme_root()
        if active_root is None:
            return

        # The scroll viewport is a separate QWidget owned by Qt. Theme its
        # paint surface explicitly before applying page/control QSS.
        self._apply_settings_scroll_surface_theme(active_root, p)

        is_privacy = (
            self.page_setting.currentIndex() == self.PRIVACY_PAGE_INDEX
            and self.privacy_tabs is not None
        )
        if isinstance(active_root, _SettingsPageLoadingWidget):
            self._style_settings_loading_widget(active_root, p)
        elif is_privacy:
            # Privacy child views own local QSS; add generic colors only to the
            # currently selected child, never to the QTabWidget or Settings root.
            self._apply_settings_dynamic_theme_layer(active_root, mode)
        else:
            signature = (str(mode), visual_theme_key())
            stylesheet = self._settings_stylesheet_cache.get(signature)
            if stylesheet is not None:
                self._apply_settings_dynamic_theme_layer(
                    active_root, mode, local_stylesheet=stylesheet
                )
                active_root._torproxy_settings_style_key = signature
            else:
                self._apply_settings_dynamic_theme_layer(active_root, mode)

        self._apply_control_theme(active_root, p)

    @staticmethod
    def _style_settings_loading_widget(widget, p) -> None:
        """Keep small lazy-page placeholders aligned with the active palette."""
        signature = (
            p.text, p.danger, p.accent, p.field, p.border, p.hover,
            visual_theme_key(),
        )
        if getattr(widget, "_torproxy_loading_style_key", None) == signature:
            return
        widget.setStyleSheet(f"""
            QWidget#settingsPageLoading {{ background: transparent; }}
            QLabel#settingsPageLoadingLabel {{ color: {p.text}; font-size: 10pt; font-weight: 650; }}
            QLabel#settingsPageLoadingError {{ color: {p.danger}; font-size: 9pt; }}
            QProgressBar#settingsPageLoadingProgress {{
                background: {p.border}; border: none; border-radius: 3px;
            }}
            QProgressBar#settingsPageLoadingProgress::chunk {{
                background: {p.accent}; border-radius: 3px; width: 28px;
            }}
            QPushButton#settingsPageRetryButton {{
                min-height: 28px; padding: 0 12px; color: {p.text};
                background: {p.field}; border: 1px solid {p.border}; border-radius: 7px;
                font-weight: 650;
            }}
            QPushButton#settingsPageRetryButton:hover {{
                background: {p.hover}; border-color: {p.accent};
            }}
        """)
        widget._torproxy_loading_style_key = signature

    def apply_theme(self, mode):
        p = desktop_palette(mode)
        border, accent, hover = p.border, p.accent, p.hover
        panel, field = p.surface, p.field
        text, muted, disabled = p.text, p.muted, p.disabled
        stylesheet_key = (str(mode), visual_theme_key())
        stylesheet = self._settings_stylesheet_cache.get(stylesheet_key)
        if stylesheet is None:
            stylesheet = f"""
            QWidget#settingsPageContent {{ background: {p.canvas}; }}
            QLabel {{ color: {text}; background: transparent; border: none; }}
            QWidget#settingsNavigation {{ background: {p.header}; border: 1px solid {border}; border-radius: 9px; }}
            QToolButton#settingsBrandButton {{
                color: {text}; background: transparent; border: 1px solid transparent;
                border-radius: 7px; padding: 3px 8px; font-size: 10pt; font-weight: 800;
            }}
            QToolButton#settingsBrandButton:hover {{
                color: {accent}; background: {hover}; border-color: {border};
            }}
            QToolButton#settingsBrandButton:focus {{
                border-color: {accent};
            }}
            QTabWidget#privacyRuleTabs::pane {{
                background: transparent; border: 1px solid {border}; border-radius: 9px;
                top: -1px;
            }}
            QTabWidget#privacyRuleTabs QTabBar::tab {{
                color: {muted}; background: transparent; border: 1px solid transparent;
                border-radius: 7px; padding: 7px 13px; margin: 0 3px 4px 0;
                min-height: 28px; font-weight: 650;
            }}
            QTabWidget#privacyRuleTabs QTabBar::tab:selected {{
                color: {accent}; background: {p.selected}; border-color: {border};
                font-weight: 750;
            }}
            QTabWidget#privacyRuleTabs QTabBar::tab:hover:!selected {{
                background: {hover}; border-color: {border};
            }}
            QLabel#settingsSectionTitle {{ font-size: 11pt; font-weight: 700; color: {text}; padding: 2px 0; }}
            QLabel#settingsDescription {{ color: {muted}; font-size: 9pt; padding: 0; }}
            QLabel#settingsFieldLabel {{ color: {text}; font-weight: 650; }}
            QLabel#signatureVerificationDetails {{ color: {muted}; background: transparent; padding: 3px 0; }}
            QLabel#globalShortcutStatus {{ background: transparent; font-size: 10px; }}
            QLabel#bridgeInputStatus {{ color: {muted}; background: transparent; font-size: 10px; padding: 2px 1px; }}
            QLabel#bridgeCountLabel {{ color: {accent}; background: transparent; font-size: 10px; font-weight: 750; }}
            QLabel#bridgeEmptyState {{ color: {muted}; background: {panel}; border: 1px dashed {border}; border-radius: 8px; padding: 13px; font-size: 10px; }}
            QFrame#bridgeCard {{ background: {panel}; border: 1px solid {border}; border-radius: 9px; }}
            QFrame#bridgeCard:hover {{ border-color: {accent}; }}
            QFrame#torServiceCard {{ background: {panel}; border: 1px solid {border}; border-radius: 9px; }}
            QFrame#torServiceCard:hover {{ border-color: {accent}; }}
            QLabel#torServiceStatus {{ color: {muted}; background: {field}; border: 1px solid {border}; border-radius: 6px; padding: 3px 7px; font-size: 8px; font-weight: 800; }}
            QLabel#torServiceStatus[serviceState="ready"] {{ color: {p.success}; }}
            QLabel#torServiceStatus[serviceState="failed"] {{ color: {p.danger}; }}
            QLabel#bridgeTransportBadge {{ color: {accent}; background: {hover}; border: 1px solid {border}; border-radius: 5px; padding: 3px 7px; font-size: 8px; font-weight: 800; }}
            QLabel#bridgeEndpoint {{ color: {text}; background: transparent; font-family: Consolas, monospace; font-size: 10pt; font-weight: 700; }}
            QLabel#bridgeRecordOptions {{ color: {muted}; background: transparent; font-family: Consolas, monospace; font-size: 8pt; }}
            QLabel#bridgeUsageStatus {{ color: {muted}; background: transparent; font-size: 9px; font-weight: 600; padding-top: 2px; }}
            QLabel#bridgeUsageStatus[usageState="active"] {{ color: {p.success}; font-weight: 800; }}
            QLabel#bridgeUsageStatus[usageState="waiting"] {{ color: {accent}; }}
            QLabel#bridgeUsageStatus[usageState="inactive"] {{ color: {muted}; }}
            QPushButton#bridgeCardAction, QPushButton#bridgeCardRemove {{ min-height: 30px; min-width: 32px; padding: 0; border: 1px solid {border}; border-radius: 7px; background: transparent; }}
            QPushButton#bridgeCardAction:hover {{ background: {hover}; border-color: {accent}; }}
            QPushButton#bridgeCardRemove:hover {{ background: rgba(227, 107, 117, 0.13); border-color: #e36b75; }}
            QPushButton#bridgeCardAction:disabled, QPushButton#bridgeCardRemove:disabled {{ color: {disabled}; background: transparent; }}
            QLabel#themeModeValue {{ color: {accent}; background: transparent; font-size: 10px; font-weight: 800; min-width: 82px; }}
            QWidget#themeModeSelector {{
                background: {field}; border: 1px solid {border};
                border-radius: 9px; padding: 2px;
            }}
            QPushButton#themeModeOption {{
                min-height: 29px; min-width: 58px; padding: 0 9px;
                color: {muted}; background: transparent; border: 1px solid transparent;
                border-radius: 7px; font-size: 9px; font-weight: 700;
            }}
            {navigation_styles(p, "QPushButton#themeModeOption")}
            QCheckBox#confirmExitPreference {{ color: {text}; background: transparent; spacing: 8px; font-weight: 650; }}
            QPushButton#settingsNavButton {{
                min-height: 34px; padding: 0 6px; spacing: 6px; font-size: 9pt;
                border: 1px solid transparent; border-radius: 7px;
                background: transparent; color: {text}; font-weight: 650;
            }}
            {navigation_styles(p, "QPushButton#settingsNavButton")}
            QPushButton#settingsNavButton:checked {{
                color: #ffffff;
                background: {p.primary};
                border: 1px solid {p.primary};
                font-weight: 750;
            }}
            QPushButton#settingsNavButton:checked:hover,
            QPushButton#settingsNavButton:checked:pressed {{
                color: #ffffff;
                background: {p.primary_hover};
                border-color: {p.primary_hover};
            }}
            QStackedWidget#settingsPages {{ border: none; background: transparent; }}
            QScrollArea#settingsScrollArea {{ background: {p.canvas}; border: none; }}
            QWidget#settingsPageLoading {{ background: transparent; }}
            QLabel#settingsPageLoadingLabel {{ color: {muted}; font-size: 10pt; font-weight: 650; }}
            QLabel#settingsPageLoadingError {{ color: {p.danger}; font-size: 9pt; }}
            QProgressBar#settingsPageLoadingProgress {{
                background: {border}; border: none; border-radius: 3px;
            }}
            QProgressBar#settingsPageLoadingProgress::chunk {{
                background: {accent}; border-radius: 3px; width: 28px;
            }}
            QPushButton#settingsPageRetryButton {{
                min-height: 28px; padding: 0 12px; color: {text};
                background: {field}; border: 1px solid {border}; border-radius: 7px;
                font-weight: 650;
            }}
            QPushButton#settingsPageRetryButton:hover {{
                background: {hover}; border-color: {accent};
            }}
            QFrame#settingsRowCard, QFrame#windowBorderRow {{
                background: transparent; border: none; border-bottom: 1px solid {border}; border-radius: 0;
            }}
            QLineEdit, QTextEdit, QComboBox, QAbstractSpinBox {{
                min-height: 31px; background: {field}; color: {text};
                border: 1px solid {border}; border-left: 1px solid {border};
                border-radius: 8px; padding: 5px 9px;
                selection-background-color: {p.primary}; selection-color: #ffffff;
            }}
            QAbstractSpinBox, QSpinBox, QDoubleSpinBox {{
                border-top: 1px solid {border}; border-right: 1px solid {border};
                border-bottom: 1px solid {border}; border-left: 1px solid {border};
                border-radius: 8px; padding-left: 9px; padding-right: 22px;
            }}
            QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QAbstractSpinBox:focus {{
                border: 1px solid {accent}; border-left: 1px solid {accent};
            }}
            QComboBox#visualThemeSelector:hover,
            QComboBox#visualThemeSelector[popupOpen="true"] {{
                border-color: {accent};
            }}
            QComboBox#visualThemeSelector[popupOpen="true"] {{
                background: {p.selected};
            }}
            QLineEdit:disabled, QTextEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled {{
                color: {disabled}; background: {panel}; border-color: {border};
            }}
            QComboBox::drop-down {{
                subcontrol-origin: padding; subcontrol-position: right center;
                width: 25px; border: none; border-left: 1px solid {border};
                background: {field}; border-top-right-radius: 6px; border-bottom-right-radius: 6px;
            }}
            QComboBox QAbstractItemView, QAbstractItemView {{
                background: {panel}; color: {text};
                selection-background-color: {p.selected}; selection-color: {text};
            }}
            QComboBox QAbstractItemView::item, QAbstractItemView::item {{
                min-height: 26px; padding: 5px 9px;
            }}
            QComboBox QAbstractItemView::item:selected, QAbstractItemView::item:selected {{
                background: {p.selected}; color: {text};
            }}
            QAbstractSpinBox::up-button {{
                subcontrol-origin: padding; subcontrol-position: top right;
                width: 17px; margin: 2px 2px 0 0;
                background: transparent; border: none;
                border-top-right-radius: 4px;
            }}
            QAbstractSpinBox::down-button {{
                subcontrol-origin: padding; subcontrol-position: bottom right;
                width: 17px; margin: 0 2px 2px 0;
                background: transparent; border: none;
                border-bottom-right-radius: 4px;
            }}
            QAbstractSpinBox::up-button:hover,
            QAbstractSpinBox::down-button:hover {{
                background: {hover};
            }}
            QPushButton#settingsActionButton {{
                min-height: 32px; padding: 0 11px; border: 1px solid {border};
                border-radius: 7px; background: transparent; color: {text}; font-weight: 650;
            }}
            QPushButton#settingsActionButton:hover {{ background: {hover}; border-color: {accent}; }}
            QCheckBox {{ spacing: 7px; color: {text}; background: transparent; }}
            QCheckBox::indicator {{ width: 16px; height: 16px; margin-left: 1px; }}
            QCheckBox:disabled {{ color: {disabled}; }}

            """
            self._settings_stylesheet_cache[stylesheet_key] = stylesheet
        self._apply_settings_chrome_theme(p, mode)
        # Local nested views rebuild their own QSS, so refresh them before the
        # generic active-page layer. Applying the shared layer first allowed a
        # Privacy/Custom Tor page's apply_theme() to silently discard it.
        if self.page_setting.currentIndex() == self.TOR_PAGE_INDEX:
            tor_services_panel = getattr(self, "tor_services_panel", None)
            if tor_services_panel is not None:
                tor_services_panel.apply_theme(mode)
        elif (
            self.page_setting.currentIndex() == self.PRIVACY_PAGE_INDEX
            and self.privacy_tabs is not None
        ):
            active_privacy_page = self.privacy_tabs.currentWidget()
            apply_theme = getattr(active_privacy_page, "apply_theme", None)
            if callable(apply_theme):
                apply_theme(mode)
        self._apply_active_settings_stylesheet(mode, p)
        # Hidden destinations receive their cached content stylesheet and
        # control palette when the user opens them.
        self._sync_settings_nav_icons(mode)
        self.settings_brand_button.setIcon(qta.icon("fa6s.code", color=p.accent))
        self._sync_theme_action_icons(p)
        bridge_cards_host = getattr(self, "bridge_cards_host", None)
        if bridge_cards_host is not None:
            for button in bridge_cards_host.findChildren(QPushButton):
                if button.objectName() == "bridgeCardAction":
                    self._refresh_bridge_copy_icon(button, p)
                elif button.objectName() == "bridgeCardRemove":
                    button.setIcon(qta.icon("fa6s.trash-can", color=p.danger))

        developer_page = getattr(self, "_developer_settings_page", None)
        if developer_page is not None:
            developer_page.apply_theme(mode)
            developer_page.refresh_language(str(CONFIG.get("language", "en") or "en"))

    @staticmethod
    def _apply_settings_scroll_surface_theme(scroll_area, p) -> None:
        """Repaint the QScrollArea viewport with the selected Settings canvas.

        QDarkStyle paints QAbstractScrollArea viewports using its startup
        stylesheet. The Settings content is intentionally transparent, so a
        palette-only update on the page stack can leave a light viewport behind
        newly applied dark text (or the reverse).
        """
        if not isinstance(scroll_area, QScrollArea):
            return
        viewport = scroll_area.viewport()
        if viewport is None:
            return

        viewport.setObjectName("settingsScrollViewport")
        palette = QPalette(viewport.palette())
        for group in (
            QPalette.ColorGroup.Active,
            QPalette.ColorGroup.Inactive,
            QPalette.ColorGroup.Disabled,
        ):
            palette.setColor(group, QPalette.ColorRole.Window, QColor(p.canvas))
            palette.setColor(group, QPalette.ColorRole.Base, QColor(p.canvas))
            palette.setColor(group, QPalette.ColorRole.WindowText, QColor(p.text))
            palette.setColor(group, QPalette.ColorRole.Text, QColor(p.text))
        viewport.setPalette(palette)
        viewport.setBackgroundRole(QPalette.ColorRole.Window)

        stylesheet = (
            "QWidget#settingsScrollViewport "
            f"{{ background-color: {p.canvas}; }}"
        )
        if viewport.styleSheet() != stylesheet:
            viewport.setStyleSheet(stylesheet)
        viewport.setAutoFillBackground(True)

    @staticmethod
    def _apply_control_theme(root, p):
        # One traversal is enough. Multiple findChildren() calls repeatedly walk
        # the same (potentially large) Settings subtree on every theme change.
        input_types = (QLineEdit, QTextEdit, QComboBox, QAbstractSpinBox)
        placeholder_color = QColor(p.muted)
        for widget in (root, *root.findChildren(QWidget)):
            if isinstance(widget, input_types):
                # QSS owns the input surface; only the placeholder role needs
                # an explicit palette override for Qt 6.
                palette = widget.palette()
                if palette.color(QPalette.ColorRole.PlaceholderText) != placeholder_color:
                    palette.setColor(QPalette.ColorRole.PlaceholderText, placeholder_color)
                    widget.setPalette(palette)
                if widget.autoFillBackground():
                    widget.setAutoFillBackground(False)
                if isinstance(widget, VisualThemeComboBox):
                    widget.set_popup_theme(
                        CONFIG.get("mode", "dark"), visual_theme_key()
                    )
            elif isinstance(widget, ThemeAwareCheckBox):
                widget.set_theme_palette(p)

    def _sync_theme_action_icons(self, p, index=None):
        for page, name, icon in (
            (self.PROXY_PAGE_INDEX, "btn_qrcode", "fa6s.qrcode"),
            (self.TOR_PAGE_INDEX, "btn_open_application_log", "fa6s.file-lines"),
            (self.RECOVERY_PAGE_INDEX, "btn_tunnel_recovery", "fa6s.broom"),
        ):
            button = getattr(self, name, None)
            if button is not None and index in (None, page):
                button.setIcon(qta.icon(icon, color=p.text))

    @staticmethod
    def _section_title(text):
        label = QLabel(text)
        label.setObjectName("settingsSectionTitle")
        return label

    @staticmethod
    def _description(text):
        label = QLabel(text)
        label.setObjectName("settingsDescription")
        label.setWordWrap(True)
        return label

    def initialize_first_page(self):
        self.first_page_layout.addWidget(self._section_title("Appearance"))
        self.first_page_layout.addWidget(
            self._description("Follow your operating system appearance, or choose a fixed light or dark theme.")
        )
        theme_row = QFrame(self)
        theme_row.setObjectName("settingsRowCard")
        mode_layout = QHBoxLayout(theme_row)
        mode_layout.setContentsMargins(14, 10, 14, 10)
        mode_layout.setSpacing(12)

        theme_copy = QVBoxLayout()
        theme_copy.setSpacing(3)
        theme_label = QLabel("Light and dark mode")
        theme_label.setObjectName("settingsFieldLabel")
        theme_description = self._description("System follows your desktop setting and updates when it changes.")
        theme_copy.addWidget(theme_label)
        theme_copy.addWidget(theme_description)
        mode_layout.addLayout(theme_copy, 1)

        self.theme_mode_label = QLabel(self._theme_mode_status_text())
        self.theme_mode_label.setObjectName("themeModeValue")
        mode_layout.addWidget(self.theme_mode_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.theme_mode_selector = QWidget(theme_row)
        self.theme_mode_selector.setObjectName("themeModeSelector")
        selector_layout = QHBoxLayout(self.theme_mode_selector)
        selector_layout.setContentsMargins(2, 2, 2, 2)
        selector_layout.setSpacing(2)
        self.theme_mode_group = QButtonGroup(self)
        self.theme_mode_group.setExclusive(True)
        self.theme_mode_buttons = {}
        for preference, label in (("system", "System"), ("light", "Light"), ("dark", "Dark")):
            button = QPushButton(label, self.theme_mode_selector)
            button.setObjectName("themeModeOption")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setToolTip({
                "system": "Follow the operating system appearance",
                "light": "Always use the light theme",
                "dark": "Always use the dark theme",
            }[preference])
            button.clicked.connect(
                lambda _checked=False, selected=preference: self.change_mode(selected)
            )
            self.theme_mode_group.addButton(button)
            self.theme_mode_buttons[preference] = button
            selector_layout.addWidget(button)
        mode_layout.addWidget(self.theme_mode_selector, 0, Qt.AlignmentFlag.AlignVCenter)
        self._sync_theme_preference_controls()
        self.first_page_layout.addWidget(theme_row)

        visual_row = QFrame(self)
        visual_row.setObjectName("settingsRowCard")
        visual_layout = QHBoxLayout(visual_row)
        visual_layout.setContentsMargins(14, 10, 14, 10)
        visual_layout.setSpacing(12)
        visual_copy = QVBoxLayout()
        visual_copy.setSpacing(3)
        visual_label = QLabel("Visual theme", visual_row)
        visual_label.setObjectName("settingsFieldLabel")
        visual_copy.addWidget(visual_label)
        visual_copy.addWidget(self._description(
            "Choose a color palette and Connect animation. Works in light and dark mode."
        ))
        visual_layout.addLayout(visual_copy, 1)
        self.visual_theme_selector = VisualThemeComboBox(visual_row)
        self.visual_theme_selector.setObjectName("visualThemeSelector")
        self.visual_theme_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        visual_label.setBuddy(self.visual_theme_selector)
        self.visual_theme_selector.setAccessibleName("Visual theme")
        for key, theme in VISUAL_THEMES.items():
            self.visual_theme_selector.addItem(theme.name, key)
        self._sync_visual_theme_control()
        self.visual_theme_selector.activated.connect(self.change_visual_theme)
        visual_layout.addWidget(self.visual_theme_selector)
        self.first_page_layout.addWidget(visual_row)

        image_row = QFrame(self)
        image_row.setObjectName("settingsRowCard")
        image_layout = QHBoxLayout(image_row)
        image_layout.setContentsMargins(14, 10, 14, 10)
        image_layout.setSpacing(12)

        image_copy = QVBoxLayout()
        image_copy.setSpacing(3)
        image_title = QLabel("Connect button image", image_row)
        image_title.setObjectName("settingsFieldLabel")
        image_description = self._description(
            "Show the TorProxy icon on the Home Connect and Disconnect button."
        )
        image_copy.addWidget(image_title)
        image_copy.addWidget(image_description)
        image_layout.addLayout(image_copy, 1)

        self.chk_connect_button_image = ThemeAwareCheckBox("Show image", image_row)
        self.chk_connect_button_image.setObjectName("connectButtonImagePreference")
        self.chk_connect_button_image.setChecked(
            bool(CONFIG.get("connect_button_show_image", False))
        )
        image_title.setBuddy(self.chk_connect_button_image)
        self.chk_connect_button_image.toggled.connect(
            self._set_connect_button_image_preference
        )
        image_layout.addWidget(
            self.chk_connect_button_image, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.first_page_layout.addWidget(image_row)

        border_row = QFrame(self)
        border_row.setObjectName("windowBorderRow")
        border_layout = QHBoxLayout(border_row)
        border_layout.setContentsMargins(14, 10, 14, 10)
        border_layout.setSpacing(12)

        border_copy = QVBoxLayout()
        border_copy.setSpacing(3)
        border_title = QLabel("Window border thickness")
        border_title.setObjectName("settingsFieldLabel")
        border_description = self._description(
            "Adjust the visible outline around the entire TorProxy window. Set to 0 to hide it."
        )
        border_copy.addWidget(border_title)
        border_copy.addWidget(border_description)
        border_layout.addLayout(border_copy, 1)

        self.window_border_width_input = NoWheelSpinBox(border_row)
        self.window_border_width_input.setObjectName("windowBorderWidth")
        self.window_border_width_input.setRange(0, 8)
        self.window_border_width_input.setValue(
            int(CONFIG.get("window_border_width", 1))
        )
        self.window_border_width_input.setSuffix(" px")
        self.window_border_width_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.window_border_width_input.setFixedWidth(104)
        self.window_border_width_input.setMinimumHeight(32)
        self.window_border_width_input.setToolTip("Set to 0 to hide the window border.")
        self.window_border_width_input.valueChanged.connect(
            self._set_window_border_width
        )
        border_layout.addWidget(
            self.window_border_width_input, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.first_page_layout.addWidget(border_row)
        # This control adjusts TorProxy's custom Windows frame. Linux leaves
        # the complete outer frame and corner policy to its window manager.
        border_row.setVisible(IS_WINDOWS)

        language_row = QFrame(self)
        language_row.setObjectName("settingsRowCard")
        language_layout = QHBoxLayout(language_row)
        language_layout.setContentsMargins(14, 10, 14, 10)
        language_layout.setSpacing(12)

        language_copy = QVBoxLayout()
        language_copy.setSpacing(3)
        language_title = QLabel("Language")
        language_title.setObjectName("settingsFieldLabel")
        language_description = self._description(
            "Choose the language used by TorProxy. Settings and Help follow the selected language's reading direction; other pages remain left-to-right."
        )
        language_copy.addWidget(language_title)
        language_copy.addWidget(language_description)
        language_layout.addLayout(language_copy, 1)

        self.language_value_label = QLabel(
            "Persian" if CONFIG.get("language", "en") == "fa" else "English"
        )
        self.language_value_label.setObjectName("themeModeValue")
        language_layout.addWidget(self.language_value_label, 0, Qt.AlignmentFlag.AlignVCenter)

        self.language_selector = QWidget(language_row)
        self.language_selector.setObjectName("themeModeSelector")
        language_selector_layout = QHBoxLayout(self.language_selector)
        language_selector_layout.setContentsMargins(2, 2, 2, 2)
        language_selector_layout.setSpacing(2)
        self.language_group = QButtonGroup(self)
        self.language_group.setExclusive(True)
        self.language_buttons = {}
        for language, label in (("en", "English"), ("fa", "Persian")):
            button = QPushButton(label, self.language_selector)
            button.setObjectName("themeModeOption")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, selected=language: self.change_language(selected)
            )
            self.language_group.addButton(button)
            self.language_buttons[language] = button
            language_selector_layout.addWidget(button)
        language_layout.addWidget(
            self.language_selector, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self._sync_language_controls()
        self.first_page_layout.addWidget(language_row)

        self.first_page_layout.addWidget(self._section_title("Application behavior"))
        exit_row = QFrame(self)
        exit_row.setObjectName("settingsRowCard")
        exit_layout = QHBoxLayout(exit_row)
        exit_layout.setContentsMargins(14, 10, 14, 10)
        exit_layout.setSpacing(12)
        exit_copy = QVBoxLayout()
        exit_copy.setSpacing(3)
        exit_title = QLabel("Exit confirmation")
        exit_title.setObjectName("settingsFieldLabel")
        exit_description = self._description(
            "Ask before shutting down TorProxy. This setting is saved and can be changed later."
        )
        exit_copy.addWidget(exit_title)
        exit_copy.addWidget(exit_description)
        exit_layout.addLayout(exit_copy, 1)
        self.chk_confirm_exit = ThemeAwareCheckBox("Ask before exit", self)
        self.chk_confirm_exit.setObjectName("confirmExitPreference")
        self.chk_confirm_exit.setChecked(bool(CONFIG["confirm_exit"]))
        self.chk_confirm_exit.toggled.connect(self._set_confirm_exit_preference)
        exit_layout.addWidget(self.chk_confirm_exit, 0, Qt.AlignmentFlag.AlignVCenter)
        self.first_page_layout.addWidget(exit_row)

        self.first_page_layout.addWidget(self._section_title("Application logging"))
        logging_row = QFrame(self)
        logging_row.setObjectName("settingsRowCard")
        logging_layout = QHBoxLayout(logging_row)
        logging_layout.setContentsMargins(14, 10, 14, 10)
        logging_layout.setSpacing(12)

        logging_copy = QVBoxLayout()
        logging_copy.setSpacing(3)
        logging_title = QLabel("Log level")
        logging_title.setObjectName("settingsFieldLabel")
        logging_description = self._description(
            "Choose how much detail TorProxy writes to its log. Debug mode adds diagnostic detail; review logs before sharing them."
        )
        logging_copy.addWidget(logging_title)
        logging_copy.addWidget(logging_description)
        logging_layout.addLayout(logging_copy, 1)

        self.log_level_selector = QComboBox(logging_row)
        self.log_level_selector.setObjectName("applicationLogLevel")
        for label, value in (
            ("Debug", "DEBUG"),
            ("Info", "INFO"),
            ("Warning", "WARNING"),
            ("Error", "ERROR"),
            ("Critical", "CRITICAL"),
        ):
            self.log_level_selector.addItem(label, value)
        current_log_level = str(CONFIG.get("log_level", "INFO") or "INFO").upper()
        selected_log_level = self.log_level_selector.findData(current_log_level)
        self.log_level_selector.setCurrentIndex(
            selected_log_level if selected_log_level >= 0 else self.log_level_selector.findData("INFO")
        )
        self.log_level_selector.currentIndexChanged.connect(
            lambda _index: self._set_log_level_preference(
                str(self.log_level_selector.currentData() or "INFO")
            )
        )
        self.log_level_selector.setToolTip(
            "DEBUG records more diagnostic information. INFO is the recommended default."
        )
        logging_layout.addWidget(self.log_level_selector, 0, Qt.AlignmentFlag.AlignVCenter)

        self.btn_open_application_log = QPushButton("Open application log", logging_row)
        self.btn_open_application_log.setObjectName("settingsActionButton")
        self.btn_open_application_log.setIcon(
            qta.icon("fa6s.file-lines", color=desktop_palette(CONFIG["mode"]).text)
        )
        self.btn_open_application_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_application_log.clicked.connect(self.open_application_log)
        logging_layout.addWidget(
            self.btn_open_application_log, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.first_page_layout.addWidget(logging_row)

        self.first_page_layout.addStretch(1)

    def initialize_tor_circuit_settings(self):
        """Keep circuit lifecycle controls with the other Main Tor parameters."""
        self.tor_page_layout.addWidget(self._section_title("Circuit behavior"))
        self.tor_page_layout.addWidget(
            self._description("These values are used when Tor starts. Changing them while connected applies them on the next connection.")
        )

        max_row = QFrame(self)
        max_row.setObjectName("settingsRowCard")
        max_circuit_dirtiness_layout = QHBoxLayout(max_row)
        max_circuit_dirtiness_layout.setContentsMargins(14, 10, 14, 10)
        max_circuit_dirtiness_layout.addWidget(QLabel("Max circuit dirtiness (seconds)"))
        self.tor_page_layout.addWidget(max_row)

        # read from parent.tor if available, else from CONFIG or fallback
        try:
            start_val = getattr(self._parent.proxyWidget.tor, "MaxCircuitDirtiness")
            if start_val is None:
                start_val = CONFIG["MaxCircuitDirtiness"] or 10
        except Exception:
            start_val = CONFIG["MaxCircuitDirtiness"] or 10

        self.inp_MaxCircuitDirtiness = QLineEdit(str(start_val))
        self.inp_MaxCircuitDirtiness.setPlaceholderText("10–86400 seconds")
        self.inp_MaxCircuitDirtiness.setMaximumWidth(180)
        self.inp_MaxCircuitDirtiness.setToolTip("How long a circuit may be reused before Tor considers building another one.")
        max_circuit_dirtiness_layout.addWidget(self.inp_MaxCircuitDirtiness)
        self.inp_MaxCircuitDirtiness.textChanged.connect(self.MaxCircuitDirtiness_changed)
        self.lbl_MaxCircuitDirtiness = QLabel(CORRECT)
        max_circuit_dirtiness_layout.addWidget(self.lbl_MaxCircuitDirtiness)

        new_period_row = QFrame(self)
        new_period_row.setObjectName("settingsRowCard")
        new_period_layout = QHBoxLayout(new_period_row)
        new_period_layout.setContentsMargins(14, 10, 14, 10)
        new_period_layout.addWidget(QLabel("New circuit period (seconds)"))
        self.inp_NewCircuitPeriod = QLineEdit(str(CONFIG["NewCircuitPeriod"]))
        self.inp_NewCircuitPeriod.setPlaceholderText("10–86400 seconds")
        self.inp_NewCircuitPeriod.setMaximumWidth(180)
        self.inp_NewCircuitPeriod.setToolTip("Tor's circuit-building interval; this does not automatically request NEWNYM.")
        new_period_layout.addWidget(self.inp_NewCircuitPeriod)
        self.lbl_NewCircuitPeriod = QLabel(CORRECT)
        new_period_layout.addWidget(self.lbl_NewCircuitPeriod)
        self.tor_page_layout.addWidget(new_period_row)
        self.inp_NewCircuitPeriod.textChanged.connect(self.NewCircuitPeriod_changed)

        # Automatic identity rotation is intentionally disabled by default.
        identity_note = QLabel(
            "Identity changes remain manual. Tor rate-limits NEWNYM; requesting it does not guarantee a new exit IP."
        )
        identity_note.setObjectName("settingsDescription")
        identity_note.setWordWrap(True)
        self.tor_page_layout.addWidget(identity_note)



    def initialize_tor_page(self):
        """Collect Tor circuit, instance-pool, concurrency and bundle-trust settings."""
        self.tor_page_layout.addWidget(self._section_title("Main Tor settings"))
        self.initialize_tor_circuit_settings()
        self.tor_page_layout.addSpacing(10)
        self.initialize_tor_services_page()
        self.tor_page_layout.addSpacing(10)
        self.initialize_tor_bundle_trust_settings()
        self.tor_page_layout.addSpacing(10)
        self.initialize_tor_log_storage_settings()
        self.tor_page_layout.addStretch(1)

    def initialize_tor_log_storage_settings(self):
        """Configure one shared size limit for every managed Tor runtime log."""
        self.tor_page_layout.addWidget(self._section_title("Tor log storage"))
        self.tor_page_layout.addWidget(
            self._description(
                "Set the maximum size of each Tor runtime log in megabytes. Oldest entries are trimmed first. "
                "This shared limit applies to Main Tor, every Custom Tor profile, and Developer Tor."
            )
        )
        log_limit_row = QFrame(self)
        log_limit_row.setObjectName("settingsRowCard")
        log_limit_layout = QHBoxLayout(log_limit_row)
        log_limit_layout.setContentsMargins(14, 10, 14, 10)
        log_limit_layout.setSpacing(12)
        log_limit_copy = QVBoxLayout()
        log_limit_copy.setSpacing(3)
        log_limit_title = QLabel("Maximum Tor log size")
        log_limit_title.setObjectName("settingsFieldLabel")
        self.lbl_tor_log_limit_status = self._description(
            "The same limit is used by Main Tor, Custom Tor, and Developer Tor."
        )
        log_limit_copy.addWidget(log_limit_title)
        log_limit_copy.addWidget(self.lbl_tor_log_limit_status)
        log_limit_layout.addLayout(log_limit_copy, 1)
        self.spin_tor_log_max_mb = QSpinBox(log_limit_row)
        self.spin_tor_log_max_mb.setObjectName("torLogMaxSize")
        self.spin_tor_log_max_mb.setRange(1, 1024)
        self.spin_tor_log_max_mb.setSingleStep(1)
        self.spin_tor_log_max_mb.setSuffix(" MB")
        self.spin_tor_log_max_mb.setValue(int(CONFIG.get("tor_log_max_mb", 50)))
        self.spin_tor_log_max_mb.setToolTip(
            "Maximum size of each Tor runtime log. Allowed range: 1–1024 MB."
        )
        self.spin_tor_log_max_mb.valueChanged.connect(self._tor_log_limit_changed)
        log_limit_layout.addWidget(self.spin_tor_log_max_mb, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tor_page_layout.addWidget(log_limit_row)

    def initialize_bridges_page(self):
        # Settings can exist before startup bridge pruning or profile updates.
        # Read the authoritative persisted values when the Bridges tab is built.
        initial_bridge_text = str(CONFIG.get("bridges", "") or "")
        initial_bridges = parse_bridge_text(initial_bridge_text)
        self._saved_bridge_records = initial_bridges.records
        self._bridge_transport = str(CONFIG.get("bridge_transport", "direct") or "direct")
        self._bridge_profiles = dict(CONFIG.get("bridge_profiles", {}) or {})
        self._bridge_usage_enabled = bool(CONFIG.get("bridge", False))
        self._bridge_input_invalid = bool(initial_bridges.invalid_records)
        self.bridges_page_layout.addWidget(self._section_title("Bridge configuration"))
        description = self._description(
            "Paste complete Tor bridge records below. TorProxy detects adjacent records, fixes spacing, and stores one bridge per line. "
            "Each saved bridge appears as its own card so you can copy or remove it separately."
        )
        self.bridge_description = description
        self.bridges_page_layout.addWidget(description)

        bridge_help_row = QFrame(self)
        self.bridge_help_row = bridge_help_row
        bridge_help_row.setObjectName("settingsRowCard")
        bridge_help_layout = QHBoxLayout(bridge_help_row)
        bridge_help_layout.setContentsMargins(14, 8, 12, 8)
        bridge_help_layout.setSpacing(10)
        bridge_help_label = QLabel("How to get Tor bridges?", bridge_help_row)
        bridge_help_label.setObjectName("settingsFieldLabel")
        bridge_help_layout.addWidget(bridge_help_label, 1)
        self.btn_bridge_help = QPushButton("?", bridge_help_row)
        self.btn_bridge_help.setObjectName("settingsActionButton")
        self.btn_bridge_help.setFixedSize(30, 30)
        self.btn_bridge_help.setToolTip("Open official Tor Project bridge sources")
        self.btn_bridge_help.setAccessibleName("How to get Tor bridges")
        self.btn_bridge_help.clicked.connect(self.show_bridge_help_menu)
        bridge_help_layout.addWidget(self.btn_bridge_help, 0, Qt.AlignmentFlag.AlignVCenter)
        self.bridges_page_layout.addWidget(bridge_help_row)

        sni_row = QFrame(self)
        self.bridge_sni_row = sni_row
        sni_row.setObjectName("settingsRowCard")
        sni_layout = QVBoxLayout(sni_row)
        sni_layout.setContentsMargins(14, 10, 14, 10)
        sni_layout.setSpacing(6)
        sni_title = QLabel("WebTunnel SNI imitation (optional)", sni_row)
        sni_title.setObjectName("settingsFieldLabel")
        sni_layout.addWidget(sni_title)
        self.cmb_webtunnel_sni = QComboBox(sni_row)
        self.cmb_webtunnel_sni.setObjectName("webtunnelSniInput")
        self.cmb_webtunnel_sni.setEditable(True)
        self.cmb_webtunnel_sni.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cmb_webtunnel_sni.setToolTip(
            "No override is sent by default. Select a suggested hostname or enter your own DNS hostname. "
            "This adds sni-imitation= to WebTunnel bridge lines in torrc; it does not change the original url= host."
        )
        self.cmb_webtunnel_sni.addItem("Use the hostname in url= (default; no override)", "")
        for hostname in (
            "www.google.com",
            "www.microsoft.com",
            "www.cloudflare.com",
            "www.wikipedia.org",
            "www.apple.com",
        ):
            self.cmb_webtunnel_sni.addItem(hostname, hostname)
        saved_sni = normalize_sni_hostname(str(CONFIG["webtunnel_sni_imitation"] or ""))
        if saved_sni:
            selected_sni_index = self.cmb_webtunnel_sni.findData(saved_sni)
            if selected_sni_index >= 0:
                self.cmb_webtunnel_sni.setCurrentIndex(selected_sni_index)
            else:
                self.cmb_webtunnel_sni.setCurrentIndex(-1)
                self.cmb_webtunnel_sni.setEditText(saved_sni)
        else:
            self.cmb_webtunnel_sni.setCurrentIndex(0)
        self.cmb_webtunnel_sni.activated.connect(
            lambda _index: self.save_webtunnel_sni_imitation()
        )
        self.cmb_webtunnel_sni.lineEdit().editingFinished.connect(
            self.save_webtunnel_sni_imitation
        )
        sni_layout.addWidget(self.cmb_webtunnel_sni)
        sni_note = self._description(
            "Default: off — Lyrebird uses the hostname from each bridge's url=. Custom SNI is added as "
            "sni-imitation= only for WebTunnel bridges and applies on the next Tor start. Not every bridge or "
            "Lyrebird bundle supports SNI imitation; if it fails, return to the default option."
        )
        sni_layout.addWidget(sni_note)
        initial_sni_status = (
            f"Saved SNI override: {saved_sni}. Applies on the next Tor start."
            if saved_sni else
            "Default: no SNI override; Lyrebird uses each WebTunnel bridge's url= hostname."
        )
        self.webtunnel_sni_status = QLabel(initial_sni_status, sni_row)
        self.webtunnel_sni_status.setObjectName("bridgeInputStatus")
        self.webtunnel_sni_status.setWordWrap(True)
        sni_layout.addWidget(self.webtunnel_sni_status)

        self.chk_webtunnel_default_tls = ThemeAwareCheckBox(
            "Use Go's native TLS fingerprint (WebTunnel compatibility mode)", sni_row
        )
        self.chk_webtunnel_default_tls.setObjectName("webtunnelDefaultTlsPreference")
        self.chk_webtunnel_default_tls.setChecked(bool(CONFIG["webtunnel_use_default_tls"]))
        self.chk_webtunnel_default_tls.setToolTip(
            "Adds utls=none to WebTunnel Bridge records. This disables uTLS ClientHello impersonation "
            "and uses Go's native TLS fingerprint. It does not change obfs4 or Snowflake bridges."
        )
        self.chk_webtunnel_default_tls.toggled.connect(self.save_webtunnel_default_tls)
        sni_layout.addWidget(self.chk_webtunnel_default_tls)
        self.bridges_page_layout.addWidget(sni_row)

        self.btn_bridge = ThemeAwareCheckBox("Use Tor bridges", self)
        self.btn_bridge.setChecked(bool(CONFIG["bridge"]))
        self.btn_bridge.stateChanged.connect(self.bridge_state_changed)
        self.bridges_page_layout.addWidget(self.btn_bridge)

        bridge_mode_row = QFrame(self)
        self.bridge_mode_row = bridge_mode_row
        bridge_mode_row.setObjectName("settingsRowCard")
        bridge_mode_layout = QHBoxLayout(bridge_mode_row)
        bridge_mode_layout.setContentsMargins(14, 9, 12, 9)
        bridge_mode_layout.setSpacing(12)
        bridge_mode_copy = QVBoxLayout()
        bridge_mode_copy.setSpacing(3)
        bridge_mode_title = QLabel("Bridge mode", bridge_mode_row)
        bridge_mode_title.setObjectName("settingsFieldLabel")
        bridge_mode_copy.addWidget(bridge_mode_title)
        bridge_mode_copy.addWidget(self._description(
            "Choose one connection mode. Built-in Snowflake and Meek do not need pasted bridge lines; Custom mode does."
        ))
        bridge_mode_layout.addLayout(bridge_mode_copy, 1)
        self.cmb_bridge_mode = QComboBox(bridge_mode_row)
        self.cmb_bridge_mode.setObjectName("bridgeModeSelector")
        self.cmb_bridge_mode.setMinimumWidth(204)
        self.cmb_bridge_mode.addItem("Custom bridge records", "custom")
        self.cmb_bridge_mode.addItem("Built-in Snowflake (no manual lines)", "builtin:snowflake")
        self.cmb_bridge_mode.addItem("Built-in Meek (no manual lines)", "builtin:meek")
        saved_mode = str(CONFIG.get("bridge_mode", "direct") or "direct")
        saved_preset = str(CONFIG.get("builtin_bridge", "snowflake") or "snowflake")
        selected_mode = (
            f"builtin:{saved_preset}"
            if saved_mode == "builtin" and saved_preset in {"snowflake", "meek"}
            else "custom"
        )
        self.cmb_bridge_mode.setCurrentIndex(
            max(0, self.cmb_bridge_mode.findData(selected_mode))
        )
        self.cmb_bridge_mode.currentIndexChanged.connect(self.bridge_mode_changed)
        bridge_mode_layout.addWidget(self.cmb_bridge_mode, 0, Qt.AlignmentFlag.AlignVCenter)
        self.bridges_page_layout.addWidget(bridge_mode_row)

        bridge_transport_row = QFrame(self)

        self.bridge_transport_row = bridge_transport_row
        bridge_transport_row.setObjectName("settingsRowCard")
        bridge_transport_layout = QHBoxLayout(bridge_transport_row)
        bridge_transport_layout.setContentsMargins(14, 9, 12, 9)
        bridge_transport_layout.setSpacing(12)
        bridge_transport_copy = QVBoxLayout()
        bridge_transport_copy.setSpacing(3)
        bridge_transport_title = QLabel("Custom bridge profile", bridge_transport_row)
        bridge_transport_title.setObjectName("settingsFieldLabel")
        bridge_transport_description = self._description(
            "Detected from pasted custom records automatically. Select a type to restore its separately saved manual bridge list."
        )
        bridge_transport_copy.addWidget(bridge_transport_title)
        bridge_transport_copy.addWidget(bridge_transport_description)
        bridge_transport_layout.addLayout(bridge_transport_copy, 1)
        self.cmb_bridge_transport = QComboBox(bridge_transport_row)
        self.cmb_bridge_transport.setObjectName("bridgeTransportSelector")
        self.cmb_bridge_transport.setMinimumWidth(176)
        for label, transport in (
            ("Manual direct bridge records", "direct"),
            ("Manual obfs4 records", "obfs4"),
            ("Manual Snowflake records", "snowflake"),
            ("Manual WebTunnel records", "webtunnel"),
            ("Manual Meek records (meek_lite)", "meek_lite"),
            ("Mixed manual bridge records", "mixed"),
        ):
            self.cmb_bridge_transport.addItem(label, transport)
        selected_transport_index = self.cmb_bridge_transport.findData(self._bridge_transport)
        self.cmb_bridge_transport.setCurrentIndex(
            selected_transport_index if selected_transport_index >= 0 else 0
        )
        self.cmb_bridge_transport.currentIndexChanged.connect(self.bridge_transport_changed)
        bridge_transport_layout.addWidget(
            self.cmb_bridge_transport, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.bridges_page_layout.addWidget(bridge_transport_row)

        self.inp_bridges = _BridgeTextEdit(self, placeholderText=(
            "Paste bridge lines here…\nExample: obfs4 192.0.2.10:443 0123456789ABCDEF0123456789ABCDEF01234567 cert=… iat-mode=0"
        ))
        self.inp_bridges.setObjectName("bridgeRecordsInput")
        self.inp_bridges.setMinimumHeight(104)
        self.inp_bridges.setText(CONFIG["bridges"] or "")
        self.inp_bridges.setEnabled(bool(CONFIG["bridge"]))
        self.inp_bridges.setToolTip(
            "Paste one or many bridges. Records can be separated by newlines or spaces; recognized bridge starts are separated automatically."
        )
        self.inp_bridges.textChanged.connect(self.set_bridges)
        self.bridges_page_layout.addWidget(self.inp_bridges)

        self.bridge_builtin_info = QLabel(
            "No manual bridge lines are required in Built-in mode. TorProxy reads the selected preset from the installed Tor Expert Bundle "
            "and checks the preset, the transport declaration, and the transport executable before Tor starts. If that bundle does not "
            "contain the selected preset, TorProxy reports an error instead of starting with an incomplete configuration.",
            self,
        )
        self.bridge_builtin_info.setObjectName("builtinBridgeInformation")
        self.bridge_builtin_info.setWordWrap(True)
        self.bridges_page_layout.addWidget(self.bridge_builtin_info)

        self.bridge_status_label = QLabel(self)
        self.bridge_status_label.setObjectName("bridgeInputStatus")
        self.bridge_status_label.setWordWrap(True)
        self.bridges_page_layout.addWidget(self.bridge_status_label)

        bridge_list_header = QHBoxLayout()
        bridge_list_title = QLabel("Saved bridge cards", self)
        self.bridge_list_title = bridge_list_title
        bridge_list_title.setObjectName("settingsSectionTitle")
        bridge_list_header.addWidget(bridge_list_title)
        bridge_list_header.addStretch(1)
        self.bridge_count_label = QLabel("0 bridges", self)
        self.bridge_count_label.setObjectName("bridgeCountLabel")
        bridge_list_header.addWidget(self.bridge_count_label)
        self.bridges_page_layout.addLayout(bridge_list_header)

        self.bridge_cards_host = QWidget(self)
        self.bridge_cards_host.setObjectName("bridgeCardsHost")
        self.bridge_cards_layout = QVBoxLayout(self.bridge_cards_host)
        self.bridge_cards_layout.setContentsMargins(0, 0, 0, 0)
        self.bridge_cards_layout.setSpacing(7)
        self.bridges_page_layout.addWidget(self.bridge_cards_host)

        self.btn_qrcode = QPushButton("Import bridges from QR code")
        self.btn_qrcode.setObjectName("settingsActionButton")
        self.btn_qrcode.setIcon(qta.icon(
            "fa6s.qrcode", color="#eff1f4" if CONFIG["mode"] == "dark" else "#202832"
        ))
        self.btn_qrcode.clicked.connect(self.show_qrcode)
        self.bridges_page_layout.addWidget(self.btn_qrcode)

        self.chk_auto_prune_bridges = ThemeAwareCheckBox(
            "Automatically remove confirmed-unreachable bridges", self
        )
        self.chk_auto_prune_bridges.setObjectName("autoPruneBridgesPreference")
        self.chk_auto_prune_bridges.setToolTip(
            "Check bridges independently before connecting and recheck once if real Tor bootstrap times out. "
            "A refused connection or permanent hostname-resolution failure is endpoint-specific; timeouts, resets, "
            "and EOFs need repeated failed dial attempts. Cleanup requires another bridge to complete bootstrap. "
            "Generic SOCKS warnings, DNS-leak notices, missing-hop messages, TLS/SNI errors, and local network "
            "failures do not by themselves prove a bridge is dead."
        )
        self.chk_auto_prune_bridges.setChecked(bool(CONFIG["auto_prune_bridges"]))
        self.chk_auto_prune_bridges.setEnabled(
            bool(CONFIG["bridge"]) and str(CONFIG.get("bridge_mode", "direct")) == "custom"
        )
        self.chk_auto_prune_bridges.toggled.connect(self.auto_prune_bridges_changed)
        self.bridges_page_layout.addWidget(self.chk_auto_prune_bridges)
        self.bridge_auto_prune_description = self._description(
            "OFF by default. When enabled, TorProxy checks multiple bridges independently before connecting, and may run one fresh "
            "check if the real Tor bootstrap times out. Startup can take longer. Only explicit per-bridge dial failures are eligible "
            "for removal, and only if at least one other bridge completes Tor bootstrap. Unsupported Lyrebird/TLS options, generic "
            "SOCKS errors, DNS-leak warnings, missing relay descriptors, and inconclusive results preserve the list. If every check "
            "fails or is uncertain, nothing is deleted and the list remains intact."
        )
        self.bridges_page_layout.addWidget(self.bridge_auto_prune_description)
        cards_started = time.perf_counter()
        self._refresh_bridge_cards(
            self._saved_bridge_records,
            removable=not self._bridge_input_invalid,
        )
        cards_ms = (time.perf_counter() - cards_started) * 1000.0
        if cards_ms >= 25.0:
            logger.info(
                "Settings bridge cards: rendered %d card(s) in %.1f ms.",
                len(self._saved_bridge_records),
                cards_ms,
            )
        if initial_bridges.invalid_records:
            set_localized_text(
                self.bridge_status_label,
                "The saved bridge list contains invalid records; review the entries before connecting.",
            )
        elif initial_bridges.records:
            set_localized_text(
                self.bridge_status_label,
                f"{len(initial_bridges.records)} bridge(s) saved in TorProxy format — one complete record per line.",
            )
        else:
            set_localized_text(self.bridge_status_label, "No bridge addresses saved.")
        self._sync_bridge_mode_ui()
        self.bridges_page_layout.addStretch(1)

    def show_bridge_help_menu(self):
        """Show the official Tor Project website and Telegram bridge bot."""
        menu = QMenu(self)
        palette = desktop_palette(CONFIG.get("mode", "dark"))
        menu.setStyleSheet(f"""
            QMenu {{
                background: {palette.surface}; color: {palette.text};
                border: 1px solid {palette.border}; padding: 5px;
            }}
            QMenu::item {{ padding: 6px 20px 6px 10px; border-radius: 5px; }}
            QMenu::item:selected {{ background: {palette.selected}; color: {palette.text}; }}
            QMenu::item:disabled {{ color: {palette.disabled}; }}
        """)
        website_action = menu.addAction("Tor Project bridge website")
        telegram_action = menu.addAction("Telegram bot (@GetBridgesBot)")
        selected_action = menu.exec(
            self.btn_bridge_help.mapToGlobal(
                self.btn_bridge_help.rect().bottomLeft()
            )
        )
        if selected_action is website_action:
            url = "https://bridges.torproject.org/"
        elif selected_action is telegram_action:
            url = "https://t.me/GetBridgesBot"
        else:
            return

        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(
                self,
                "Could not open link",
                f"TorProxy could not open this address: {url}",
            )

    def _sync_bridge_mode_ui(self) -> None:
        """Show the manual editor only for Custom bridge records."""
        mode = str(CONFIG.get("bridge_mode", "direct") or "direct")
        enabled = bool(CONFIG.get("bridge", False)) and mode != "direct"
        custom = enabled and mode == "custom"
        builtin = enabled and mode == "builtin"
        preset = str(CONFIG.get("builtin_bridge", "snowflake") or "snowflake")
        selected_mode = f"builtin:{preset}" if builtin and preset in {"snowflake", "meek"} else "custom"

        blocked = self.cmb_bridge_mode.blockSignals(True)
        try:
            index = self.cmb_bridge_mode.findData(selected_mode)
            if index >= 0 and self.cmb_bridge_mode.currentIndex() != index:
                self.cmb_bridge_mode.setCurrentIndex(index)
        finally:
            self.cmb_bridge_mode.blockSignals(blocked)

        self.bridge_mode_row.setVisible(enabled)
        self.cmb_bridge_mode.setEnabled(enabled)
        self.bridge_builtin_info.setVisible(builtin)

        # The old transport dropdown is explicitly for manually supplied
        # profiles; hide every manual entry/import action in built-in mode.
        self.bridge_description.setVisible(custom)
        self.bridge_help_row.setVisible(custom)
        self.bridge_sni_row.setVisible(custom)
        self.bridge_transport_row.setVisible(custom)
        self.inp_bridges.setVisible(custom)
        self.inp_bridges.setEnabled(custom)
        self.bridge_status_label.setVisible(custom)
        self.bridge_list_title.setVisible(custom)
        self.bridge_count_label.setVisible(custom)
        self.bridge_cards_host.setVisible(custom)
        self.btn_qrcode.setVisible(custom)
        self.chk_auto_prune_bridges.setVisible(custom)
        self.chk_auto_prune_bridges.setEnabled(custom)
        self.bridge_auto_prune_description.setVisible(custom)
        self._bridge_usage_enabled = enabled
        self._update_bridge_card_statuses()

    def bridge_mode_changed(self, _index=None) -> None:
        """Persist Custom or one of the explicit built-in bridge presets."""
        selected = str(self.cmb_bridge_mode.currentData() or "custom")
        if not self.btn_bridge.isChecked():
            return

        if selected == "custom":
            bridge_mode = "custom"
            preset = str(CONFIG.get("builtin_bridge", "snowflake") or "snowflake")
        elif selected == "builtin:snowflake":
            bridge_mode = "builtin"
            preset = "snowflake"
        elif selected == "builtin:meek":
            bridge_mode = "builtin"
            preset = "meek"
        else:
            return

        previous_mode = str(CONFIG.get("bridge_mode", "custom") or "custom")
        previous_preset = str(CONFIG.get("builtin_bridge", "snowflake") or "snowflake")
        try:
            CONFIG.update_many({
                "bridge_mode": bridge_mode,
                "builtin_bridge": preset,
                "bridge": True,
            })
        except (ValueError, OSError, KeyError, TypeError) as exc:
            logger.warning("Could not save the selected bridge mode: %s", exc)
            restore = (
                f"builtin:{previous_preset}"
                if previous_mode == "builtin" else "custom"
            )
            blocked = self.cmb_bridge_mode.blockSignals(True)
            try:
                self.cmb_bridge_mode.setCurrentIndex(
                    max(0, self.cmb_bridge_mode.findData(restore))
                )
            finally:
                self.cmb_bridge_mode.blockSignals(blocked)
            set_localized_text(
                self.bridge_status_label,
                "Bridge settings could not be saved. Your previous bridge mode remains active.",
            )
            return

        self._sync_bridge_mode_ui()
        if bridge_mode == "custom":
            set_localized_text(
                self.bridge_status_label,
                "Bridge mode saved. It will be used the next time Main Tor starts.",
            )


    @staticmethod
    def _bridge_transport_for_records(records) -> str:
        """Return the common transport for normalized records, or mixed."""
        transports = set()
        for record in records:
            fields = str(record).split(maxsplit=1)
            first = fields[0].casefold() if fields else ""
            transports.add(
                first if first in SUPPORTED_BRIDGE_TRANSPORTS else "direct"
            )
        if not transports:
            return "direct"
        return next(iter(transports)) if len(transports) == 1 else "mixed"

    def bridge_transport_changed(self, _index=None):
        """Switch between separately saved custom bridge profiles."""
        if str(CONFIG.get("bridge_mode", "direct")) != "custom":
            return
        if self._bridge_transport_switching:
            return
        selected_transport = str(self.cmb_bridge_transport.currentData() or "direct")
        previous_transport = self._bridge_transport
        if selected_transport == previous_transport:
            return

        current_text = self.inp_bridges.toPlainText() if hasattr(self, "inp_bridges") else ""
        current_parsed = parse_bridge_text(current_text)
        if current_parsed.invalid_records:
            self._bridge_transport_switching = True
            try:
                self.cmb_bridge_transport.blockSignals(True)
                previous_index = self.cmb_bridge_transport.findData(previous_transport)
                self.cmb_bridge_transport.setCurrentIndex(max(0, previous_index))
                self.cmb_bridge_transport.blockSignals(False)
            finally:
                self._bridge_transport_switching = False
            set_localized_text(
                self.bridge_status_label,
                "Fix the incomplete or unsupported bridge text before switching transport. Your current editor contents were kept.",
            )
            return

        profiles = dict(CONFIG.get("bridge_profiles", self._bridge_profiles) or {})
        profiles[previous_transport] = "\n".join(current_parsed.records)
        target_text = str(profiles.get(selected_transport, "") or "")
        try:
            CONFIG.update_many({
                "bridge_transport": selected_transport,
                "bridge_profiles": profiles,
                "bridges": target_text,
            })
        except (ValueError, OSError, KeyError, TypeError) as exc:
            logger.warning("Could not switch saved bridge transport: %s", exc)
            self._bridge_transport_switching = True
            try:
                self.cmb_bridge_transport.blockSignals(True)
                previous_index = self.cmb_bridge_transport.findData(previous_transport)
                self.cmb_bridge_transport.setCurrentIndex(max(0, previous_index))
                self.cmb_bridge_transport.blockSignals(False)
            finally:
                self._bridge_transport_switching = False
            set_localized_text(
                self.bridge_status_label,
                "Bridge settings could not be saved. Your previous bridge profile remains active.",
            )
            return

        self._bridge_transport = selected_transport
        self._bridge_profiles = profiles
        target_parsed = parse_bridge_text(target_text)
        self._saved_bridge_records = target_parsed.records
        self._bridge_input_invalid = bool(target_parsed.invalid_records)
        was_blocked = self.inp_bridges.blockSignals(True)
        try:
            self.inp_bridges.setPlainText(target_text)
        finally:
            self.inp_bridges.blockSignals(was_blocked)
        self.inp_bridges.setEnabled(bool(CONFIG["bridge"]))
        self._refresh_bridge_cards(
            self._saved_bridge_records,
            removable=not self._bridge_input_invalid,
        )



        set_localized_text(
            self.bridge_status_label,
            "Loaded the selected bridge profile. It will be used the next time Tor starts.",
        )

    def _refresh_bridge_cards(self, records, *, removable=True):
        """Render the saved bridge list as independent, copyable/removable cards."""
        while self.bridge_cards_layout.count():
            item = self.bridge_cards_layout.takeAt(0)
            widget = item.widget()
            nested = item.layout()
            if widget is not None:
                widget.deleteLater()
            elif nested is not None:
                while nested.count():
                    child = nested.takeAt(0)
                    if child.widget() is not None:
                        child.widget().deleteLater()

        records = tuple(records)
        self._bridge_status_labels = {}
        set_localized_text(self.bridge_count_label, f"{len(records)} bridge{'s' if len(records) != 1 else ''}")
        if not records:
            empty = QLabel(
                "No bridge addresses saved yet. Paste one or more complete bridge records above.",
                self.bridge_cards_host,
            )
            empty.setObjectName("bridgeEmptyState")
            empty.setWordWrap(True)
            self.bridge_cards_layout.addWidget(empty)
            return

        icon_palette = desktop_palette(CONFIG.get("mode", "dark"))
        for record in records:
            fields = record.split()
            has_transport = bool(fields and fields[0].casefold() in SUPPORTED_BRIDGE_TRANSPORTS)
            transport = fields[0] if has_transport else "direct"
            address_index = 1 if has_transport else 0
            address = fields[address_index] if len(fields) > address_index else "Address unavailable"
            options = " ".join(fields[address_index + 1:]) if len(fields) > address_index + 1 else ""

            card = QFrame(self.bridge_cards_host)
            card.setObjectName("bridgeCard")
            card_layout = QHBoxLayout(card)
            card_layout.setContentsMargins(11, 9, 9, 9)
            card_layout.setSpacing(10)

            detail = QVBoxLayout()
            detail.setContentsMargins(0, 0, 0, 0)
            detail.setSpacing(4)
            transport_badge = QLabel(transport.upper(), card)
            transport_badge.setObjectName("bridgeTransportBadge")
            transport_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            transport_badge.setMaximumWidth(112)
            detail.addWidget(transport_badge, 0, Qt.AlignmentFlag.AlignLeft)

            address_label = QLabel(address, card)
            address_label.setObjectName("bridgeEndpoint")
            address_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            address_label.setWordWrap(True)
            detail.addWidget(address_label)
            if options:
                options_label = QLabel(options, card)
                options_label.setObjectName("bridgeRecordOptions")
                options_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                options_label.setWordWrap(True)
                detail.addWidget(options_label)

            usage_label = QLabel(card)
            usage_label.setObjectName("bridgeUsageStatus")
            usage_label.setWordWrap(True)
            self._bridge_status_labels[record] = usage_label
            detail.addWidget(usage_label)
            card_layout.addLayout(detail, 1)

            copy_button = QPushButton(card)
            copy_button.setObjectName("bridgeCardAction")
            copy_button.setProperty("copyFeedbackActive", False)
            copy_button.setProperty("copyFeedbackDefaultToolTip", "Copy full bridge record")
            self._refresh_bridge_copy_icon(copy_button, icon_palette)
            copy_button.setToolTip("Copy full bridge record")
            copy_button.setAccessibleName("Copy bridge record")
            copy_button.setFixedSize(34, 32)
            copy_button.clicked.connect(partial(self.copy_bridge_record, record, copy_button))
            card_layout.addWidget(copy_button, 0, Qt.AlignmentFlag.AlignVCenter)

            remove_button = QPushButton(card)
            remove_button.setObjectName("bridgeCardRemove")
            remove_button.setIcon(qta.icon("fa6s.trash-can", color=icon_palette.danger))
            remove_button.setToolTip("Remove this bridge")
            remove_button.setAccessibleName(f"Remove {transport} bridge {address}")
            remove_button.setFixedSize(34, 32)
            remove_button.setEnabled(bool(removable))
            remove_button.clicked.connect(partial(self.remove_bridge_record, record))
            card_layout.addWidget(remove_button, 0, Qt.AlignmentFlag.AlignVCenter)
            self.bridge_cards_layout.addWidget(card)

        self._update_bridge_card_statuses()

    def update_bridge_usage(self, payload):
        """Apply live, ControlPort-derived bridge usage without rebuilding cards."""
        if not isinstance(payload, dict):
            return
        self._bridge_usage_enabled = bool(payload.get("enabled", False))
        self._bridge_tor_ready = bool(payload.get("ready", False))
        fingerprints = payload.get("active_fingerprints", ()) or ()
        self._active_bridge_fingerprints = {
            str(value).upper()
            for value in fingerprints
            if isinstance(value, str)
        }
        self._update_bridge_card_statuses()

    def _update_bridge_card_statuses(self):
        labels = getattr(self, "_bridge_status_labels", None)
        if not isinstance(labels, dict) or not labels:
            return

        live_labels = {}
        for record, label in tuple(labels.items()):
            # A Settings page can fail midway through lazy initialization. Its
            # loader then schedules the partial widget tree for deletion, while
            # Tor's usage signal may still deliver another update. Shiboken's
            # validity check prevents calls into already-destroyed QObjects.
            try:
                if not _is_valid_qobject(label):
                    continue

                state = "inactive"
                if not self._bridge_usage_enabled:
                    message = "Bridge mode is off"
                elif not self._bridge_tor_ready:
                    message = "Waiting for Tor's verified connection"
                    state = "waiting"
                else:
                    try:
                        fingerprint = bridge_identity_fingerprint(record)
                    except (TypeError, ValueError):
                        fingerprint = None
                    if fingerprint and fingerprint in self._active_bridge_fingerprints:
                        message = "✓ Connected · observed as the first hop of a built circuit"
                        state = "active"
                    elif not fingerprint:
                        message = "Tor is ready · this record has no matchable relay identity"
                        state = "waiting"
                    elif self._active_bridge_fingerprints:
                        message = "Configured · not observed in a currently built circuit"
                    else:
                        message = "Tor is ready · active bridge not yet identified"
                        state = "waiting"

                set_localized_text(label, message)
                label.setProperty("usageState", state)
                style = label.style()
                if style is not None:
                    style.unpolish(label)
                    style.polish(label)
                live_labels[record] = label
            except RuntimeError:
                # Shiboken raises RuntimeError when a C++ QObject has already
                # been destroyed even though its Python wrapper still exists.
                continue

        self._bridge_status_labels = live_labels

    def _refresh_bridge_copy_icon(self, button: QPushButton, palette=None) -> None:
        """Keep a saved bridge copy action synchronized with the current theme."""
        palette = palette or desktop_palette(CONFIG.get("mode", "dark"))
        if bool(button.property("copyFeedbackActive")):
            icon_name, color = "fa6s.check", palette.success
        else:
            icon_name, color = "fa6s.copy", palette.accent
        button.setIcon(qta.icon(icon_name, color=color))

    def _restore_bridge_copy_feedback(self, button: QPushButton) -> None:
        """Restore the regular copy glyph after the timed success indication."""
        if not _is_valid_qobject(button):
            return
        button.setProperty("copyFeedbackActive", False)
        button.setToolTip(
            str(button.property("copyFeedbackDefaultToolTip") or "Copy full bridge record")
        )
        self._refresh_bridge_copy_icon(button)

    def copy_bridge_record(self, record, button: QPushButton | None = None):
        """Copy a complete bridge record and briefly show a success check on its card."""
        try:
            QApplication.clipboard().setText(str(record))
        except Exception:
            logger.exception("Could not copy a saved Tor bridge record to the clipboard.")
            return

        if button is not None:
            button.setProperty("copyFeedbackActive", True)
            button.setToolTip("Bridge record copied to clipboard.")
            timer = button.findChild(QTimer, "bridgeCopyFeedbackTimer")
            if timer is None:
                timer = QTimer(button)
                timer.setObjectName("bridgeCopyFeedbackTimer")
                timer.setSingleShot(True)
                timer.timeout.connect(
                    lambda target=button: self._restore_bridge_copy_feedback(target)
                )
            timer.start(_BRIDGE_COPY_FEEDBACK_DURATION_MS)
            self._refresh_bridge_copy_icon(button)

        if hasattr(self, "bridge_status_label"):
            set_localized_text(
                self.bridge_status_label,
                "Copied one complete bridge record to the clipboard.",
            )

    def remove_bridge_record(self, record):
        current_text = self.inp_bridges.toPlainText()
        parsed = parse_bridge_text(current_text)
        if parsed.invalid_records:
            set_localized_text(self.bridge_status_label, 
                "Fix the incomplete or unsupported text above before removing saved bridge cards. "
                "Your last valid saved list is still preserved."
            )
            return
        remaining = list(parsed.records)
        try:
            remaining.remove(record)
        except ValueError:
            return
        self.inp_bridges.setPlainText("\n".join(remaining))
        set_localized_text(self.bridge_status_label, 
            f"Removed one bridge. {len(remaining)} bridge{'s' if len(remaining) != 1 else ''} remain."
        )

    @staticmethod
    def _map_bridge_cursor_position(old_text: str, new_text: str, position: int) -> int:
        """Map a QTextCursor offset through harmless whitespace normalization."""
        from difflib import SequenceMatcher

        position = max(0, min(int(position), len(old_text)))
        if position == len(old_text):
            return len(new_text)
        matcher = SequenceMatcher(None, old_text, new_text, autojunk=False)
        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
            if old_start <= position <= old_end:
                if tag == "equal":
                    return new_start + (position - old_start)
                if tag == "insert":
                    return new_end
                if tag == "delete":
                    return new_start
                old_width = max(1, old_end - old_start)
                new_width = new_end - new_start
                relative = (position - old_start) / old_width
                return new_start + round(relative * new_width)
        return len(new_text)

    @classmethod
    def _replace_bridge_editor_text_preserving_state(
        cls, editor: QTextEdit, old_text: str, new_text: str
    ) -> None:
        """Normalize the document without jumping the caret or resetting scroll."""
        cursor = editor.textCursor()
        old_position = cursor.position()
        old_anchor = cursor.anchor()
        vertical_bar = editor.verticalScrollBar()
        horizontal_bar = editor.horizontalScrollBar()
        old_vertical = vertical_bar.value()
        old_horizontal = horizontal_bar.value()

        new_position = cls._map_bridge_cursor_position(
            old_text, new_text, old_position
        )
        new_anchor = cls._map_bridge_cursor_position(
            old_text, new_text, old_anchor
        )

        replacement = QTextCursor(editor.document())
        replacement.movePosition(QTextCursor.MoveOperation.Start)
        replacement.movePosition(
            QTextCursor.MoveOperation.End,
            QTextCursor.MoveMode.KeepAnchor,
        )
        replacement.insertText(new_text)

        document_end = max(0, editor.document().characterCount() - 1)
        restored_cursor = QTextCursor(editor.document())
        restored_cursor.setPosition(min(new_anchor, document_end))
        restored_cursor.setPosition(
            min(new_position, document_end),
            QTextCursor.MoveMode.KeepAnchor,
        )
        editor.setTextCursor(restored_cursor)
        vertical_bar.setValue(old_vertical)
        horizontal_bar.setValue(old_horizontal)

    def _canonicalize_bridge_editor(self):
        text = self.inp_bridges.toPlainText()
        parsed = parse_bridge_text(text)
        if parsed.invalid_records:
            return
        normalized = "\n".join(parsed.records)
        if normalized != text:
            self._bridge_normalizing = True
            try:
                self._replace_bridge_editor_text_preserving_state(
                    self.inp_bridges, text, normalized
                )
            finally:
                self._bridge_normalizing = False

    def initialize_second_page(self):
        """Collect system-proxy integration, local HTTP/SOCKS listeners and ports."""
        self.second_page_layout.addWidget(self._section_title("System proxy integration"))
        self.second_page_layout.addWidget(
            self._description(
                "Choose whether TorProxy should update the operating-system proxy when Tor connects, "
                "or leave system proxy configuration under manual control."
            )
        )
        system_proxy_auto_row = QFrame(self)
        system_proxy_auto_row.setObjectName("settingsRowCard")
        system_proxy_auto_layout = QHBoxLayout(system_proxy_auto_row)
        system_proxy_auto_layout.setContentsMargins(14, 10, 14, 10)
        system_proxy_auto_layout.setSpacing(12)

        system_proxy_auto_copy = QVBoxLayout()
        system_proxy_auto_copy.setSpacing(3)
        system_proxy_auto_title = QLabel("Automatic system proxy")
        system_proxy_auto_title.setObjectName("settingsFieldLabel")
        system_proxy_auto_description = self._description(
            "Set the system proxy when Tor connects and restore the previous settings when Tor disconnects. "
            "Turn this off to use the manual Set and Clear controls on Home or in the tray menu. "
            "Turning it off does not change a proxy that is already active."
        )
        system_proxy_auto_copy.addWidget(system_proxy_auto_title)
        system_proxy_auto_copy.addWidget(system_proxy_auto_description)
        system_proxy_auto_layout.addLayout(system_proxy_auto_copy, 1)

        self.chk_system_proxy_auto = ThemeAwareCheckBox("Manage automatically", self)
        self.chk_system_proxy_auto.setObjectName("systemProxyAutomaticPreference")
        self.chk_system_proxy_auto.setChecked(
            bool(CONFIG.get("system_proxy_auto", True))
        )
        self.chk_system_proxy_auto.toggled.connect(
            self._set_system_proxy_auto_preference
        )
        system_proxy_auto_layout.addWidget(
            self.chk_system_proxy_auto, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.second_page_layout.addWidget(system_proxy_auto_row)

        self.second_page_layout.addSpacing(10)
        self.second_page_layout.addWidget(self._section_title("Local HTTP proxy"))
        self.second_page_layout.addWidget(
            self._description(
                "When enabled, TorProxy starts an HTTP proxy with the primary Tor session. It is loopback-only unless LAN access is explicitly enabled below. "
                "HTTPS and raw TCP applications use HTTP CONNECT; the listener is not a direct Internet proxy."
            )
        )
        self.chk_http_proxy_enabled = ThemeAwareCheckBox("Enable local HTTP proxy", self)
        self.chk_http_proxy_enabled.setObjectName("httpProxyEnabledPreference")
        self.chk_http_proxy_enabled.setToolTip(
            "Enabled by default. The listener routes requests through Tor's verified SOCKS gateway; LAN exposure is a separate opt-in."
        )
        self.chk_http_proxy_enabled.setChecked(bool(CONFIG["http_proxy_enabled"]))
        self.chk_http_proxy_enabled.toggled.connect(self.http_proxy_enabled_changed)
        self.second_page_layout.addWidget(self.chk_http_proxy_enabled)

        self.chk_http_proxy_lan_access = ThemeAwareCheckBox(
            "Allow HTTP proxy connections from the local network (0.0.0.0)", self
        )
        self.chk_http_proxy_lan_access.setObjectName("httpProxyLanAccessPreference")
        self.chk_http_proxy_lan_access.setToolTip(
            "Exposes this unauthenticated HTTP proxy to devices that can reach this computer. "
            "Use only on a trusted network and restrict access with your firewall."
        )
        self.chk_http_proxy_lan_access.setChecked(bool(CONFIG["http_proxy_bind_all_interfaces"]))
        self.chk_http_proxy_lan_access.setEnabled(bool(CONFIG["http_proxy_enabled"]))
        self.chk_http_proxy_lan_access.toggled.connect(self.http_proxy_lan_access_changed)
        self.second_page_layout.addWidget(self.chk_http_proxy_lan_access)
        self.lbl_http_proxy_lan_warning = self._description(
            "Security: this proxy has no username/password authentication. When enabled, any reachable "
            "device may send traffic through your Tor connection. Do not expose it to the public Internet."
        )
        self.lbl_http_proxy_lan_warning.setWordWrap(True)
        self.second_page_layout.addWidget(self.lbl_http_proxy_lan_warning)

        proxy_test_row = QFrame(self)
        proxy_test_row.setObjectName("settingsRowCard")
        proxy_test_layout = QHBoxLayout(proxy_test_row)
        proxy_test_layout.setContentsMargins(14, 9, 14, 9)
        proxy_test_layout.setSpacing(12)
        self.lbl_http_proxy_status = self._description("HTTP proxy status will appear here.")
        self.lbl_http_proxy_status.setWordWrap(True)
        proxy_test_layout.addWidget(self.lbl_http_proxy_status, 1)
        self.btn_test_http_connect = QPushButton("Test HTTP CONNECT", self)
        self.btn_test_http_connect.setObjectName("settingsActionButton")
        self.btn_test_http_connect.setToolTip(
            "Checks a real HTTPS request through HTTP CONNECT and Tor; a listening TCP port alone is not considered a pass."
        )
        self.btn_test_http_connect.clicked.connect(self.test_http_connect)
        proxy_test_layout.addWidget(self.btn_test_http_connect, 0, Qt.AlignmentFlag.AlignVCenter)
        self.second_page_layout.addWidget(proxy_test_row)
        self._refresh_http_proxy_status()

        self.second_page_layout.addSpacing(12)
        self.second_page_layout.addWidget(self._section_title("Listener ports"))
        description = self._description(
            "TorProxy automatically selects and remembers distinct loopback ports. The displayed values are reused on later launches. "
            "Use Fixed only when you want to pin a listener to a manual port; a busy fixed port is reported instead of silently changed. "
            "Port changes are applied on the next connection."
        )
        self.second_page_layout.addWidget(description)
        ports = ["tor_port", "proxy_port", "dns_port", "control_port"]
        port_labels = {
            "tor_port": "Main SOCKS gateway",
            "proxy_port": "HTTP proxy",
            "dns_port": "DNS listener",
            "control_port": "Control interface",
        }
        self._listener_port_inputs = {}
        self._listener_port_status_labels = {}
        for port in ports:
            row = QFrame(self)
            row.setObjectName("settingsRowCard")
            lyt = QHBoxLayout(row)
            lyt.setContentsMargins(14, 9, 14, 9)
            lbl = QLabel(port_labels[port])
            lbl.setObjectName("settingsFieldLabel")
            lbl.setMinimumWidth(140)
            inp_port = QLineEdit()
            inp_port.setObjectName("portValueInput")
            inp_port.setPlaceholderText("Port 1–65535")
            inp_port.setMaximumWidth(220)
            inp_port.setToolTip(
                "Main SOCKS is a TorProxy failover gateway; each Tor worker has a separate randomly allocated private SOCKS port. "
                "Leave automatic mode selected to reuse the saved gateway port, or pin it manually."
            )

            # populate input with existing value if present (avoid "None" string)
            current_val = CONFIG[port]
            inp_port.setText(str(current_val) if current_val is not None else "")

            enabled_initial = bool(CONFIG[port + "_checked"]) if CONFIG[port + "_checked"] is not None else False
            # Automatic mode owns this value; only Fixed ports are manually editable.
            inp_port.setEnabled(enabled_initial)

            lbl_status = QLabel(
                CORRECT if enabled_initial and self._is_valid_port(current_val)
                else ("AUTO" if self._is_valid_port(current_val) else WRONG)
            )
            check_port = ThemeAwareCheckBox("Fixed")
            check_port.setToolTip(
                "Pin the value above as a manual port. When unchecked, TorProxy chooses and remembers an available port."
            )
            check_port.setChecked(enabled_initial)

            # connect text changed -> validator (partial binds the widgets)
            inp_port.textChanged.connect(partial(self.inp_port_changed, inp_port, lbl_status, port))

            # connect checkbox state change -> enable/disable input and update CONFIG
            # stateChanged provides an int state; partial with keywords keeps signature clean
            check_port.stateChanged.connect(partial(self.check_port_changed, inp_port=inp_port, lbl_status=lbl_status, port=port))

            lyt.addWidget(lbl)
            lyt.addWidget(inp_port)
            lyt.addWidget(lbl_status)
            lyt.addWidget(check_port)

            self._listener_port_inputs[port] = inp_port
            self._listener_port_status_labels[port] = lbl_status
            self.second_page_layout.addWidget(row)

        self.second_page_layout.addSpacing(12)
        self.second_page_layout.addWidget(self._section_title("Main Tor SOCKS Gateway"))
        self.second_page_layout.addWidget(
            self._description(
                "This stable port belongs to TorProxy's failover gateway, not to a Tor process. Each Main Tor worker has its own randomly allocated private SOCKS port. "
                "LAN mode binds the gateway to 0.0.0.0 and requires SOCKS5 username/password authentication for non-local clients."
            )
        )
        self.chk_tor_socks_lan_access = ThemeAwareCheckBox(
            "Allow Main SOCKS connections from the local network (0.0.0.0)", self
        )
        self.chk_tor_socks_lan_access.setObjectName("mainSocksLanAccessPreference")
        self.chk_tor_socks_lan_access.setToolTip(
            "Remote clients must authenticate with SOCKS5 username/password. Loopback clients retain no-auth access."
        )
        self.chk_tor_socks_lan_access.setChecked(bool(CONFIG.get("tor_socks_bind_all_interfaces", False)))
        self.chk_tor_socks_lan_access.toggled.connect(self.tor_socks_lan_access_changed)
        self.second_page_layout.addWidget(self.chk_tor_socks_lan_access)

        self.socks_credentials_row = QFrame(self)
        self.socks_credentials_row.setObjectName("settingsRowCard")
        socks_credentials_layout = QVBoxLayout(self.socks_credentials_row)
        socks_credentials_layout.setContentsMargins(14, 10, 14, 10)
        socks_credentials_layout.setSpacing(7)
        socks_username_row = QHBoxLayout()
        socks_username_label = QLabel("SOCKS username")
        socks_username_label.setObjectName("settingsFieldLabel")
        self.inp_tor_socks_username = QLineEdit(self.socks_credentials_row)
        self.inp_tor_socks_username.setObjectName("mainSocksUsername")
        self.inp_tor_socks_username.setPlaceholderText("Generated when LAN access is enabled")
        socks_username_row.addWidget(socks_username_label)
        socks_username_row.addWidget(self.inp_tor_socks_username, 1)
        socks_credentials_layout.addLayout(socks_username_row)

        socks_password_row = QHBoxLayout()
        socks_password_label = QLabel("SOCKS password")
        socks_password_label.setObjectName("settingsFieldLabel")
        self.inp_tor_socks_password = QLineEdit(self.socks_credentials_row)
        self.inp_tor_socks_password.setObjectName("mainSocksPassword")
        self.inp_tor_socks_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_tor_socks_password.setPlaceholderText("Stored outside config.json")
        self.chk_show_tor_socks_password = ThemeAwareCheckBox("Show")
        self.chk_show_tor_socks_password.toggled.connect(
            lambda visible: self.inp_tor_socks_password.setEchoMode(
                QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password
            )
        )
        socks_password_row.addWidget(socks_password_label)
        socks_password_row.addWidget(self.inp_tor_socks_password, 1)
        socks_password_row.addWidget(self.chk_show_tor_socks_password)
        socks_credentials_layout.addLayout(socks_password_row)

        socks_actions_row = QHBoxLayout()
        self.btn_generate_tor_socks_credentials = QPushButton("Generate new credentials")
        self.btn_generate_tor_socks_credentials.setObjectName("settingsActionButton")
        self.btn_generate_tor_socks_credentials.clicked.connect(self.generate_tor_socks_credentials)
        self.btn_save_tor_socks_credentials = QPushButton("Save credentials")
        self.btn_save_tor_socks_credentials.setObjectName("settingsActionButton")
        self.btn_save_tor_socks_credentials.clicked.connect(self.save_tor_socks_credentials)
        socks_actions_row.addStretch(1)
        socks_actions_row.addWidget(self.btn_generate_tor_socks_credentials)
        socks_actions_row.addWidget(self.btn_save_tor_socks_credentials)
        socks_credentials_layout.addLayout(socks_actions_row)
        self.second_page_layout.addWidget(self.socks_credentials_row)

        self.lbl_tor_socks_status = self._description("Main SOCKS gateway is restricted to this device by default.")
        self.lbl_tor_socks_status.setWordWrap(True)
        self.second_page_layout.addWidget(self.lbl_tor_socks_status)
        self.lbl_tor_socks_security = self._description(
            "Security: SOCKS5 username/password authentication is not encrypted. Use only on a trusted private network, "
            "restrict source devices with the operating-system firewall, and never forward this port from your router to the public Internet."
        )
        self.lbl_tor_socks_security.setWordWrap(True)
        self.second_page_layout.addWidget(self.lbl_tor_socks_security)
        self._load_tor_socks_credentials()
        self._refresh_tor_socks_status()
        self.second_page_layout.addStretch(1)

    def sync_listener_ports(self, ports: dict[str, int]) -> None:
        """Refresh automatically reassigned port values without changing pin preferences."""
        for port, value in ports.items():
            if port not in self._listener_port_inputs or CONFIG[port + "_checked"]:
                continue
            editor = self._listener_port_inputs[port]
            previous = editor.blockSignals(True)
            try:
                editor.setText(str(int(value)))
            finally:
                editor.blockSignals(previous)
            status = self._listener_port_status_labels.get(port)
            if status is not None:
                set_localized_text(status, "AUTO")

    def _load_tor_socks_credentials(self) -> None:
        self._socks_credentials_load_error = ""
        try:
            credentials = read_socks_gateway_credentials()
        except SocksGatewayCredentialError as exc:
            credentials = {"username": "", "password": ""}
            self._socks_credentials_load_error = str(exc)
        self.inp_tor_socks_username.setText(credentials["username"])
        self.inp_tor_socks_password.setText(credentials["password"])

    def _refresh_tor_socks_status(self, detail: str | None = None) -> None:
        if not hasattr(self, "lbl_tor_socks_status"):
            return
        enabled = bool(CONFIG.get("tor_socks_bind_all_interfaces", False))
        host = "0.0.0.0" if enabled else "127.0.0.1"
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        tor_runner = getattr(proxy_widget, "tor", None)
        gateway = getattr(tor_runner, "_gateway", None)
        port = int(getattr(tor_runner, "socks_port", CONFIG.get("tor_port") or 0) or 0)
        if gateway is not None and bool(getattr(gateway, "running", False)):
            status = f"Ready · {host}:{port}"
        elif bool(getattr(proxy_widget, "running", False)):
            status = f"Configured · {host}:{port} · the listener will apply this on the next Main Tor start."
        else:
            status = f"Not connected · next Main Tor start will bind {host}:{port}."
        if enabled:
            status += " · remote clients require SOCKS5 username/password."
        if self._socks_credentials_load_error:
            status = "Saved credentials could not be loaded; remote access is blocked. " + self._socks_credentials_load_error
        if detail:
            status = str(detail)
        set_localized_text(self.lbl_tor_socks_status, status)
        self.socks_credentials_row.setVisible(enabled)
        self.lbl_tor_socks_security.setVisible(enabled)

    def _apply_tor_socks_access_setting(self) -> str:
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        tor_runner = getattr(proxy_widget, "tor", None)
        apply = getattr(tor_runner, "reconfigure_socks_gateway", None)
        if callable(apply):
            return str(apply())
        return "Saved. The new Main SOCKS access policy will apply on the next connection."

    def tor_socks_lan_access_changed(self, checked: bool) -> None:
        enabled = bool(checked)
        previous = bool(CONFIG.get("tor_socks_bind_all_interfaces", False))
        if enabled == previous:
            self._refresh_tor_socks_status()
            return

        try:
            if enabled:
                username = self.inp_tor_socks_username.text().strip()
                password = self.inp_tor_socks_password.text()
                if not username or not password:
                    generated = generate_socks_gateway_credentials()
                    username, password = generated["username"], generated["password"]
                    self.inp_tor_socks_username.setText(username)
                    self.inp_tor_socks_password.setText(password)
                write_socks_gateway_credentials(username, password)
            CONFIG["tor_socks_bind_all_interfaces"] = enabled
            result = self._apply_tor_socks_access_setting()
        except Exception as exc:
            try:
                CONFIG["tor_socks_bind_all_interfaces"] = previous
            except Exception:
                logger.exception("Could not restore the Main SOCKS LAN access preference.")
            self.chk_tor_socks_lan_access.blockSignals(True)
            self.chk_tor_socks_lan_access.setChecked(previous)
            self.chk_tor_socks_lan_access.blockSignals(False)
            QMessageBox.warning(self, "Main SOCKS gateway", str(exc))
            self._refresh_tor_socks_status()
            return
        self._refresh_tor_socks_status(result)
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        refresh = getattr(proxy_widget, "refresh_home_endpoint_display", None)
        if callable(refresh):
            refresh()

    def save_tor_socks_credentials(self) -> None:
        username = self.inp_tor_socks_username.text().strip()
        password = self.inp_tor_socks_password.text()
        try:
            write_socks_gateway_credentials(username, password)
            if bool(CONFIG.get("tor_socks_bind_all_interfaces", False)):
                result = self._apply_tor_socks_access_setting()
            else:
                result = "SOCKS credentials saved securely. Enable LAN access to apply them."
        except Exception as exc:
            QMessageBox.warning(self, "Main SOCKS credentials", str(exc))
            return
        self._refresh_tor_socks_status(result)

    def generate_tor_socks_credentials(self) -> None:
        generated = generate_socks_gateway_credentials()
        self.inp_tor_socks_username.setText(generated["username"])
        self.inp_tor_socks_password.setText(generated["password"])
        self.save_tor_socks_credentials()

    def _refresh_http_proxy_status(self) -> None:
        """Keep Settings truthful about listener availability and Tor readiness."""
        if not hasattr(self, "lbl_http_proxy_status"):
            return
        enabled = bool(CONFIG["http_proxy_enabled"])
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        runner = getattr(proxy_widget, "proxy", None)
        listener_ready = bool(getattr(runner, "is_running", False))
        tor_ready = bool(
            getattr(proxy_widget, "running", False)
            and getattr(proxy_widget, "connected", False)
            and not getattr(proxy_widget, "_stopping", False)
        )
        bind_host = "0.0.0.0" if bool(CONFIG["http_proxy_bind_all_interfaces"]) else "127.0.0.1"
        if hasattr(self, "chk_http_proxy_lan_access"):
            self.chk_http_proxy_lan_access.setEnabled(enabled and not self._http_proxy_toggle_pending)
        if not enabled:
            status = "Disabled · Tor SOCKS and System Tunnel are unaffected."
        elif listener_ready and tor_ready:
            status = f"Ready · {bind_host}:{getattr(runner, 'port', CONFIG['proxy_port'])} · HTTPS uses CONNECT."
        elif listener_ready:
            status = f"Listening · {bind_host}:{getattr(runner, 'port', CONFIG['proxy_port'])} · waiting for a verified Tor network connection."
        elif getattr(proxy_widget, "running", False):
            status = "Enabled · HTTP listener is not running; check the Event Log."
        else:
            status = "Enabled · the listener starts automatically when you connect to Tor."
        set_localized_text(self.lbl_http_proxy_status, status)
        busy = self._http_proxy_toggle_pending or self._http_proxy_test_busy
        self.btn_test_http_connect.setEnabled(bool(enabled and listener_ready and tor_ready and not busy))

    def http_proxy_enabled_changed(self, checked: bool) -> None:
        """Persist and apply the HTTP listener preference without changing Tor."""
        enabled = bool(checked)
        previous = bool(CONFIG["http_proxy_enabled"])
        if self._http_proxy_toggle_pending:
            self.chk_http_proxy_enabled.blockSignals(True)
            self.chk_http_proxy_enabled.setChecked(previous)
            self.chk_http_proxy_enabled.blockSignals(False)
            return
        if enabled == previous:
            self._refresh_http_proxy_status()
            return

        proxy_widget = getattr(self._parent, "proxyWidget", None)
        if not enabled and (
            CONFIG["system_proxy_mode"] == "set"
            or bool(getattr(proxy_widget, "proxy_set", False))
        ):
            self.chk_http_proxy_enabled.blockSignals(True)
            self.chk_http_proxy_enabled.setChecked(True)
            self.chk_http_proxy_enabled.blockSignals(False)
            QMessageBox.warning(
                self,
                "HTTP proxy is required",
                "The operating-system proxy is configured to use this listener. Change System Proxy to Unchanged or Clear before disabling the HTTP proxy.",
            )
            self._refresh_http_proxy_status()
            return
        if bool(getattr(proxy_widget, "_stopping", False)):
            self.chk_http_proxy_enabled.blockSignals(True)
            self.chk_http_proxy_enabled.setChecked(previous)
            self.chk_http_proxy_enabled.blockSignals(False)
            self._refresh_http_proxy_status()
            return

        try:
            CONFIG["http_proxy_enabled"] = enabled
        except (ValueError, OSError, KeyError) as exc:
            self.chk_http_proxy_enabled.blockSignals(True)
            self.chk_http_proxy_enabled.setChecked(previous)
            self.chk_http_proxy_enabled.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))
            self._refresh_http_proxy_status()
            return

        self._http_proxy_toggle_previous = previous
        runner = getattr(proxy_widget, "proxy", None)
        if runner is None:
            self._refresh_http_proxy_status()
            refresh = getattr(proxy_widget, "refresh_home_endpoint_display", None)
            if callable(refresh):
                refresh()
            return

        self._http_proxy_toggle_pending = True
        self.chk_http_proxy_enabled.setEnabled(False)
        self.btn_test_http_connect.setEnabled(False)
        set_localized_text(self.lbl_http_proxy_status, 
            "Starting the local HTTP listener…" if enabled else "Stopping the local HTTP listener…"
        )
        worker = Worker(runner.set_http_enabled, enabled)
        worker.signals.finished.connect(self._on_http_proxy_toggle_finished)
        worker.signals.error.connect(self._on_http_proxy_toggle_failed)
        self._http_proxy_toggle_worker = worker
        self._http_proxy_test_pool.start(worker)

    def _on_http_proxy_toggle_finished(self, result: str) -> None:
        self._http_proxy_toggle_pending = False
        self._http_proxy_toggle_worker = None
        self.chk_http_proxy_enabled.setEnabled(True)
        self._refresh_http_proxy_status()
        if result:
            set_localized_text(self.lbl_http_proxy_status, str(result))
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        refresh = getattr(proxy_widget, "refresh_home_endpoint_display", None)
        if callable(refresh):
            refresh()

    def _on_http_proxy_toggle_failed(self, error: str) -> None:
        self._http_proxy_toggle_pending = False
        self._http_proxy_toggle_worker = None
        previous = self._http_proxy_toggle_previous
        try:
            CONFIG["http_proxy_enabled"] = previous
        except (ValueError, OSError, KeyError):
            logger.exception("Could not restore HTTP proxy preference after listener failure.")
        self.chk_http_proxy_enabled.blockSignals(True)
        self.chk_http_proxy_enabled.setChecked(previous)
        self.chk_http_proxy_enabled.blockSignals(False)
        self.chk_http_proxy_enabled.setEnabled(True)
        detail = str(error or "Unknown HTTP proxy listener error.")
        set_localized_text(self.lbl_http_proxy_status, "HTTP listener change failed · " + detail)
        logger.warning("Could not apply HTTP proxy preference: %s", detail)
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        logs_widget = getattr(proxy_widget, "logs_widget", None)
        if logs_widget is not None:
            logs_widget.update_log(
                "HTTP proxy listener change failed: " + detail,
                level="error",
            )
        from ui_.window.feedback import notify_if_page_inactive

        notify_if_page_inactive(
            self,
            self._parent,
            "HTTP proxy listener change failed",
            "The HTTP proxy listener could not be changed. Reopen Settings and inspect the status or Event Log for details.",
            "warning",
        )
        self._refresh_http_proxy_status()
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        refresh = getattr(proxy_widget, "refresh_home_endpoint_display", None)
        if callable(refresh):
            refresh()

    def http_proxy_lan_access_changed(self, checked: bool) -> None:
        """Persist and immediately apply the explicit LAN exposure preference."""
        enabled = bool(checked)
        previous = bool(CONFIG["http_proxy_bind_all_interfaces"])
        if enabled == previous:
            self._refresh_http_proxy_status()
            return
        try:
            CONFIG["http_proxy_bind_all_interfaces"] = enabled
        except (ValueError, OSError, KeyError) as exc:
            self.chk_http_proxy_lan_access.blockSignals(True)
            self.chk_http_proxy_lan_access.setChecked(previous)
            self.chk_http_proxy_lan_access.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))
            return

        proxy_widget = getattr(self._parent, "proxyWidget", None)
        runner = getattr(proxy_widget, "proxy", None)
        if runner is None:
            self._refresh_http_proxy_status()
            refresh = getattr(proxy_widget, "refresh_home_endpoint_display", None)
            if callable(refresh):
                refresh()
            return
        try:
            result = runner.set_http_bind_all_interfaces(enabled)
        except Exception as exc:
            try:
                CONFIG["http_proxy_bind_all_interfaces"] = previous
            except (ValueError, OSError, KeyError):
                logger.exception("Could not restore HTTP proxy LAN access preference.")
            self.chk_http_proxy_lan_access.blockSignals(True)
            self.chk_http_proxy_lan_access.setChecked(previous)
            self.chk_http_proxy_lan_access.blockSignals(False)
            QMessageBox.warning(self, "HTTP proxy LAN access", str(exc))
            self._refresh_http_proxy_status()
            return
        if result:
            set_localized_text(self.lbl_http_proxy_status, str(result))
        self._refresh_http_proxy_status()
        refresh = getattr(proxy_widget, "refresh_home_endpoint_display", None)
        if callable(refresh):
            refresh()

    def test_http_connect(self) -> None:
        """Verify an actual HTTPS request through this HTTP proxy and Tor."""
        if self._http_proxy_test_busy or self._http_proxy_toggle_pending:
            return
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        runner = getattr(proxy_widget, "proxy", None)
        if (
            not bool(CONFIG["http_proxy_enabled"])
            or not bool(getattr(runner, "is_running", False))
            or not bool(getattr(proxy_widget, "connected", False))
        ):
            set_localized_text(self.lbl_http_proxy_status, "Connect to Tor and start the HTTP proxy before running this test.")
            self._refresh_http_proxy_status()
            return

        self._http_proxy_test_busy = True
        set_localized_text(self.btn_test_http_connect, "Testing…")
        self._refresh_http_proxy_status()
        self.btn_test_http_connect.setEnabled(False)
        proxy_url = f"http://127.0.0.1:{int(runner.port)}"
        worker = Worker(proxy_widget._perform_exit_ip_check, proxy_url)
        worker.signals.finished.connect(self._on_http_connect_test_finished)
        worker.signals.error.connect(self._on_http_connect_test_failed)
        self._http_proxy_test_worker = worker
        self._http_proxy_test_pool.start(worker)

    def _finish_http_connect_test(self) -> None:
        self._http_proxy_test_busy = False
        self._http_proxy_test_worker = None
        set_localized_text(self.btn_test_http_connect, "Test HTTP CONNECT")
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        runner = getattr(proxy_widget, "proxy", None)
        ready = bool(
            CONFIG["http_proxy_enabled"]
            and getattr(runner, "is_running", False)
            and getattr(proxy_widget, "connected", False)
            and not getattr(proxy_widget, "_stopping", False)
        )
        self.btn_test_http_connect.setEnabled(ready and not self._http_proxy_toggle_pending)

    def _on_http_connect_test_finished(self, result: str) -> None:
        value = str(result or "").strip()
        if value and value.casefold() != "none":
            set_localized_text(self.lbl_http_proxy_status, "Verified · HTTP CONNECT reached an external HTTPS endpoint through Tor.")
        else:
            set_localized_text(self.lbl_http_proxy_status, "Test incomplete · no Tor exit response was verified.")
        self._finish_http_connect_test()

    def _on_http_connect_test_failed(self, error: str) -> None:
        detail = str(error or "Unknown CONNECT test failure.")
        set_localized_text(self.lbl_http_proxy_status, "HTTP CONNECT test failed · " + detail)
        logger.warning("HTTP CONNECT diagnostic failed: %s", detail)
        self._finish_http_connect_test()

    def initialize_tor_services_page(self):
        """Expose only the persistent resource/concurrency preferences in Settings."""
        from ui_.window.tor_services_page import TorServicesSettingsPage
        self.tor_services_panel = TorServicesSettingsPage(self, app_window=self._parent)
        self.services_page_layout.addWidget(self.tor_services_panel)

    def initialize_tor_bundle_trust_settings(self):
        """Keep Tor Expert Bundle signature policy beside the other Tor settings."""
        self.tor_page_layout.addWidget(self._section_title("Optional publisher signature verification"))
        self.tor_page_layout.addWidget(
            self._description("OpenPGP verification is OFF by default. Enable it only when you explicitly want the additional publisher-signature check.")
        )
        self.chk_verify_tor_signatures = ThemeAwareCheckBox(
            "Verify Tor bundle signatures with OpenPGP (GnuPG)", self
        )
        self.chk_verify_tor_signatures.setChecked(bool(CONFIG["verify_tor_signatures"]))
        self.chk_verify_tor_signatures.stateChanged.connect(self.signature_verification_changed)
        self.tor_page_layout.addWidget(self.chk_verify_tor_signatures)

        details = QLabel(
            "OFF (default): TorProxy downloads from the official HTTPS host and safely extracts the archive, "
            "but does not authenticate the publisher's cryptographic signature.\n\n"
            "ON: TorProxy requires the matching detached .asc signature and checks it against Tor's pinned signing key. "
            "A working GnuPG installation is required; missing or invalid signatures stop installation.\n\n"
            "The same preference applies to manually imported bundles when a matching .asc file is available."
        )
        details.setWordWrap(True)
        details.setObjectName("signatureVerificationDetails")
        self.tor_page_layout.addWidget(details)

    def initialize_advanced_page(self):
        self.advanced_page_layout.addWidget(self._section_title("System tunnel recovery"))
        self.advanced_page_layout.addWidget(
            self._description(
                "Check for a sing-box process or TUN session left behind by an interrupted TorProxy run. "
                "Cleanup is limited to a process whose saved PID, executable, start time and config identity match. "
                "An untracked adapter or unknown process is never terminated or removed automatically."
            )
        )
        recovery_row = QFrame(self)
        recovery_row.setObjectName("settingsRowCard")
        recovery_layout = QHBoxLayout(recovery_row)
        recovery_layout.setContentsMargins(14, 10, 14, 10)
        recovery_layout.setSpacing(12)
        recovery_copy = QVBoxLayout()
        recovery_copy.setSpacing(3)
        recovery_title = QLabel("Emergency sing-box cleanup")
        recovery_title.setObjectName("settingsFieldLabel")
        self.lbl_tunnel_recovery_status = self._description(
            "No cleanup has been requested."
        )
        recovery_copy.addWidget(recovery_title)
        recovery_copy.addWidget(self.lbl_tunnel_recovery_status)
        recovery_layout.addLayout(recovery_copy, 1)
        self.btn_tunnel_recovery = QPushButton("Check / clean up", self)
        self.btn_tunnel_recovery.setObjectName("settingsActionButton")
        self.btn_tunnel_recovery.setIcon(
            qta.icon("fa6s.broom", color=desktop_palette(CONFIG["mode"]).text)
        )
        self.btn_tunnel_recovery.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_tunnel_recovery.clicked.connect(self.cleanup_system_tunnel)
        recovery_layout.addWidget(self.btn_tunnel_recovery, 0, Qt.AlignmentFlag.AlignVCenter)
        self.advanced_page_layout.addWidget(recovery_row)
        self.advanced_page_layout.addStretch(1)


    def _collect_tor_log_managers(self) -> list:
        """Snapshot every TorManager owned by Main, Custom, and Developer Tor."""
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        if proxy_widget is None:
            return []
        managers = []
        seen: set[int] = set()

        def add(manager) -> None:
            if manager is None or id(manager) in seen:
                return
            if callable(getattr(manager, "set_log_max_bytes", None)):
                seen.add(id(manager))
                managers.append(manager)

        runner = getattr(proxy_widget, "tor", None)
        add(getattr(runner, "manager", None))
        for manager in tuple(getattr(runner, "_backend_managers", ()) or ()):
            add(manager)

        pool = getattr(proxy_widget, "tor_service_pool", None)
        if pool is not None:
            try:
                service_ids = tuple(pool.service_ids)
            except Exception:
                service_ids = ()
                logger.debug("Could not list Custom Tor log managers.", exc_info=True)
            for service_id in service_ids:
                try:
                    add(pool.get(service_id))
                except Exception:
                    # A profile may be removed while the background settings
                    # worker snapshots managers; do not skip the remaining logs.
                    logger.debug(
                        "Could not snapshot Custom Tor log manager '%s'.",
                        service_id,
                        exc_info=True,
                    )

        developer = getattr(proxy_widget, "onion_hosting_manager", None)
        add(getattr(developer, "manager", None))
        return managers

    @staticmethod
    def _apply_tor_log_limit_worker(max_mb: int, managers: list) -> str:
        from torproxy.log_limits import apply_tor_log_limit

        inspected, trimmed = apply_tor_log_limit(max_mb, managers)
        return f"{int(max_mb)}|{inspected}|{trimmed}"

    def _tor_log_limit_changed(self, value: int) -> None:
        """Persist the global preference and debounce disk trimming off the GUI thread."""
        try:
            CONFIG["tor_log_max_mb"] = int(value)
        except (ValueError, OSError, KeyError) as exc:
            previous = int(CONFIG.get("tor_log_max_mb", 50))
            self.spin_tor_log_max_mb.blockSignals(True)
            self.spin_tor_log_max_mb.setValue(previous)
            self.spin_tor_log_max_mb.blockSignals(False)
            QMessageBox.warning(self, "Tor log settings", str(exc))
            return
        set_localized_text(
            self.lbl_tor_log_limit_status, "Applying the Tor log size limit…"
        )
        self._tor_log_limit_timer.start()

    def _apply_tor_log_limit_async(self) -> None:
        if self._tor_log_limit_worker is not None:
            self._tor_log_limit_timer.start()
            return
        value = int(CONFIG.get("tor_log_max_mb", 50))
        managers = self._collect_tor_log_managers()
        worker = Worker(self._apply_tor_log_limit_worker, value, managers)
        worker.signals.finished.connect(self._on_tor_log_limit_applied)
        worker.signals.error.connect(self._on_tor_log_limit_failed)
        self._tor_log_limit_worker = worker
        self._tor_log_limit_inflight_mb = value
        self._tor_log_limit_pool.start(worker)

    def _on_tor_log_limit_applied(self, result: str) -> None:
        self._tor_log_limit_worker = None
        applied_mb = None
        try:
            parts = str(result).split("|")
            applied_mb, inspected, trimmed = map(int, parts[:3])
        except (TypeError, ValueError):
            inspected = trimmed = 0
        current_mb = int(CONFIG.get("tor_log_max_mb", 50))
        if current_mb != self._tor_log_limit_inflight_mb:
            self._tor_log_limit_timer.start(0)
            return
        set_localized_text(self.lbl_tor_log_limit_status, "Tor log size limit applied.")
        logger.info(
            "Applied the %s MiB Tor log cap to %s log file(s); trimmed %s file(s).",
            applied_mb if applied_mb is not None else current_mb,
            inspected,
            trimmed,
        )

    def _on_tor_log_limit_failed(self, error: str) -> None:
        self._tor_log_limit_worker = None
        current_mb = int(CONFIG.get("tor_log_max_mb", 50))
        if current_mb != self._tor_log_limit_inflight_mb:
            self._tor_log_limit_timer.start(0)
            return
        set_localized_text(
            self.lbl_tor_log_limit_status,
            "Could not apply the Tor log size limit. See the application log.",
        )
        logger.warning("Could not apply the global Tor log size limit: %s", error)

    def cleanup_system_tunnel(self):
        """Offer conservative cleanup of a recorded, app-managed sing-box session."""
        if self._tunnel_recovery_busy:
            return
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        manager = getattr(proxy_widget, "system_tunnel_manager", None)
        if manager is None:
            QMessageBox.warning(self, "System tunnel recovery", "The system tunnel manager is unavailable.")
            return
        tunnel_page = getattr(self._parent, "tunnel_window", None)
        if (
            getattr(proxy_widget, "_system_tunnel_busy", False)
            or getattr(proxy_widget, "_stopping", False)
            or getattr(proxy_widget, "_connect_operation_busy", False)
            or getattr(tunnel_page, "_busy", False)
        ):
            QMessageBox.information(
                self,
                "System tunnel recovery",
                "Wait for the current Tor or system tunnel operation to finish before starting emergency cleanup.",
            )
            return
        reply = QMessageBox.question(
            self,
            "Check / clean up sing-box",
            (
                "TorProxy will inspect the saved sing-box process record. If it can verify that the "
                "process belongs to this installation, it will request the required permission and stop "
                "it gracefully so its TUN routes can be released. An unknown process or untracked TUN "
                "adapter will not be terminated or removed.\n\n"
                "Continue?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._tunnel_recovery_busy = True
        if proxy_widget is not None:
            proxy_widget._system_tunnel_busy = True
            refresh_home = getattr(proxy_widget, "_update_tunnel_hint", None)
            if callable(refresh_home):
                refresh_home()
        self.btn_tunnel_recovery.setEnabled(False)
        set_localized_text(self.lbl_tunnel_recovery_status, "Inspecting saved process identity and TUN state…")
        worker = Worker(manager.cleanup_previous_session)
        worker.signals.finished.connect(self._on_tunnel_recovery_finished)
        worker.signals.cancelled.connect(self._on_tunnel_recovery_cancelled)
        worker.signals.error.connect(self._on_tunnel_recovery_failed)
        self._tunnel_recovery_worker = worker
        self._tunnel_recovery_pool.start(worker)

    def _finish_tunnel_recovery(self):
        self._tunnel_recovery_busy = False
        self._tunnel_recovery_worker = None
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        if proxy_widget is not None:
            proxy_widget._system_tunnel_busy = False
        self.btn_tunnel_recovery.setEnabled(True)

    def _refresh_tunnel_views_after_recovery(self):
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        if proxy_widget is not None:
            refresh_home = getattr(proxy_widget, "_update_tunnel_hint", None)
            if callable(refresh_home):
                refresh_home()
        tunnel_page = getattr(self._parent, "tunnel_window", None)
        refresh_page = getattr(tunnel_page, "_refresh_state", None)
        if callable(refresh_page):
            refresh_page()

    def _on_tunnel_recovery_finished(self, result):
        self._finish_tunnel_recovery()
        message = str(result or "No previous TorProxy tunnel state needed cleanup.")
        set_localized_text(self.lbl_tunnel_recovery_status, message)
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        logs_widget = getattr(proxy_widget, "logs_widget", None)
        if logs_widget is not None:
            logs_widget.update_log("Emergency sing-box recovery: " + message)
        self._refresh_tunnel_views_after_recovery()

    def _on_tunnel_recovery_cancelled(self, reason: str):
        """Restore Settings after the administrator prompt is declined."""
        self._finish_tunnel_recovery()
        message = "Recovery cancelled; no system-tunnel changes were made."
        set_localized_text(self.lbl_tunnel_recovery_status, message)
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        logs_widget = getattr(proxy_widget, "logs_widget", None)
        if logs_widget is not None:
            logs_widget.update_log(
                message + " " + str(reason or ""),
                level="info",
            )
        self._refresh_tunnel_views_after_recovery()

    def _on_tunnel_recovery_failed(self, error):
        self._finish_tunnel_recovery()
        detail = str(error or "Unknown sing-box recovery error.")
        set_localized_text(self.lbl_tunnel_recovery_status, "Cleanup could not be verified. See Event Log.")
        proxy_widget = getattr(self._parent, "proxyWidget", None)
        logs_widget = getattr(proxy_widget, "logs_widget", None)
        if logs_widget is not None:
            logs_widget.update_log("Emergency sing-box cleanup failed: " + detail, level="error")
        from ui_.window.feedback import notify_if_page_inactive

        notify_if_page_inactive(
            self,
            self._parent,
            "System tunnel recovery failed",
            "Emergency cleanup could not be verified. Reopen Settings or the Event Log to review the details.",
            "warning",
        )
        self._refresh_tunnel_views_after_recovery()

    def signature_verification_changed(self, state):
        enabled = bool(state)
        try:
            CONFIG["verify_tor_signatures"] = enabled
        except (ValueError, OSError, KeyError) as exc:
            logger.error("Could not save OpenPGP signature-verification preference: %s", exc)
            self.chk_verify_tor_signatures.blockSignals(True)
            self.chk_verify_tor_signatures.setChecked(not enabled)
            self.chk_verify_tor_signatures.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))

    def _enabled_port_conflict(self, port: str, value: int) -> str | None:
        for other in ("tor_port", "proxy_port", "dns_port", "control_port"):
            if other == port or not CONFIG[other + "_checked"]:
                continue
            current = CONFIG[other]
            try:
                if current is not None and int(current) == value:
                    return other
            except (TypeError, ValueError):
                continue
        return None

    def inp_port_changed(self, inp_port, lbl_status, port, text=None):
        value = inp_port.text().strip() if text is None else str(text).strip()
        if not value or not self._is_valid_port(value):
            lbl_status.setText(WRONG)
            try:
                CONFIG[port] = None
            except (ValueError, OSError) as exc:
                logger.warning("Could not clear invalid %s setting: %s", port, exc)
            return

        port_value = int(value)
        conflict = self._enabled_port_conflict(port, port_value) if CONFIG[port + "_checked"] else None
        if conflict:
            lbl_status.setText(WRONG)
            try:
                CONFIG[port] = None
            except (ValueError, OSError) as exc:
                logger.warning("Could not clear conflicting %s setting: %s", port, exc)
            logger.warning("Port %s conflicts with enabled %s.", port_value, conflict)
            return

        try:
            CONFIG[port] = port_value
        except (ValueError, OSError) as exc:
            lbl_status.setText(WRONG)
            logger.warning("Could not save %s: %s", port, exc)
            return

        try:
            proxy = getattr(self._parent, "proxyWidget", None)
            if proxy is not None:
                update_port = getattr(proxy, "set_port", None)
                if not callable(update_port):
                    raise RuntimeError("The Home controller cannot synchronize listener ports.")
                update_port(port, port_value)
            lbl_status.setText(CORRECT)
        except Exception:
            lbl_status.setText(WRONG)
            logger.exception("Could not synchronize the saved %s listener port.", port)

    def check_port_changed(self, state: int, inp_port: QLineEdit = None, lbl_status: QLabel = None, port: str = ""):
        enabled = bool(state)
        val_text = inp_port.text().strip() if inp_port is not None else ""
        if enabled and not self._is_valid_port(val_text):
            if lbl_status is not None:
                lbl_status.setText(WRONG)
            QMessageBox.warning(
                self,
                "Invalid listener port",
                "Enter a port between 1 and 65535 before marking this listener as Fixed.",
            )
            checkbox = self.sender()
            if checkbox is not None and hasattr(checkbox, "setChecked"):
                checkbox.setChecked(False)
            return

        if enabled:
            conflict = self._enabled_port_conflict(port, int(val_text))
            if conflict:
                if lbl_status is not None:
                    lbl_status.setText(WRONG)
                QMessageBox.warning(
                    self, "Port conflict",
                    f"Port {val_text} is already assigned to enabled setting '{conflict}'."
                )
                checkbox = self.sender()
                if checkbox is not None and hasattr(checkbox, "setChecked"):
                    checkbox.setChecked(False)
                return

        previous_fixed = bool(CONFIG[port + "_checked"])
        try:
            CONFIG[port + "_checked"] = enabled
        except (ValueError, OSError) as exc:
            logger.warning("Could not update %s enabled flag: %s", port, exc)
            if lbl_status is not None:
                lbl_status.setText(WRONG)
            checkbox = self.sender()
            if checkbox is not None and hasattr(checkbox, "setChecked"):
                checkbox.blockSignals(True)
                checkbox.setChecked(previous_fixed)
                checkbox.blockSignals(False)
            return

        if inp_port is not None:
            inp_port.setEnabled(enabled)

        if lbl_status is not None:
            lbl_status.setText(
                CORRECT if enabled and self._is_valid_port(val_text)
                else ("AUTO" if self._is_valid_port(val_text) else WRONG)
            )

    # ---------- other helpers ----------
    def go_to_before_page(self):
        self._set_settings_page(max(0, self.page_setting.currentIndex() - 1))

    def go_to_next_page(self):
        self._set_settings_page(min(self.page_setting.count() - 1, self.page_setting.currentIndex() + 1))
    def show_qrcode(self):
        """Open the live QR scanner modally; construct it only on first use."""
        self.btn_qrcode.setDisabled(True)
        try:
            widget = getattr(self, "qrcode_widget", None)
            if widget is None:
                from ui_.window.qrcode_widget import QrCodeFloatingWindow

                widget = QrCodeFloatingWindow(self)
                self.qrcode_widget = widget
            widget.exec()
        finally:
            self.btn_qrcode.setEnabled(True)
        
    def MaxCircuitDirtiness_changed(self):
        text = self.inp_MaxCircuitDirtiness.text().strip()
        if not (text.isdigit() and 10 <= int(text) <= 86400):
            self.lbl_MaxCircuitDirtiness.setText(WRONG)
            return
        value = int(text)
        try:
            CONFIG["MaxCircuitDirtiness"] = value
        except (ValueError, OSError) as exc:
            logger.warning("Could not save MaxCircuitDirtiness: %s", exc)
            self.lbl_MaxCircuitDirtiness.setText(WRONG)
            return
        proxy = getattr(self._parent, "proxyWidget", None)
        if proxy is not None and hasattr(proxy, "tor"):
            proxy.tor.MaxCircuitDirtiness = value
        self.lbl_MaxCircuitDirtiness.setText(CORRECT)

    def NewCircuitPeriod_changed(self):
        text = self.inp_NewCircuitPeriod.text().strip()
        if not (text.isdigit() and 10 <= int(text) <= 86400):
            self.lbl_NewCircuitPeriod.setText(WRONG)
            return
        value = int(text)
        try:
            CONFIG["NewCircuitPeriod"] = value
        except (ValueError, OSError) as exc:
            logger.warning("Could not save NewCircuitPeriod: %s", exc)
            self.lbl_NewCircuitPeriod.setText(WRONG)
            return
        proxy = getattr(self._parent, "proxyWidget", None)
        if proxy is not None and hasattr(proxy, "tor"):
            proxy.tor.NewCircuitPeriod = value
        self.lbl_NewCircuitPeriod.setText(CORRECT)

    def set_bridges(self):
        """Validate and save only the active custom Bridge editor."""
        if str(CONFIG.get("bridge_mode", "direct")) != "custom":
            return
        if not hasattr(self, "inp_bridges"):
            # Automatic bridge pruning can precede the first visit to the
            # Bridges tab. Keep the saved snapshot and profile cache coherent.
            self._saved_bridge_records = parse_bridge_text(
                str(CONFIG["bridges"] or "")
            ).records
            self._bridge_transport = str(CONFIG.get("bridge_transport", "direct") or "direct")
            self._bridge_profiles = dict(CONFIG.get("bridge_profiles", {}) or {})
            return
        text = self.inp_bridges.toPlainText()
        parsed = parse_bridge_text(text)
        if text.strip() and parsed.invalid_records:
            self._bridge_normalize_timer.stop()
            invalid_count = len(parsed.invalid_records)
            details = " ".join(parsed.errors[:3])
            if len(parsed.errors) > 3:
                details += f" Plus {len(parsed.errors) - 3} more item(s)."
            set_localized_text(self.bridge_status_label, 
                f"Could not use {invalid_count} bridge item(s). {details} "
                "Copy the complete bridge line from Tor's bridge source. Fingerprints, when present, must be 40 hex characters. "
                "A direct bridge without a transport label is accepted, and IPv6 endpoints are normalized automatically. "
                "The last valid saved bridge list remains active until the input is fixed."
            )
            if not self._bridge_input_invalid:
                self._refresh_bridge_cards(self._saved_bridge_records, removable=False)
            self._bridge_input_invalid = True
            return

        normalized = "\n".join(parsed.records)
        records_changed = parsed.records != self._saved_bridge_records
        was_invalid = self._bridge_input_invalid
        detected_transport = (
            self._bridge_transport_for_records(parsed.records)
            if parsed.records else self._bridge_transport
        )
        profiles = dict(CONFIG.get("bridge_profiles", self._bridge_profiles) or {})
        profiles[detected_transport] = normalized
        try:
            CONFIG.update_many({
                "bridge_transport": detected_transport,
                "bridge_profiles": profiles,
                "bridges": normalized,
            })
        except (ValueError, OSError, KeyError, TypeError) as exc:
            logger.warning("Could not save bridge records: %s", exc)
            set_localized_text(self.bridge_status_label, "Bridge records could not be saved. Your previous settings were preserved.")
            if not self._bridge_input_invalid:
                self._refresh_bridge_cards(self._saved_bridge_records, removable=False)
            self._bridge_input_invalid = True
            return

        self._bridge_transport = detected_transport
        self._bridge_profiles = profiles
        if hasattr(self, "cmb_bridge_transport"):
            was_blocked = self.cmb_bridge_transport.blockSignals(True)
            try:
                detected_index = self.cmb_bridge_transport.findData(detected_transport)
                if detected_index >= 0 and self.cmb_bridge_transport.currentIndex() != detected_index:
                    self.cmb_bridge_transport.setCurrentIndex(detected_index)
            finally:
                self.cmb_bridge_transport.blockSignals(was_blocked)
        self._saved_bridge_records = parsed.records
        self._bridge_input_invalid = False
        if records_changed or was_invalid:
            self._refresh_bridge_cards(self._saved_bridge_records, removable=True)
        if normalized != text and not self._bridge_normalizing:
            self._bridge_normalize_timer.start()
            set_localized_text(self.bridge_status_label, 
                f"Detected {len(parsed.records)} bridge(s). Standardizing spacing and separating each record…"
            )
        elif not parsed.records:
            set_localized_text(self.bridge_status_label, "No bridge addresses saved.")
        else:
            set_localized_text(self.bridge_status_label, 
                f"{len(parsed.records)} bridge(s) saved in TorProxy format — one complete record per line."
            )

    def save_webtunnel_sni_imitation(self):
        """Save the optional custom SNI hostname; blank/default means no override."""
        combo = getattr(self, "cmb_webtunnel_sni", None)
        if combo is None:
            return False

        current_index = combo.currentIndex()
        current_text = combo.currentText().strip()
        if current_index >= 0 and current_text == combo.itemText(current_index):
            value = str(combo.itemData(current_index) or "").strip()
        else:
            value = current_text

        try:
            value = normalize_sni_hostname(value)
        except (TypeError, ValueError) as exc:
            set_localized_text(self.webtunnel_sni_status, str(exc))
            logger.warning("Rejected invalid WebTunnel SNI hostname: %s", exc)
            return False

        try:
            CONFIG["webtunnel_sni_imitation"] = value
        except (TypeError, ValueError, OSError, KeyError) as exc:
            set_localized_text(self.webtunnel_sni_status, "SNI setting could not be saved. The previous setting remains active.")
            logger.exception("Could not save the WebTunnel SNI preference.")
            return False

        proxy = getattr(self._parent, "proxyWidget", None)
        tor_runner = getattr(proxy, "tor", None)
        if tor_runner is not None:
            tor_runner.webtunnel_sni_imitation = value

        if value:
            set_localized_text(self.webtunnel_sni_status, 
                f"Saved SNI override: {value}. Applies to WebTunnel bridges on the next Tor start."
            )
        else:
            set_localized_text(self.webtunnel_sni_status, 
                "SNI override disabled. Lyrebird will use each WebTunnel bridge's url= hostname."
            )
        return True

    def save_webtunnel_default_tls(self, enabled: bool):
        """Persist the documented utls=none compatibility setting for Main Tor."""
        value = bool(enabled)
        try:
            CONFIG["webtunnel_use_default_tls"] = value
        except (TypeError, ValueError, OSError, KeyError):
            logger.exception("Could not save the WebTunnel TLS compatibility preference.")
            self.chk_webtunnel_default_tls.blockSignals(True)
            self.chk_webtunnel_default_tls.setChecked(bool(CONFIG["webtunnel_use_default_tls"]))
            self.chk_webtunnel_default_tls.blockSignals(False)
            set_localized_text(self.webtunnel_sni_status, 
                "WebTunnel TLS preference could not be saved. The previous setting remains active."
            )
            return False
        set_localized_text(self.webtunnel_sni_status, 
            "Go-native TLS mode saved (utls=none). Applies after restarting Main Tor."
            if value else
            "Go-native TLS compatibility mode disabled. Explicit utls= Bridge options are preserved."
        )
        return True

    def bridge_state_changed(self, state):
        checked = bool(state)
        current_mode = str(CONFIG.get("bridge_mode", "direct") or "direct")
        target_mode = (
            current_mode if checked and current_mode in {"custom", "builtin"}
            else "custom" if checked else "direct"
        )
        try:
            CONFIG.update_many({"bridge_mode": target_mode, "bridge": checked})
        except (ValueError, OSError, KeyError, TypeError) as exc:
            logger.exception("Could not save the Tor bridge enablement state.")
            blocked = self.btn_bridge.blockSignals(True)
            try:
                self.btn_bridge.setChecked(bool(CONFIG.get("bridge", False)))
            finally:
                self.btn_bridge.blockSignals(blocked)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))
            return
        self._sync_bridge_mode_ui()

    def auto_prune_bridges_changed(self, checked):
        enabled = bool(checked)
        try:
            CONFIG["auto_prune_bridges"] = enabled
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save automatic bridge cleanup preference.")
            self.chk_auto_prune_bridges.blockSignals(True)
            self.chk_auto_prune_bridges.setChecked(not enabled)
            self.chk_auto_prune_bridges.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))

    def _sync_language_controls(self):
        language = CONFIG.get("language", "en")
        for value, button in getattr(self, "language_buttons", {}).items():
            button.setChecked(value == language)
        if hasattr(self, "language_value_label"):
            set_localized_text(
                self.language_value_label,
                "Persian" if language == "fa" else "English",
            )

    def change_language(self, language, *_args):
        """Apply English or Persian without changing the app's layout direction."""
        language = str(language).strip().lower()
        if language not in {"en", "fa"}:
            return
        if self._parent is not None and hasattr(self._parent, "_set_language"):
            self._parent._set_language(language)
            return
        try:
            CONFIG["language"] = language
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save the language preference.")
            QMessageBox.warning(self, "Language", str(exc))
            self._sync_language_controls()
            return
        set_application_language(language)
        self._sync_language_controls()

    def _theme_mode_status_text(self):
        preference = CONFIG.get("theme_preference", "system")
        if preference == "system":
            resolved = "Light" if CONFIG.get("mode", "dark") == "light" else "Dark"
            return f"System · {resolved}"
        return "Light" if preference == "light" else "Dark"

    def _sync_theme_preference_controls(self):
        preference = CONFIG.get("theme_preference", "system")
        for value, button in getattr(self, "theme_mode_buttons", {}).items():
            button.setChecked(value == preference)
        if hasattr(self, "theme_mode_label"):
            set_localized_text(self.theme_mode_label, self._theme_mode_status_text())

    def _sync_visual_theme_control(self):
        selector = getattr(self, "visual_theme_selector", None)
        if selector is not None:
            selector.setCurrentIndex(selector.findData(visual_theme_key()))

    def change_visual_theme(self, index):
        theme = self.visual_theme_selector.itemData(index)
        if theme not in VISUAL_THEMES or theme == visual_theme_key():
            return
        if self._parent is not None and hasattr(self._parent, "_set_visual_theme"):
            if not self._parent._set_visual_theme(theme):
                QMessageBox.warning(self, "Visual theme", "Settings could not be saved")
            self._sync_visual_theme_control()
            return
        try:
            CONFIG["visual_theme"] = theme
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save the visual theme.")
            QMessageBox.warning(self, "Visual theme", str(exc))
            self._sync_visual_theme_control()
            return
        mode = CONFIG.get("mode", "dark")
        # Do not replace QApplication's global stylesheet here. The main
        # window owns global theme coordination; this standalone fallback only
        # updates this Settings subtree through its active-page theme pipeline.
        self.apply_theme(mode)
        self._sync_visual_theme_control()

    def set_theme_mode(self, mode):
        """Refresh the active appearance label without losing System selection."""
        if mode not in {"dark", "light"}:
            return
        self._sync_theme_preference_controls()
        self._sync_visual_theme_control()

    def change_mode(self, preference, *_args):
        """Persist System, Light, or Dark as the user's theme preference."""
        if not isinstance(preference, str):
            preference = str(getattr(preference, "text", lambda: "")()).strip().lower()
        preference = preference.lower()
        if preference not in {"system", "dark", "light"}:
            return

        if self._parent is not None and hasattr(self._parent, "_set_theme_preference"):
            self._parent._set_theme_preference(preference)
            return

        mode = resolve_system_theme(QApplication.instance()) if preference == "system" else preference
        try:
            CONFIG.update_many({"theme_preference": preference, "mode": mode})
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save the theme preference.")
            QMessageBox.warning(self, "Theme preference", str(exc))
            self._sync_theme_preference_controls()
            return
        # Runtime global stylesheet replacement would repolish every hidden
        # page. The main-window path handles chrome and active page scopes; this
        # fallback updates only this Settings window.
        self.apply_theme(mode)
        self.set_theme_mode(mode)

    def _set_connect_button_image_preference(self, enabled: bool) -> None:
        """Persist the artwork preference and repaint the live Home Connect button."""
        enabled = bool(enabled)
        try:
            CONFIG["connect_button_show_image"] = enabled
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save the Connect button image preference.")
            self.chk_connect_button_image.blockSignals(True)
            self.chk_connect_button_image.setChecked(
                bool(CONFIG.get("connect_button_show_image", False))
            )
            self.chk_connect_button_image.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))
            return

        proxy_widget = getattr(self._parent, "proxyWidget", None)
        connect_button = getattr(proxy_widget, "connect_btn", None)
        set_image_enabled = getattr(connect_button, "set_image_enabled", None)
        if callable(set_image_enabled):
            set_image_enabled(enabled)

    def _set_confirm_exit_preference(self, enabled):
        enabled = bool(enabled)
        try:
            CONFIG["confirm_exit"] = enabled
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save exit confirmation preference.")
            self.chk_confirm_exit.blockSignals(True)
            self.chk_confirm_exit.setChecked(bool(CONFIG["confirm_exit"]))
            self.chk_confirm_exit.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))

    def _set_log_level_preference(self, level: str) -> None:
        """Persist the logging threshold and apply it to the running process."""
        level = str(level or "INFO").strip().upper()
        allowed_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if level not in allowed_levels:
            return

        previous = str(CONFIG.get("log_level", "INFO") or "INFO").upper()
        try:
            CONFIG["log_level"] = level
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save the application log level.")
            selector = getattr(self, "log_level_selector", None)
            if selector is not None:
                selector.blockSignals(True)
                previous_index = selector.findData(previous)
                if previous_index >= 0:
                    selector.setCurrentIndex(previous_index)
                selector.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))
            return

        from torproxy.application import apply_logging_level

        apply_logging_level(level)
        logger.info("Application log level changed to %s.", level)

    def open_application_log(self) -> None:
        """Open TorProxy's own rotating application log in the system viewer."""
        from torproxy.paths import user_directories

        log_path = user_directories().logs / "torproxy.log"
        language = str(CONFIG.get("language", "en") or "en")
        title = translate_text("Application log", language)
        if not log_path.is_file():
            QMessageBox.information(
                self,
                title,
                translate_text(
                    "The application log file has not been created yet.",
                    language,
                ),
            )
            return

        opened = QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(log_path.resolve()))
        )
        if not opened:
            QMessageBox.warning(
                self,
                title,
                translate_text("Could not open the application log file.", language),
            )

    def _set_system_proxy_auto_preference(self, enabled: bool) -> None:
        """Save automatic/manual mode and hand the transition to Home."""
        enabled = bool(enabled)
        try:
            CONFIG.update_many({
                "system_proxy_auto": enabled,
                # Reset the manual action selector so Set/Clear can be selected
                # again whenever the user switches back to manual control.
                "system_proxy_mode": "unchanged",
            })
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save automatic system proxy preference.")
            self.chk_system_proxy_auto.blockSignals(True)
            self.chk_system_proxy_auto.setChecked(
                bool(CONFIG.get("system_proxy_auto", True))
            )
            self.chk_system_proxy_auto.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))
            return

        proxy_window = getattr(self._parent, "proxyWidget", None)
        apply_mode = getattr(proxy_window, "set_system_proxy_automatic", None)
        if callable(apply_mode):
            apply_mode(enabled)

    def _set_window_border_width(self, width: int) -> None:
        """Persist the selected Windows outline width and repaint the main window."""
        if not IS_WINDOWS:
            return
        width = max(0, min(8, int(width)))
        try:
            CONFIG["window_border_width"] = width
        except (ValueError, OSError, KeyError) as exc:
            logger.exception("Could not save the window border thickness.")
            self.window_border_width_input.blockSignals(True)
            self.window_border_width_input.setValue(
                int(CONFIG.get("window_border_width", 1))
            )
            self.window_border_width_input.blockSignals(False)
            QMessageBox.warning(self, "Settings could not be saved", str(exc))
            return

        apply_border = getattr(self._parent, "_apply_window_frame_border", None)
        if callable(apply_border):
            apply_border()

    # small utility
    @staticmethod
    def _is_valid_port(value):
        try:
            p = int(value)
            return 0 < p <= 65535
        except Exception:
            return False
