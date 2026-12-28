from collections import deque
from contextlib import contextmanager
from datetime import date
import ctypes
import sys
import time
from ctypes import wintypes

from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QScrollArea,
    QDialog,
    QWidget,
    QLabel,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QToolButton,
    QButtonGroup,
    QFrame,
    QSystemTrayIcon,
    QWidgetAction,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QLinearGradient,
    QPen,
    QPalette,
    QMouseEvent,
    QPixmap,
)
from ui_.window.design import (
    VISUAL_THEMES, apply_tooltip_palette, desktop_palette, desktop_stylesheet,
    desktop_theme_overrides, visual_theme_key,
)
from PySide6.QtCore import QEvent, QThread, QThreadPool, QTimer, Qt, Signal, QObject, QSize, QPoint, QPointF, QRect, QRectF
import qtawesome as qta
from ui_.window.theme_transition import ThemeCrossfade
from ui_.window.tray_placement import (
    tray_popup_position,
    tray_visibility_action_text,
)
from ui_.window.theme import (
    prefetch_system_animations_enabled,
    resolve_system_theme,
    system_animations_enabled,
)
from ui_.window.startup import StartupContext, resolve_startup_context
from ui_.window.i18n import (
    get_language_manager,
    set_application_language,
    set_localized_text,
    set_localized_tooltip,
    translate_text,
)
from torproxy.paths import resource_path
import logging
from config import CONFIG, IS_LINUX, IS_WINDOWS
from ui_.window.proxy_window import ProxyWindow
from ui_.window.celebrations import (
    CelebrationBanner,
    EVENTS,
    celebration_for_date as active_celebration,
    claim_celebration_announcement,
)
from ui_.window.developer_unlock import DeveloperUnlockSequence
from ui_.window.seasonal_effects import SeasonalEffectsOverlay
from ui_.window.custom_titlebar import CustomTitleBar
from ui_.window.dialogs import QMessageBox, ExitConfirmDialog
logger = logging.getLogger(__name__)

_THEME_STYLESHEET_CACHE = {}


def _build_desktop_palette(base_palette: QPalette, colors) -> QPalette:
    """Build a complete Qt palette for every state from TorProxy's color tokens.

    Qt's one-argument setColor(role, color) only updates the Active group.
    The application stylesheet uses palette(window) and palette(window-text),
    so leaving Inactive/Disabled groups untouched can expose QDarkStyle's old
    colors through otherwise theme-aware widgets.
    """
    palette = QPalette(base_palette)
    groups = (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    )
    tooltip_base = (
        colors.selected if QColor(colors.canvas).lightness() < 128 else colors.surface
    )
    role_colors = {
        QPalette.ColorRole.Window: colors.canvas,
        QPalette.ColorRole.WindowText: colors.text,
        QPalette.ColorRole.Base: colors.field,
        QPalette.ColorRole.AlternateBase: colors.surface,
        QPalette.ColorRole.ToolTipBase: tooltip_base,
        QPalette.ColorRole.ToolTipText: colors.text,
        QPalette.ColorRole.Text: colors.text,
        QPalette.ColorRole.Button: colors.surface,
        QPalette.ColorRole.ButtonText: colors.text,
        # Qt's native styles still consult these bevel/highlight roles for
        # some controls even when the main QSS is palette-driven.
        QPalette.ColorRole.Light: colors.header,
        QPalette.ColorRole.Midlight: colors.surface,
        QPalette.ColorRole.Dark: colors.border,
        QPalette.ColorRole.BrightText: colors.danger,
        QPalette.ColorRole.Highlight: colors.primary,
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.Link: colors.accent,
        QPalette.ColorRole.LinkVisited: colors.accent,
        QPalette.ColorRole.Mid: colors.border,
        QPalette.ColorRole.Shadow: colors.border,
    }
    for group in groups:
        for role, value in role_colors.items():
            palette.setColor(group, role, QColor(value))
        if group == QPalette.ColorGroup.Disabled:
            for role in (
                QPalette.ColorRole.WindowText,
                QPalette.ColorRole.Text,
                QPalette.ColorRole.ButtonText,
                QPalette.ColorRole.PlaceholderText,
            ):
                palette.setColor(group, role, QColor(colors.disabled))
        else:
            palette.setColor(
                group, QPalette.ColorRole.PlaceholderText, QColor(colors.muted)
            )
    return palette


def _set_palette_surface(widget, colors, surface: str) -> None:
    """Give a shell widget an explicit, theme-aware painted surface.

    Palette roles are set on the widget itself because the application-wide
    QDarkStyle sheet is intentionally kept stable during runtime theme changes.
    """
    if widget is None:
        return
    palette = _build_desktop_palette(widget.palette(), colors)
    for group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
        QPalette.ColorGroup.Disabled,
    ):
        palette.setColor(group, QPalette.ColorRole.Window, QColor(surface))
        palette.setColor(group, QPalette.ColorRole.Base, QColor(surface))
    widget.setPalette(palette)
    widget.setBackgroundRole(QPalette.ColorRole.Window)
    widget.setAutoFillBackground(True)
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)


# Reusable desktop widgets live in focused modules; these imports preserve the
# long-standing `from ui import ...` compatibility surface.
from ui_.window.native_geometry import (
    _DWMWA_BORDER_COLOR,
    _DWMWA_COLOR_NONE,
    _DWMWA_EXTENDED_FRAME_BOUNDS,
    _DWMWA_WINDOW_CORNER_PREFERENCE,
    _HTBOTTOM,
    _HTBOTTOMLEFT,
    _HTBOTTOMRIGHT,
    _HTCAPTION,
    _HTCLIENT,
    _HTLEFT,
    _HTMAXBUTTON,
    _HTRIGHT,
    _HTTOP,
    _HTTOPLEFT,
    _HTTOPRIGHT,
    _MONITORINFO,
    _SC_CLOSE,
    _SC_KEYMENU,
    _SC_MOVE,
    _SC_SIZE,
    _VK_SPACE,
    _WM_CAPTURECHANGED,
    _WM_DPICHANGED,
    _WM_ENTERSIZEMOVE,
    _WM_EXITSIZEMOVE,
    _WM_LBUTTONUP,
    _WM_MOUSEMOVE,
    _WM_MOVING,
    _WM_NCCALCSIZE,
    _WM_NCHITTEST,
    _WM_APP_TORPROXY_INSTALLER_SHUTDOWN,
    _WM_NCLBUTTONDBLCLK,
    _WM_NCLBUTTONDOWN,
    _WM_NCLBUTTONUP,
    _WM_NCMOUSELEAVE,
    _WM_NCMOUSEMOVE,
    _WM_NCRBUTTONUP,
    _WM_SIZING,
    _WM_SYSCOMMAND,
    _WM_SYSKEYDOWN,
    _WS_CAPTION,
    _WS_MAXIMIZEBOX,
    _WS_MINIMIZEBOX,
    _WS_OVERLAPPEDWINDOW,
    _WS_POPUP,
    _WS_SYSMENU,
    _WS_THICKFRAME,
    _clamp_window_rect_to_work_area,
    _native_main_window_style,
    _native_point_to_logical,
    _native_resize_border,
    _native_resize_hit_test,
    _native_titlebar_hit_test,
    _supports_native_window_corners,
)
from ui_.widgets.chrome import (
    GlassIsland,
    TopMenuBar,
    TopNotificationButton,
    TopStatusButton,
    _HomeIslandMouseReleaseGuard,
    _ReleaseSafeButton,
)
from ui_.widgets.navigation import (
    DeferredPagePlaceholder,
    GlassButtonSurface,
    GlassNavigationButton,
    HoverIconButton,
    PageSpinner,
    UpdatesMenuButton,
)
from ui_.widgets.overlays import (
    NativeClientSurface,
    RoundedPopupMenu,
    TrayPopupFrame,
    WindowFrameOverlay,
    _DeferredPageActivityFilter,
)
from ui_.window.mixins.deferred_pages import DeferredPagesMixin

def _theme_stylesheet(mode, visual_theme=None):
    """Build each QDarkStyle stylesheet once for a resolved appearance snapshot."""
    selected_visual_theme = visual_theme or visual_theme_key()
    cache_key = (mode, selected_visual_theme)
    cached = _THEME_STYLESHEET_CACHE.get(cache_key)
    if cached is None:
        cached = desktop_stylesheet(mode, selected_visual_theme)
        _THEME_STYLESHEET_CACHE[cache_key] = cached
    return cached


class Window(DeferredPagesMixin, QMainWindow):
    PAGE_HOME = 0
    PAGE_SETTINGS = 1
    PAGE_BUNDLES = 2
    PAGE_SYSTEM_TUNNEL = 3
    PAGE_HELP = 4
    PAGE_STATISTICS = 5
    PAGE_CUSTOM_TOR = 6
    PAGE_DEVELOPER_TOR = 7
    PAGE_STATUS = 8

    _PAGE_PRELOAD_START_DELAY_MS = 450
    _PAGE_PRELOAD_IDLE_GRACE_SECONDS = 0.9
    _PAGE_PRELOAD_RETRY_MS = 850
    _PAGE_PRELOAD_GAP_MS = 1100

    toggle_visibility_signal = Signal()
    hotkey_error_signal = Signal(str)
    @staticmethod
    def _configure_linux_native_surface(window, *, is_linux=None) -> None:
        """Enable alpha only in the native client surface; keep OS decorations."""
        if is_linux is None:
            is_linux = IS_LINUX
        if not is_linux:
            return
        # The window manager still owns the title bar and frame. The alpha
        # channel is used solely for the antialiased lower client-corner pixels.
        # This must be configured before Qt creates/shows the native window.
        window.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        window.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        window.setStyleSheet(
            "QMainWindow { background: transparent; border: none; }"
        )
        # Setting a stylesheet can re-enable styled-background painting.
        # Keep the top-level surface transparent after the rule is installed.
        window.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        window.setAutoFillBackground(False)

    def __init__(self, startup_context: StartupContext | None = None):
        window_init_started = time.perf_counter()
        super().__init__()
        if startup_context is None:
            startup_context = resolve_startup_context(
                CONFIG, QApplication.instance()
            )
        self._startup_context = startup_context

        # Read Reduce Motion outside the GUI thread before the first theme change.
        prefetch_system_animations_enabled()
        if startup_context.is_windows:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        elif startup_context.is_linux:
            self._configure_linux_native_surface(self, is_linux=True)
        self.main_widget = (
            NativeClientSurface(self) if startup_context.is_linux else QWidget(self)
        )
        self.setCentralWidget(self.main_widget)
        self.main_layout = QVBoxLayout(self.main_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        self.setWindowTitle("TorProxy")
        # Set the native window icon explicitly; some Linux shells do not use
        # QApplication's fallback icon when grouping an unregistered app window.
        self.setWindowIcon(QIcon(resource_path("assets/icon.png")))
        self._activity_statuses = {}
        self._activity_status_sequence = 0
        self.resize(1080, 720)
        self.setMinimumSize(780, 560)

        self._window_frame_refresh_timer = None
        if startup_context.is_windows:
            self._window_frame_refresh_timer = QTimer(self)
            self._window_frame_refresh_timer.setSingleShot(True)
            self._window_frame_refresh_timer.setInterval(90)
            self._window_frame_refresh_timer.timeout.connect(
                self._apply_window_frame_border
            )

        # Home is the only feature page required for the first frame. Lightweight
        # placeholders reserve stable indices while page imports and heavyweight
        # widget/service work are deferred until the user first opens each page.
        self.stack = QStackedWidget()
        self.stack.setObjectName("pageStack")
        # Let main_widget paint the live canvas behind transparent pages.
        # This is installed once; theme changes only update the parent's palette.
        self.stack.setStyleSheet(
            "QStackedWidget#pageStack { background: transparent; border: none; "
            "outline: none; padding: 0; margin: 0; }"
        )
        self.stack.setAutoFillBackground(False)
        self.stack.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.stack.setFrameShape(QFrame.Shape.NoFrame)
        self.stack.setLineWidth(0)

        self._developer_unlock_sequence = DeveloperUnlockSequence()
        self.seasonal_effects_overlay = SeasonalEffectsOverlay(self.stack)
        self._refresh_automatic_seasonal_event()
        self._seasonal_event_refresh_timer = QTimer(self)
        self._seasonal_event_refresh_timer.setInterval(60 * 60 * 1000)
        self._seasonal_event_refresh_timer.timeout.connect(
            self._refresh_automatic_seasonal_event
        )
        self._seasonal_event_refresh_timer.start()
        self._constraining_move = False
        self._native_snap_hwnd = 0
        self._native_user32 = None
        self._native_dwmapi = None
        self._native_dwm_get_window_attribute = None
        self._native_map_window_points = None
        self._native_get_window_rect = None
        self._native_dpi_scale = 1.0
        self._native_move_loop_active = False
        # WM_ENTERSIZEMOVE covers both moving and sizing; keep an explicit
        # sizing flag so no move-only policy can compete with WM_SIZING.
        self._native_size_loop_active = False
        self._native_max_button_pressed = False
        self._native_max_button_hovered = False
        self._native_window_corner_mode = None
        self._native_window_corners_applied = False
        home_controller_started = time.perf_counter()
        self.proxyWidget = ProxyWindow(self)
        home_controller_ms = (time.perf_counter() - home_controller_started) * 1000.0
        deferred_shell_started = time.perf_counter()
        self.stack.addWidget(self.proxyWidget)
        self._page_titles = {
            self.PAGE_SETTINGS: "Settings",
            self.PAGE_BUNDLES: "Updates",
            self.PAGE_SYSTEM_TUNNEL: "System Tunnel",
            self.PAGE_HELP: "Keyboard Shortcuts",
            self.PAGE_STATISTICS: "Statistics",
            self.PAGE_CUSTOM_TOR: "Custom Tor",
            self.PAGE_DEVELOPER_TOR: "Developer Tor",
            self.PAGE_STATUS: "Network status",
        }
        self._page_placeholders = {}
        self._page_states = {}
        # Keep user-requested loads and quiet page warm-up in separate queues.
        # Demand always wins; automatic warm-up is paced and allowed only after
        # a sustained idle interval. Module imports use a separate low-priority worker.
        self._page_load_queue = deque()
        self._page_preload_queue = deque()
        self._page_loading_index = None
        self._page_loading_is_preload = False
        self._page_preload_next_allowed_at = 0.0
        self._deferred_page_preloading_started = False
        self._page_preloading_paused = False
        self._last_user_activity_at = time.monotonic()
        self._page_activity_filter = _DeferredPageActivityFilter(self)
        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self._page_activity_filter)
        self._pending_settings_navigation = None
        self._page_load_timer = QTimer(self)
        self._page_load_timer.setSingleShot(True)
        self._page_load_timer.timeout.connect(self._load_next_deferred_page)
        self._page_build_timer = QTimer(self)
        self._page_build_timer.setSingleShot(True)
        self._page_build_timer.timeout.connect(self._prepare_active_deferred_page_module)
        self._page_construct_timer = QTimer(self)
        self._page_construct_timer.setSingleShot(True)
        self._page_construct_timer.timeout.connect(self._construct_active_deferred_page)
        self._page_preload_start_timer = QTimer(self)
        self._page_preload_start_timer.setSingleShot(True)
        self._page_preload_start_timer.timeout.connect(
            self._start_deferred_page_preloading
        )
        self._page_import_pool = QThreadPool(self)
        self._page_import_pool.setMaxThreadCount(1)
        self._page_import_pool.setExpiryTimeout(10000)
        # Import page modules on a dedicated low-priority worker. It does not
        # borrow capacity from Tor/network workers or occupy the Qt GUI thread.
        try:
            self._page_import_pool.setThreadPriority(QThread.Priority.LowPriority)
        except (AttributeError, RuntimeError, TypeError):
            logger.debug(
                "Could not lower deferred page import thread priority.",
                exc_info=True,
            )
        self._page_import_worker = None
        self._page_importing_index = None
        self._page_imported_indices = set()
        self._page_import_errors = {}
        for page_index in range(self.PAGE_SETTINGS, self.PAGE_STATUS + 1):
            placeholder = DeferredPagePlaceholder(
                self._page_titles[page_index], self.stack
            )
            placeholder.retry_requested.connect(
                lambda selected=page_index: self._retry_deferred_page(selected)
            )
            self.stack.addWidget(placeholder)
            self._page_placeholders[page_index] = placeholder
            self._page_states[page_index] = "unloaded"

        self.settingWidget = None
        self.block_host_window = None
        self.exclude_host_window = None
        self.updater_window = None
        self.tunnel_window = None
        self.shortcutsWidget = None
        self.statisticsWidget = None
        self.customTorWidget = None
        self.developerTorWidget = None
        self.statusWidget = None
        self._traffic_session_state = self._create_traffic_session_state()

        deferred_shell_ms = (time.perf_counter() - deferred_shell_started) * 1000.0
        window_chrome_started = time.perf_counter()
        if startup_context.is_windows:
            self.title_bar = CustomTitleBar(self)
            self.main_layout.addWidget(self.title_bar)
        self.set_activity_status("startup", "Preparing TorProxy…", priority=5)
        self._createMenuBar()
        self._create_window_system_menu()

        # Pages fill the central surface directly; no extra card/frame around Home,
        # Settings, or the other stacked pages.
        self.main_layout.addWidget(self.stack, 1)
        # The custom outline belongs only to TorProxy's frameless Windows
        # shell. Linux keeps the native decorated QMainWindow so its window
        # manager/compositor owns the outer border, shadow and corner clipping.
        self.window_frame_overlay = self._create_window_frame_overlay(
            self.main_widget, is_windows=startup_context.is_windows
        )
        if self.window_frame_overlay is not None:
            self._apply_window_frame_border()
        window_chrome_ms = (time.perf_counter() - window_chrome_started) * 1000.0
        # Select the first page after the stack has real geometry in the root layout.
        home_selection_started = time.perf_counter()
        self._show_page(self.PAGE_HOME)
        home_selection_ms = (time.perf_counter() - home_selection_started) * 1000.0

        self._state_timer = QTimer(self)
        self._state_timer.setInterval(1000)
        self._state_timer.timeout.connect(self._update_global_state)
        self._state_timer.start()
        # _show_page(PAGE_HOME) already refreshed the initial status once.
        # The timer owns subsequent refreshes; do not sample traffic or update
        # the system-tunnel hint a second time during construction.
        theme_setup_started = time.perf_counter()
        # The effective appearance was resolved once by the application
        # bootstrap. Applying it here styles the newly-created widget tree;
        # it does not re-detect the OS theme or change the startup decision.
        self._set_theme(startup_context.theme_mode)
        # Qt 6.5+ forwards native desktop appearance changes through QStyleHints.
        # Only follow these changes while the user preference remains System.
        try:
            self._system_theme_hints = QGuiApplication.styleHints()
            self._system_theme_hints.colorSchemeChanged.connect(
                self._on_system_color_scheme_changed
            )
        except (AttributeError, RuntimeError):
            self._system_theme_hints = None
            logger.debug("Live system theme notifications are unavailable.", exc_info=True)

        # Some platform plugins expose colorScheme() but do not reliably emit
        # colorSchemeChanged (notably across shell/desktop updates). Polling the
        # tiny native scheme query is a cheap fallback; the handler is a no-op
        # unless the user's preference is System and the actual mode changed.
        self._system_theme_poll_timer = QTimer(self)
        self._system_theme_poll_timer.setInterval(1000)
        self._system_theme_poll_timer.timeout.connect(
            self._on_system_color_scheme_changed
        )
        self._system_theme_poll_timer.start()

        # Cache stylesheet strings only. Reapplying alternate QSS to the hidden
        # widget tree would repolish every descendant before the first frame.

        theme_setup_ms = (time.perf_counter() - theme_setup_started) * 1000.0
        tray_setup_started = time.perf_counter()
        self._exit_authorized = False
        self._exit_request_pending = False
        self._exit_request_in_progress = False
        self._shutdown_in_progress = False
        self._shutdown_complete = False
        self._deferred_startup_started = False
        self._hotkey_start_worker = None
        self.tray_icon = QSystemTrayIcon(self)
        self._set_connection_icon_state(
            getattr(self, "_connection_icon_connected", False),
            force=True,
        )
        self.tray_icon.setToolTip("TorProxy")
        # The tray UI is a single frameless popup surface, not a native QMenu.
        # This avoids combining the platform's rounded menu frame with our own
        # stylesheet border, which produced two mismatched outlines.
        self.tray_menu = TrayPopupFrame(self)
        self.tray_menu.setMinimumWidth(286)

        self.tray_menu_layout = QVBoxLayout(self.tray_menu)
        self.tray_menu_layout.setContentsMargins(8, 8, 8, 8)
        self.tray_menu_layout.setSpacing(2)

        def add_tray_separator():
            separator = QFrame(self.tray_menu)
            separator.setObjectName("trayMenuSeparator")
            separator.setFrameShape(QFrame.Shape.HLine)
            separator.setFixedHeight(1)
            self.tray_menu_layout.addWidget(separator)

        self.tray_toggle_action = QAction("Hide window", self)
        self.tray_toggle_action.triggered.connect(self._toggle_visibility)
        self.tray_toggle_button = QPushButton("Hide window", self.tray_menu)
        self.tray_toggle_button.setObjectName("trayPopupAction")
        self.tray_toggle_button.setIconSize(QSize(16, 16))
        self.tray_toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tray_toggle_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tray_toggle_button.clicked.connect(self.tray_toggle_action.trigger)
        self.tray_toggle_button.clicked.connect(self.tray_menu.hide)
        self.tray_menu_layout.addWidget(self.tray_toggle_button)
        add_tray_separator()

        # Keep the three tray choices wired to the same policy combo and
        # handler used by Home; never change OS proxy settings through a second path.
        self.tray_proxy_section = QWidget(self.tray_menu)
        self.tray_proxy_section.setObjectName("trayMenuSection")
        self.tray_proxy_section.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.tray_proxy_section.setAutoFillBackground(False)
        proxy_section_layout = QHBoxLayout(self.tray_proxy_section)
        proxy_section_layout.setContentsMargins(14, 3, 12, 0)
        self.tray_proxy_section_label = QLabel("SYSTEM PROXY", self.tray_proxy_section)
        self.tray_proxy_section_label.setObjectName("trayMenuSectionLabel")
        self.tray_proxy_section_label.setAttribute(
            Qt.WidgetAttribute.WA_StyledBackground, False
        )
        self.tray_proxy_section_label.setAutoFillBackground(False)
        proxy_section_layout.addWidget(self.tray_proxy_section_label)
        self.tray_menu_layout.addWidget(self.tray_proxy_section)

        self.tray_system_proxy_mode_actions = {}
        self.tray_system_proxy_mode_rows = {}
        tray_proxy_modes = (
            ("set", "Set system proxy"),
            ("unchanged", "Do not change system proxy"),
            ("clear", "Clear system proxy"),
        )
        for mode, label in tray_proxy_modes:
            action = QAction(label, self)
            action.triggered.connect(
                lambda _checked=False, selected_mode=mode:
                    self._set_tray_system_proxy_mode(selected_mode)
            )
            row = QWidget(self.tray_menu)
            row.setObjectName("trayPolicyRow")
            row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            row.setAutoFillBackground(False)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(2, 1, 2, 1)
            row_layout.setSpacing(4)

            button = QPushButton(label, row)
            button.setObjectName("trayPolicyButton")
            button.setIconSize(QSize(16, 16))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            button.setMinimumHeight(32)
            button.clicked.connect(action.trigger)
            button.clicked.connect(self.tray_menu.hide)
            row_layout.addWidget(button, 1)

            check_label = QLabel("", row)
            check_label.setObjectName("trayPolicyCheck")
            check_label.setFixedWidth(22)
            check_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            check_label.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            check_label.setAutoFillBackground(False)
            row_layout.addWidget(check_label, 0)

            self.tray_menu_layout.addWidget(row)
            self.tray_system_proxy_mode_actions[mode] = action
            self.tray_system_proxy_mode_rows[mode] = {
                "widget": row,
                "button": button,
                "check": check_label,
            }

        add_tray_separator()
        self.tray_exit_action = QAction("Exit", self)
        self.tray_exit_action.triggered.connect(self.ask_close)
        self.tray_exit_button = QPushButton("Exit", self.tray_menu)
        self.tray_exit_button.setObjectName("trayPopupAction")
        self.tray_exit_button.setIconSize(QSize(16, 16))
        self.tray_exit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tray_exit_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tray_exit_button.clicked.connect(self.tray_exit_action.trigger)
        self.tray_exit_button.clicked.connect(self.tray_menu.hide)
        self.tray_menu_layout.addWidget(self.tray_exit_button)

        # Ubuntu/GNOME and other Linux panels expose a native StatusNotifier
        # menu. Let the shell anchor that menu to the real tray item instead of
        # trying to position a custom top-level QWidget relative to the cursor.
        self.tray_native_menu = None
        self.tray_native_section_action = None
        if sys.platform.startswith("linux"):
            self.tray_native_menu = QMenu(self)
            self.tray_native_menu.setObjectName("trayNativeContextMenu")
            self.tray_native_menu.addAction(self.tray_toggle_action)
            self.tray_native_menu.addSeparator()
            self.tray_native_section_action = self.tray_native_menu.addSection(
                "SYSTEM PROXY"
            )
            for mode, _label in tray_proxy_modes:
                action = self.tray_system_proxy_mode_actions[mode]
                action.setCheckable(True)
                self.tray_native_menu.addAction(action)
            self.tray_native_menu.addSeparator()
            self.tray_native_menu.addAction(self.tray_exit_action)
            self.tray_icon.setContextMenu(self.tray_native_menu)
            # The shell may display this menu directly without entering our
            # activation callback. Refresh the action immediately before show.
            self.tray_native_menu.aboutToShow.connect(self._sync_tray_toggle_action)

        proxy_mode_combo = getattr(self.proxyWidget, "system_proxy_mode", None)
        if proxy_mode_combo is not None:
            proxy_mode_combo.currentIndexChanged.connect(self._sync_tray_system_proxy_actions)
        self._sync_tray_system_proxy_actions()
        self._sync_tray_menu_theme()

        # Do not give the menu to the shell: Windows chooses its own anchor and
        # may open it downward over the tray icon. Position our menu explicitly.
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

        # Event cards are deliberately delayed until after the first Home frame.
        self._celebration_banner = None
        self._celebration_seen_keys = set()
        self._celebration_check_timer = QTimer(self)
        self._celebration_check_timer.setInterval(60 * 60 * 1000)
        self._celebration_check_timer.timeout.connect(self._check_for_celebration)
        self._celebration_check_timer.start()
        QTimer.singleShot(1400, self._check_for_celebration)

        self.toggle_visibility_signal.connect(self._toggle_visibility)
        self.hotkey_error_signal.connect(self._on_hotkey_error)
        # The hotkey backend is imported and constructed after the first Home frame.
        self.hotkey_manager = None
        # Global hotkeys are started asynchronously after the first Home frame.
        # Create the HWND while hidden and advertise the native sizing/maximize
        # capabilities before the first frame is shown to Windows.
        self._enable_native_snap_support()
        tray_setup_ms = (time.perf_counter() - tray_setup_started) * 1000.0
        window_init_ms = (time.perf_counter() - window_init_started) * 1000.0
        logger.info(
            "Window construction breakdown: Home controller %.1f ms; deferred page shell %.1f ms; "
            "window chrome/navigation %.1f ms; initial Home selection %.1f ms; "
            "theme setup %.1f ms; tray/native setup %.1f ms; total %.1f ms.",
            home_controller_ms,
            deferred_shell_ms,
            window_chrome_ms,
            home_selection_ms,
            theme_setup_ms,
            tray_setup_ms,
            window_init_ms,
        )

    def _refresh_activity_status(self) -> None:
        """Render the highest-priority live task in the native/custom title bar."""
        current = max(
            self._activity_statuses.values(),
            key=lambda entry: (entry[0], entry[1]),
            default=None,
        )
        source = current[2] if current is not None else ""
        language = str(CONFIG.get("language", "en") or "en")
        rendered = translate_text(source, language) if source else ""
        if IS_WINDOWS and hasattr(self, "title_bar"):
            self.title_bar.set_activity_text(rendered)
        self.setWindowTitle(f"TorProxy — {rendered}" if rendered else "TorProxy")

    def _create_window_system_menu(self):
        """Create the app-themed equivalent of the Windows caption system menu."""
        self.window_system_menu = QMenu(self)
        self.window_system_menu.setObjectName("windowSystemMenu")
        self.window_system_menu.setMinimumWidth(208)
        self.window_system_menu.setSeparatorsCollapsible(False)
        self.window_system_actions = {}

        action_specs = (
            ("restore", "Restore"),
            ("move", "Move"),
            ("size", "Size"),
        )
        for key, label in action_specs:
            self.window_system_actions[key] = self.window_system_menu.addAction(label)

        self.window_system_menu.addSeparator()
        self.window_system_actions["minimize"] = self.window_system_menu.addAction("Minimize")
        self.window_system_actions["maximize"] = self.window_system_menu.addAction("Maximize")
        self.window_system_menu.addSeparator()
        close_action = QAction("Close", self)
        close_action.setShortcut(QKeySequence("Alt+F4"))
        close_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.addAction(close_action)
        self.window_system_menu.addAction(close_action)
        self.window_system_actions["close"] = close_action

        self.window_system_actions["restore"].triggered.connect(self.showNormal)
        self.window_system_actions["move"].triggered.connect(
            lambda _checked=False: self._post_native_system_command(_SC_MOVE)
        )
        self.window_system_actions["size"].triggered.connect(
            lambda _checked=False: self._post_native_system_command(_SC_SIZE)
        )
        self.window_system_actions["minimize"].triggered.connect(self.showMinimized)
        self.window_system_actions["maximize"].triggered.connect(self.showMaximized)
        # Windows system-menu Close dismisses the window to the tray. Full
        # application shutdown is deliberately reserved for the Tray Exit action.
        close_action.triggered.connect(self.hide_to_tray)
        self.window_system_menu.aboutToShow.connect(self._sync_window_system_menu_actions)
        self._window_system_menu_pending = False

    def _sync_window_system_menu_actions(self):
        """Enable only the window commands that make sense in its current state."""
        actions = getattr(self, "window_system_actions", {})
        maximized = self.isMaximized()
        minimized = self.isMinimized()
        enabled = {
            "restore": maximized or minimized,
            "move": not maximized and not minimized,
            "size": not maximized and not minimized,
            "minimize": not minimized,
            "maximize": not maximized and not minimized,
            "close": True,
        }
        for key, state in enabled.items():
            action = actions.get(key)
            if action is not None:
                action.setEnabled(state)

    def _sync_window_system_menu_theme(self, mode=None):
        """Match the caption menu's surface, separators, hover and icons to the app theme."""
        menu = getattr(self, "window_system_menu", None)
        if menu is None:
            return

        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        surface, border, text, muted = p.surface, p.border, p.text, p.disabled
        hover, divider, danger, icon_color = p.selected, p.border, p.danger, p.text

        menu.setStyleSheet(f"""
            QMenu#windowSystemMenu {{
                background-color: {surface};
                color: {text};
                border: 1px solid {border};
                border-radius: 12px;
                padding: 6px;
            }}
            QMenu#windowSystemMenu::item {{
                color: {text};
                background: transparent;
                padding: 7px 18px 7px 10px;
                margin: 1px 3px;
                min-height: 19px;
                border-radius: 7px;
            }}
            QMenu#windowSystemMenu::item:selected {{
                color: {text};
                background-color: {hover};
            }}
            QMenu#windowSystemMenu::item:disabled {{
                color: {muted};
            }}
            QMenu#windowSystemMenu::separator {{
                height: 1px;
                background-color: {divider};
                margin: 4px 10px;
            }}
        """)

        icon_names = {
            "restore": "fa6s.window-restore",
            "move": "fa6s.arrows-up-down-left-right",
            "size": "fa6s.expand",
            "minimize": "fa6s.window-minimize",
            "maximize": "fa6s.window-maximize",
            "close": "fa6s.xmark",
        }
        for key, icon_name in icon_names.items():
            action = self.window_system_actions.get(key)
            if action is not None:
                color = danger if key == "close" else icon_color
                action.setIcon(qta.icon(icon_name, color=color))

    def _post_native_system_command(self, command):
        """Let Windows perform its native Move/Size interaction."""
        if not IS_WINDOWS:
            return
        hwnd = int(getattr(self, "_native_snap_hwnd", 0) or self.winId())
        user32 = getattr(self, "_native_user32", None)
        if not hwnd or user32 is None:
            return
        try:
            if command == _SC_MOVE:
                # SC_MOVE starts its drag from the current pointer position.
                # Place that pointer at the title bar's center first, instead
                # of leaving it at the edge where the system menu was opened.
                titlebar = getattr(self, "title_bar", None)
                if titlebar is not None:
                    center = titlebar.rect().center()
                    QCursor.setPos(titlebar.mapToGlobal(center))

            post_message = user32.PostMessageW
            post_message.argtypes = (
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            )
            post_message.restype = wintypes.BOOL
            if not post_message(
                wintypes.HWND(hwnd),
                _WM_SYSCOMMAND,
                wintypes.WPARAM(command),
                wintypes.LPARAM(0),
            ):
                logger.debug("Could not post native window command 0x%X.", command)
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Native window command failed.", exc_info=True)

    def _queue_window_system_menu(self, position=None, *, keyboard=False):
        """Defer popup creation until the current native message has returned."""
        if getattr(self, "_window_system_menu_pending", False):
            return
        self._window_system_menu_pending = True
        anchor = QPoint(position) if position is not None else None
        QTimer.singleShot(
            0,
            lambda current_anchor=anchor, from_keyboard=keyboard:
                self._show_window_system_menu(current_anchor, keyboard=from_keyboard),
        )

    def _show_window_system_menu(self, position=None, *, keyboard=False):
        self._window_system_menu_pending = False
        menu = getattr(self, "window_system_menu", None)
        if menu is None or not self.isVisible() or self.isMinimized():
            return

        if position is None:
            titlebar = getattr(self, "title_bar", None)
            if titlebar is None:
                return
            position = titlebar.app_icon.mapToGlobal(
                QPoint(0, titlebar.app_icon.height())
            )

        self._sync_window_system_menu_actions()
        menu.popup(position)
        if keyboard:
            first_enabled = next(
                (
                    action for action in menu.actions()
                    if action.isEnabled() and not action.isSeparator()
                ),
                None,
            )
            if first_enabled is not None:
                menu.setActiveAction(first_enabled)

    def _enable_native_snap_support(self):
        """Expose a custom frame as a native, resizable Windows main window."""
        if not IS_WINDOWS:
            return

        try:
            hwnd = int(self.winId())
            if not hwnd or hwnd == self._native_snap_hwnd:
                return

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            # Cache APIs used by WM_NCHITTEST. That message is frequent while
            # resizing/hovering near the frame; DLL lookup and ctypes signature
            # setup must not happen in the interactive hit-test path.
            self._native_user32 = user32
            try:
                self._native_dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
                self._native_dwm_get_window_attribute = (
                    self._native_dwmapi.DwmGetWindowAttribute
                )
                self._native_dwm_get_window_attribute.argtypes = (
                    ctypes.c_void_p,
                    ctypes.c_uint,
                    ctypes.c_void_p,
                    ctypes.c_uint,
                )
                self._native_dwm_get_window_attribute.restype = ctypes.c_long
            except (AttributeError, OSError):
                self._native_dwmapi = None
                self._native_dwm_get_window_attribute = None
                logger.debug("DWM frame-bound queries are unavailable.", exc_info=True)

            map_window_points = user32.MapWindowPoints
            map_window_points.argtypes = (
                wintypes.HWND, wintypes.HWND,
                ctypes.POINTER(wintypes.POINT), wintypes.UINT
            )
            map_window_points.restype = ctypes.c_int
            self._native_map_window_points = map_window_points

            get_window_rect = user32.GetWindowRect
            get_window_rect.argtypes = (
                wintypes.HWND, ctypes.POINTER(wintypes.RECT)
            )
            get_window_rect.restype = wintypes.BOOL
            self._native_get_window_rect = get_window_rect

            self._native_dpi_scale = max(1.0, float(self.devicePixelRatioF()))
            get_dpi_for_window = getattr(user32, "GetDpiForWindow", None)
            if get_dpi_for_window is not None:
                get_dpi_for_window.argtypes = (wintypes.HWND,)
                get_dpi_for_window.restype = wintypes.UINT
                native_dpi = int(get_dpi_for_window(wintypes.HWND(hwnd)))
                if native_dpi > 0:
                    self._native_dpi_scale = max(1.0, native_dpi / 96.0)

            get_window_long = getattr(
                user32, "GetWindowLongPtrW", user32.GetWindowLongW
            )
            set_window_long = getattr(
                user32, "SetWindowLongPtrW", user32.SetWindowLongW
            )
            get_window_long.argtypes = (wintypes.HWND, ctypes.c_int)
            get_window_long.restype = ctypes.c_ssize_t
            set_window_long.argtypes = (
                wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t
            )
            set_window_long.restype = ctypes.c_ssize_t

            # Qt's FramelessWindowHint initially creates a WS_POPUP window.
            # Normalize it to WS_OVERLAPPEDWINDOW so Windows owns the normal
            # taskbar minimize/restore transition and its configured animation.
            # WM_NCCALCSIZE below keeps the entire client area available to our
            # custom title bar, so no native caption is painted over the UI.
            style_index = -16  # GWL_STYLE
            style = int(get_window_long(wintypes.HWND(hwnd), style_index)) & 0xFFFFFFFF
            native_style = _native_main_window_style(style)
            if native_style != style:
                ctypes.set_last_error(0)
                previous = set_window_long(
                    wintypes.HWND(hwnd),
                    style_index,
                    ctypes.c_ssize_t(native_style),
                )
                error = ctypes.get_last_error()
                if previous == 0 and error:
                    raise OSError(error, "SetWindowLongPtrW failed")

                # Recalculate the non-client frame after changing native styles.
                # The WM_NCCALCSIZE handler preserves our custom client geometry.
                set_window_pos = user32.SetWindowPos
                set_window_pos.argtypes = (
                    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                    ctypes.c_int, ctypes.c_int, wintypes.UINT
                )
                set_window_pos.restype = wintypes.BOOL
                flags = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
                if not set_window_pos(
                    wintypes.HWND(hwnd), None, 0, 0, 0, 0, flags
                ):
                    raise ctypes.WinError(ctypes.get_last_error())

            self._native_snap_hwnd = hwnd
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug(
                "Could not enable native Windows snap/maximize styles.",
                exc_info=True,
            )

    def _set_native_max_button_hovered(self, hovered):
        """Mirror the non-client hover state to the Qt maximize button."""
        hovered = bool(hovered)
        if hovered == self._native_max_button_hovered:
            return
        self._native_max_button_hovered = hovered
        titlebar = getattr(self, "title_bar", None)
        button = getattr(titlebar, "btn_max", None) if titlebar is not None else None
        if button is not None:
            QApplication.sendEvent(
                button,
                QEvent(QEvent.Type.Enter if hovered else QEvent.Type.Leave),
            )
            button.update()

    def _forward_native_max_button_mouse_event(self, event_type, button, buttons):
        """Translate native non-client mouse messages to the existing Qt maximize button."""
        titlebar = getattr(self, "title_bar", None)
        target = getattr(titlebar, "btn_max", None) if titlebar is not None else None
        if target is None:
            return

        global_position = QCursor.pos()
        local_position = target.mapFromGlobal(global_position)
        event = QMouseEvent(
            event_type,
            QPointF(local_position),
            QPointF(global_position),
            button,
            buttons,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(target, event)

    def nativeEvent(self, event_type, message):
        """Give Windows native drag and maximize hit-testing for the custom title bar."""
        if not IS_WINDOWS or event_type != b"windows_generic_MSG":
            return super().nativeEvent(event_type, message)

        try:
            native_message = wintypes.MSG.from_address(int(message))

            if (
                native_message.message == _WM_NCRBUTTONUP
                and (int(native_message.wParam) & 0xFFFF) == _HTCAPTION
            ):
                self._queue_window_system_menu(QCursor.pos())
                return True, 0

            if (
                native_message.message == _WM_SYSKEYDOWN
                and int(native_message.wParam) == _VK_SPACE
                and int(native_message.lParam) & 0x20000000
            ):
                self._queue_window_system_menu(keyboard=True)
                return True, 0

            if native_message.message == _WM_SYSCOMMAND:
                system_command = int(native_message.wParam) & 0xFFF0
                if system_command == _SC_CLOSE:
                    # Taskbar Close, the native caption close and Alt+F4 are
                    # ordinary window-dismissal actions. Keep Tor alive in the
                    # tray; the Tray menu's explicit Exit command owns shutdown.
                    QTimer.singleShot(0, self.hide_to_tray)
                    return True, 0
                if system_command == _SC_KEYMENU and int(native_message.lParam) == _VK_SPACE:
                    self._queue_window_system_menu(keyboard=True)
                    return True, 0

            if native_message.message == _WM_APP_TORPROXY_INSTALLER_SHUTDOWN:
                # The installer uses a private message instead of WM_CLOSE:
                # ordinary window close intentionally hides TorProxy in the tray.
                QTimer.singleShot(0, self._begin_installer_shutdown)
                return True, 0

            if (
                native_message.message == _WM_NCLBUTTONDOWN
                and (int(native_message.wParam) & 0xFFFF) in (
                    _HTLEFT, _HTRIGHT, _HTTOP, _HTTOPLEFT, _HTTOPRIGHT,
                    _HTBOTTOM, _HTBOTTOMLEFT, _HTBOTTOMRIGHT,
                )
            ):
                # Mark the resize loop from the initiating non-client press,
                # before the first WM_SIZING/Qt move notification can arrive.
                self._native_size_loop_active = True

            if native_message.message == _WM_DPICHANGED:
                dpi_x = int(native_message.wParam) & 0xFFFF
                if dpi_x > 0:
                    self._native_dpi_scale = max(1.0, dpi_x / 96.0)
                # Let Qt process the suggested resize first, then re-apply the
                # DWM frame attributes on the destination monitor. DWM owns the
                # corner geometry, so it remains native rather than being
                # manually scaled with the window's device-pixel ratio.
                QTimer.singleShot(
                    0, lambda: self._apply_window_frame_border(force_native=True)
                )
                return super().nativeEvent(event_type, message)

            # The OS uses HTMAXBUTTON for the native Snap Layouts dwell. These
            # non-client messages do not reach QPushButton normally, so bridge them
            # to the existing Qt widget rather than drawing a second native control.
            titlebar = getattr(self, "title_bar", None)
            max_button = getattr(titlebar, "btn_max", None) if titlebar is not None else None

            if native_message.message == _WM_NCMOUSEMOVE:
                if self._native_max_button_hovered:
                    self._forward_native_max_button_mouse_event(
                        QEvent.Type.MouseMove,
                        Qt.MouseButton.NoButton,
                        Qt.MouseButton.NoButton,
                    )
                    # Deliver the movement to Qt, not DefWindowProc's classic
                    # caption-button loop. The OS still sees HTMAXBUTTON in hit-test.
                    return True, 0

            if native_message.message == _WM_NCMOUSELEAVE:
                self._set_native_max_button_hovered(False)
                return True, 0

            if (
                native_message.message in (_WM_NCLBUTTONDOWN, _WM_NCLBUTTONDBLCLK)
                and max_button is not None
                and max_button.rect().contains(max_button.mapFromGlobal(QCursor.pos()))
            ):
                self._native_max_button_pressed = True
                user32 = self._native_user32 or ctypes.WinDLL("user32", use_last_error=True)
                set_capture = user32.SetCapture
                set_capture.argtypes = (wintypes.HWND,)
                set_capture.restype = wintypes.HWND
                set_capture(wintypes.HWND(native_message.hWnd))
                self._forward_native_max_button_mouse_event(
                    QEvent.Type.MouseButtonPress,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.LeftButton,
                )
                # Use HWND capture so the same Qt button receives move/up even
                # if the pointer leaves the non-client maximize rectangle.
                # Never run DefWindowProc's own caption-button click loop.
                return True, 0

            if native_message.message == _WM_MOUSEMOVE and self._native_max_button_pressed:
                self._forward_native_max_button_mouse_event(
                    QEvent.Type.MouseMove,
                    Qt.MouseButton.NoButton,
                    Qt.MouseButton.LeftButton,
                )
                return True, 0

            if native_message.message in (_WM_LBUTTONUP, _WM_NCLBUTTONUP) and self._native_max_button_pressed:
                self._native_max_button_pressed = False
                self._forward_native_max_button_mouse_event(
                    QEvent.Type.MouseButtonRelease,
                    Qt.MouseButton.LeftButton,
                    Qt.MouseButton.NoButton,
                )
                user32 = self._native_user32 or ctypes.WinDLL("user32", use_last_error=True)
                user32.ReleaseCapture.argtypes = ()
                user32.ReleaseCapture.restype = wintypes.BOOL
                user32.ReleaseCapture()
                return True, 0

            if native_message.message == _WM_CAPTURECHANGED:
                # Qt's normal button release clears the tracked press before
                # releasing capture. If Windows reports capture loss while a
                # press is still active, recover only that one control.
                guard = getattr(self, "_home_island_mouse_guard", None)
                if guard is not None:
                    guard.native_capture_lost()
                if self._native_max_button_pressed:
                    self._native_max_button_pressed = False
                    if max_button is not None:
                        max_button.setDown(False)
                    self._set_native_max_button_hovered(False)
                return super().nativeEvent(event_type, message)

            if native_message.message == _WM_ENTERSIZEMOVE:
                self._native_move_loop_active = True
                # Cancel any delayed frame/DWM refresh queued before Windows
                # entered its modal sizing loop. It must not run between frames.
                frame_refresh_timer = getattr(
                    self, "_window_frame_refresh_timer", None
                )
                if frame_refresh_timer is not None:
                    frame_refresh_timer.stop()
                menu_bar = getattr(self, "menu_bar", None)
                if menu_bar is not None:
                    menu_bar.set_live_resize_active(True)
                proxy_page = getattr(self, "proxyWidget", None)
                if proxy_page is not None:
                    proxy_page.set_live_resize_active(True)
                return super().nativeEvent(event_type, message)
            if native_message.message == _WM_SIZING:
                # WM_SIZING is the authoritative per-edge/per-corner signal.
                # Track it separately from WM_ENTERSIZEMOVE, which also covers
                # ordinary title-bar moves. This prevents move-only geometry
                # constraints from fighting a top/left anchored resize.
                self._native_size_loop_active = True
                if not self._native_move_loop_active:
                    self._native_move_loop_active = True
                    frame_refresh_timer = getattr(
                        self, "_window_frame_refresh_timer", None
                    )
                    if frame_refresh_timer is not None:
                        frame_refresh_timer.stop()
                    menu_bar = getattr(self, "menu_bar", None)
                    if menu_bar is not None:
                        menu_bar.set_live_resize_active(True)
                    proxy_page = getattr(self, "proxyWidget", None)
                    if proxy_page is not None:
                        proxy_page.set_live_resize_active(True)
                return super().nativeEvent(event_type, message)
            if native_message.message == _WM_EXITSIZEMOVE:
                self._native_size_loop_active = False
                self._native_move_loop_active = False
                menu_bar = getattr(self, "menu_bar", None)
                if menu_bar is not None:
                    menu_bar.set_live_resize_active(False)
                proxy_page = getattr(self, "proxyWidget", None)
                if proxy_page is not None:
                    proxy_page.set_live_resize_active(False)
                # Any queued debounce from before the native loop is obsolete.
                # Apply the final frame state once after Windows completes sizing.
                frame_refresh_timer = getattr(
                    self, "_window_frame_refresh_timer", None
                )
                if frame_refresh_timer is not None:
                    frame_refresh_timer.stop()
                QTimer.singleShot(
                    0, lambda: self._apply_window_frame_border(force_native=True)
                )
                return super().nativeEvent(event_type, message)
            if (
                native_message.message == _WM_MOVING
                and not self._native_size_loop_active
            ):
                # WM_MOVING belongs to an actual window-drag operation. During
                # edge/corner resizing, never claim this message: Windows and
                # Qt must retain ownership of the moving RECT while WM_SIZING
                # supplies the active edge and resize geometry. Returning TRUE
                # without changing that RECT can make top/left anchored resizes
                # fight the native sizing loop and visibly shake child widgets.
                #
                # Keep the off-screen guard for ordinary window dragging only.
                # WM_SIZING owns all edge/corner resize geometry.
                user32 = self._native_user32
                if user32 is None:
                    return super().nativeEvent(event_type, message)
                moving_rect = ctypes.cast(
                    int(native_message.lParam),
                    ctypes.POINTER(wintypes.RECT),
                ).contents
                monitor_from_rect = user32.MonitorFromRect
                monitor_from_rect.argtypes = (
                    ctypes.POINTER(wintypes.RECT), wintypes.DWORD
                )
                monitor_from_rect.restype = wintypes.HANDLE
                monitor = monitor_from_rect(
                    ctypes.byref(moving_rect), 2  # MONITOR_DEFAULTTONEAREST
                )
                if monitor:
                    info = _MONITORINFO()
                    info.cbSize = ctypes.sizeof(info)
                    get_monitor_info = user32.GetMonitorInfoW
                    get_monitor_info.argtypes = (
                        wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)
                    )
                    get_monitor_info.restype = wintypes.BOOL
                    if get_monitor_info(monitor, ctypes.byref(info)):
                        work = info.rcWork
                        work_area = QRect(
                            work.left,
                            work.top,
                            work.right - work.left,
                            work.bottom - work.top,
                        )
                        width = moving_rect.right - moving_rect.left
                        height = moving_rect.bottom - moving_rect.top

                        dpi = 96
                        try:
                            get_dpi_for_monitor = ctypes.WinDLL("shcore").GetDpiForMonitor
                            get_dpi_for_monitor.argtypes = (
                                wintypes.HANDLE,
                                ctypes.c_int,
                                ctypes.POINTER(wintypes.UINT),
                                ctypes.POINTER(wintypes.UINT),
                            )
                            get_dpi_for_monitor.restype = ctypes.c_long
                            dpi_x = wintypes.UINT()
                            dpi_y = wintypes.UINT()
                            if get_dpi_for_monitor(
                                monitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
                            ) == 0 and dpi_x.value:
                                dpi = dpi_x.value
                        except (AttributeError, OSError, TypeError):
                            pass

                        scale = max(1.0, float(dpi) / 96.0)
                        logical_work_width = work_area.width() / scale
                        logical_work_height = work_area.height() / scale
                        visible_width = round(
                            min(120, max(88, int(logical_work_width // 12))) * scale
                        )
                        visible_titlebar = round(
                            min(40, max(28, int(logical_work_height // 12))) * scale
                        )
                        proposed = QRect(
                            moving_rect.left, moving_rect.top, width, height
                        )
                        constrained = _clamp_window_rect_to_work_area(
                            proposed,
                            work_area,
                            visible_width=visible_width,
                            visible_titlebar=visible_titlebar,
                        )
                        moving_rect.left = constrained.left()
                        moving_rect.top = constrained.top()
                        moving_rect.right = constrained.left() + width
                        moving_rect.bottom = constrained.top() + height
                        return True, 1
            if native_message.message == _WM_NCCALCSIZE:
                # Keep the custom Qt frame edge-to-edge while the native
                # thick-frame style supplies resize and Snap behavior.
                return True, 0
            if native_message.message == _WM_NCHITTEST:
                # WM_NCHITTEST lParam is a screen-space point. Use it with
                # GetWindowRect's screen-space rectangle for resize hit-testing;
                # do not mix MapWindowPoints output with Qt logical dimensions.
                screen_point = wintypes.POINT(
                    ctypes.c_short(native_message.lParam & 0xFFFF).value,
                    ctypes.c_short((native_message.lParam >> 16) & 0xFFFF).value,
                )

                resize_bounds_available = False
                if not self.isMaximized() and not self.isFullScreen():
                    get_window_rect = self._native_get_window_rect
                    if get_window_rect is not None:
                        native_rect = wintypes.RECT()
                        if get_window_rect(
                            wintypes.HWND(native_message.hWnd),
                            ctypes.byref(native_rect),
                        ):
                            resize_bounds_available = True
                            native_bounds = QRect(
                                native_rect.left,
                                native_rect.top,
                                native_rect.right - native_rect.left,
                                native_rect.bottom - native_rect.top,
                            )
                            resize_hit = _native_resize_hit_test(
                                QPoint(screen_point.x, screen_point.y),
                                native_bounds,
                                border=_native_resize_border(self._native_dpi_scale),
                            )
                            if resize_hit is not None:
                                self._set_native_max_button_hovered(False)
                                return True, resize_hit

                map_window_points = self._native_map_window_points
                if map_window_points is None:
                    return super().nativeEvent(event_type, message)

                # Keep a separate copy for title-bar controls. This mapping is
                # only for Qt child geometry; it is not reused for native sizing.
                client_point = wintypes.POINT(screen_point.x, screen_point.y)
                map_window_points(
                    wintypes.HWND(0),
                    wintypes.HWND(native_message.hWnd),
                    ctypes.byref(client_point),
                    1,
                )
                point = _native_point_to_logical(
                    QPoint(client_point.x, client_point.y), self._native_dpi_scale
                )

                # Fallback only if Win32 could not provide the native frame rect.
                if (
                    not resize_bounds_available
                    and not self.isMaximized()
                    and not self.isFullScreen()
                ):
                    resize_hit = _native_resize_hit_test(
                        point, QRect(0, 0, self.width(), self.height())
                    )
                    if resize_hit is not None:
                        self._set_native_max_button_hovered(False)
                        return True, resize_hit

                hit_test = None
                if hasattr(self, "title_bar"):
                    titlebar = self.title_bar
                    titlebar_rect = QRect(
                        titlebar.mapTo(self, QPoint(0, 0)), titlebar.size()
                    )
                    maximize = titlebar.btn_max
                    maximize_rect = QRect(
                        maximize.mapTo(self, QPoint(0, 0)), maximize.size()
                    )
                    other_button_rects = []
                    for button in (titlebar.btn_min, titlebar.btn_close):
                        other_button_rects.append(
                            QRect(button.mapTo(self, QPoint(0, 0)), button.size())
                        )

                    hit_test = _native_titlebar_hit_test(
                        point, titlebar_rect, maximize_rect, other_button_rects
                    )
                    self._set_native_max_button_hovered(hit_test == _HTMAXBUTTON)
                    # Native frame resize handles take priority around the outer
                    # edges; the remaining controls are handled by Qt. HTMAXBUTTON
                    # is still returned to Windows for its native Snap Layouts flyout.
                    if hit_test in (_HTMAXBUTTON, _HTCLIENT):
                        return True, hit_test

                # Blank title-bar space remains native caption space. Besides
                # dragging and double-click maximize, this allows Windows to
                # show its real system menu for Alt+Space and caption right-click.
                if hit_test is not None:
                    return True, hit_test
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Native title-bar hit testing failed.", exc_info=True)

        return super().nativeEvent(event_type, message)

    @staticmethod
    def _snapped_window_edges(window_geometry, available_geometry, tolerance: int = 6):
        """Return monitor edges touched by the current window rectangle."""
        tolerance = max(0, int(tolerance))
        edges = set()
        if abs(window_geometry.left() - available_geometry.left()) <= tolerance:
            edges.add("left")
        if abs(window_geometry.right() - available_geometry.right()) <= tolerance:
            edges.add("right")
        if abs(window_geometry.top() - available_geometry.top()) <= tolerance:
            edges.add("top")
        if abs(window_geometry.bottom() - available_geometry.bottom()) <= tolerance:
            edges.add("bottom")
        return edges

    def _native_window_square_edges(self):
        """Detect real Snap edges from the visible DWM frame, not the invisible resize gutter."""
        if not IS_WINDOWS:
            return None
        try:
            user32 = self._native_user32 or ctypes.WinDLL("user32", use_last_error=True)
            hwnd = int(self.winId())
            if not hwnd:
                return None

            native_rect = wintypes.RECT()
            get_window_rect = user32.GetWindowRect
            get_window_rect.argtypes = (
                wintypes.HWND, ctypes.POINTER(wintypes.RECT)
            )
            get_window_rect.restype = wintypes.BOOL
            if not get_window_rect(wintypes.HWND(hwnd), ctypes.byref(native_rect)):
                return None

            monitor_from_rect = user32.MonitorFromRect
            monitor_from_rect.argtypes = (
                ctypes.POINTER(wintypes.RECT), wintypes.DWORD
            )
            monitor_from_rect.restype = wintypes.HANDLE
            monitor = monitor_from_rect(
                ctypes.byref(native_rect), 2  # MONITOR_DEFAULTTONEAREST
            )
            if not monitor:
                return None

            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(info)
            get_monitor_info = user32.GetMonitorInfoW
            get_monitor_info.argtypes = (
                wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)
            )
            get_monitor_info.restype = wintypes.BOOL
            if not get_monitor_info(monitor, ctypes.byref(info)):
                return None

            work = info.rcWork
            scale = max(1.0, float(getattr(self, "_native_dpi_scale", 1.0)))
            fallback_tolerance = self._native_snap_edge_tolerance(scale)
            fallback_edges = set()
            if abs(native_rect.left - work.left) <= fallback_tolerance:
                fallback_edges.add("left")
            if abs(native_rect.right - work.right) <= fallback_tolerance:
                fallback_edges.add("right")
            if abs(native_rect.top - work.top) <= fallback_tolerance:
                fallback_edges.add("top")
            if abs(native_rect.bottom - work.bottom) <= fallback_tolerance:
                fallback_edges.add("bottom")

            # GetWindowRect includes the invisible resize frame. When DWM can
            # provide visible bounds, those are authoritative: do not union
            # them with the resize-gutter rectangle or a floating window parked
            # near a monitor edge can be mistaken for a snapped window.
            get_window_attribute = self._native_dwm_get_window_attribute
            if get_window_attribute is not None:
                try:
                    visible_rect = wintypes.RECT()
                    result = get_window_attribute(
                        ctypes.c_void_p(hwnd),
                        _DWMWA_EXTENDED_FRAME_BOUNDS,
                        ctypes.byref(visible_rect),
                        ctypes.sizeof(visible_rect),
                    )
                    if result == 0:
                        visible_tolerance = max(3, round(4 * scale))
                        visible_edges = set()
                        if abs(visible_rect.left - work.left) <= visible_tolerance:
                            visible_edges.add("left")
                        if abs(visible_rect.right - work.right) <= visible_tolerance:
                            visible_edges.add("right")
                        if abs(visible_rect.top - work.top) <= visible_tolerance:
                            visible_edges.add("top")
                        if abs(visible_rect.bottom - work.bottom) <= visible_tolerance:
                            visible_edges.add("bottom")
                        return visible_edges
                except (AttributeError, OSError, TypeError, ValueError, OverflowError):
                    logger.debug("Could not read the DWM visible frame bounds.", exc_info=True)

            return fallback_edges
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Could not read the native snapped window rectangle.", exc_info=True)
            return None

    @staticmethod
    def _window_frame_hard_edges(native_edges, logical_edges=()):
        """Prefer the DWM visible frame; use Qt geometry only as a native fallback."""
        detected_edges = (
            native_edges if native_edges is not None else logical_edges
        )
        valid_edges = set(detected_edges or ()) & {
            "left", "right", "top", "bottom"
        }
        # DWM's corner preference is per-window. Once a real edge contact
        # selects square native corners, expose that as a global frame policy.
        return (
            {"left", "right", "top", "bottom"}
            if valid_edges
            else set()
        )

    @staticmethod
    def _native_snap_edge_tolerance(dpi_scale: float) -> int:
        """Scale the invisible Win32 resize border used when matching work-area edges."""
        try:
            scale = max(1.0, float(dpi_scale))
        except (TypeError, ValueError):
            scale = 1.0
        return max(12, round(12 * scale))

    @staticmethod
    def _window_frame_visible_width(
        configured_width: int, *, full_screen: bool, maximized: bool = False
    ) -> int:
        """Hide the decorative frame in maximized/full-screen states without changing its saved setting."""
        if full_screen or maximized:
            return 0
        try:
            return max(0, min(8, int(configured_width)))
        except (TypeError, ValueError, OverflowError):
            return 1

    def _window_frame_square_edges(self):
        """Return a single square-corner mode for maximized, snapped, or full-screen windows."""
        if self.isMaximized() or self.isFullScreen():
            return self._window_frame_hard_edges({"maximized"})

        # GetWindowRect is the preferred Windows source, but it can miss some
        # Snap placements because its invisible resize frame and monitor work
        # area do not always line up. Always cross-check Qt's logical geometry;
        # an empty native result must not suppress a positive Qt edge match.
        native_edges = self._native_window_square_edges()
        if native_edges is not None:
            return self._window_frame_hard_edges(native_edges)

        # Only use Qt's logical geometry when the native DWM query could not
        # provide visible bounds. Never merge its estimate with DWM's answer.
        frame = self.frameGeometry()
        screen = self._screen_for_geometry(frame)
        logical_edges = set()
        if screen is not None:
            logical_edges = self._snapped_window_edges(
                frame, screen.availableGeometry(), tolerance=3
            )
        return self._window_frame_hard_edges(None, logical_edges)

    def _schedule_window_frame_border_refresh(self) -> None:
        """Coalesce snap-edge/DWM checks until interactive move/resize settles."""
        timer = getattr(self, "_window_frame_refresh_timer", None)
        if timer is not None:
            timer.start()

    @staticmethod
    def _create_window_frame_overlay(parent, *, is_windows=None):
        """Create a client-painted frame only for the custom-framed Windows shell."""
        if is_windows is None:
            is_windows = IS_WINDOWS
        if not is_windows:
            return None
        return WindowFrameOverlay(parent)

    def _apply_window_frame_border(self, *, force_native: bool = False) -> None:
        """Keep the Windows-only custom frame aligned with DWM's corner policy."""
        if not IS_WINDOWS:
            return
        overlay = getattr(self, "window_frame_overlay", None)
        if overlay is None:
            return
        try:
            configured_width = int(CONFIG.get("window_border_width", 1))
        except (TypeError, ValueError):
            configured_width = 1
        maximized = self.isMaximized()
        full_screen = self.isFullScreen()
        width = self._window_frame_visible_width(
            configured_width,
            full_screen=full_screen,
            maximized=maximized,
        )
        square_edges = self._window_frame_square_edges()
        # DWM's corner preference is available only on Windows 11. Calling it
        # on Windows 10 leaves the OS frame square, so the custom painter must
        # also be square instead of drawing a curved outline over hard edges.
        native_corner_mode = 1 if (maximized or full_screen or square_edges) else 2
        if IS_WINDOWS:
            if _supports_native_window_corners():
                previous_native_mode = getattr(
                    self, "_native_window_corner_mode", None
                )
                if force_native or native_corner_mode != previous_native_mode:
                    self._native_window_corner_mode = native_corner_mode
                    self._native_window_corners_applied = bool(
                        self._apply_native_window_corners(square_edges=square_edges)
                    )
            else:
                self._native_window_corner_mode = None
                self._native_window_corners_applied = False

        round_corners = not IS_WINDOWS or (
            bool(getattr(self, "_native_window_corners_applied", False))
            and native_corner_mode == 2
        )
        overlay.set_border(
            width,
            CONFIG.get("mode", "dark"),
            square_edges=square_edges,
            round_corners=round_corners,
        )

    def _sync_linux_client_surface_corners(self) -> None:
        """Round only the lower client corners in a normal decorated Linux window."""
        if not IS_LINUX:
            return
        surface = getattr(self, "main_widget", None)
        setter = getattr(surface, "set_corner_radius", None)
        if not callable(setter):
            return
        radius = (
            0.0
            if self.isMaximized() or self.isFullScreen()
            else NativeClientSurface.DEFAULT_CORNER_RADIUS
        )
        setter(radius)

    def _refresh_layout_after_restore(self):
        if self.isMinimized() or not hasattr(self, "stack"):
            return
        # Windows can restore a frameless QWidget tree before the central
        # layout has recomputed all child sizes. Activate layouts on the next
        # event-loop turn and request a fresh paint without changing the window size.
        for widget in (self.main_widget, self.stack, self.stack.currentWidget()):
            if widget is None:
                continue
            layout = widget.layout()
            if layout is not None:
                layout.activate()
            widget.updateGeometry()
            widget.update()
        self.main_layout.activate()
        self.update()
        self.repaint()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_tray_toggle_action()
        # The OS theme may have changed while TorProxy was hidden in the tray.
        self._ensure_visible_theme_pages()
        if IS_LINUX:
            self._sync_linux_client_surface_corners()
        if IS_WINDOWS:
            # Recheck in case Qt recreated the native HWND after a window-flag change.
            self._enable_native_snap_support()
            self._apply_window_frame_border(force_native=True)
            # Apply once more after the native HWND has completed its first show.
            QTimer.singleShot(
                0, lambda: self._apply_window_frame_border(force_native=True)
            )
        QTimer.singleShot(0, self._refresh_layout_after_restore)
        self._page_preloading_paused = False
        self._resume_deferred_page_loading()

    def hideEvent(self, event):
        self._pause_deferred_page_loading()
        super().hideEvent(event)
        self._sync_tray_toggle_action()

    def _pause_deferred_page_loading(self):
        """Pause background imports and construction while the window is unavailable."""
        self._page_preloading_paused = True
        for timer_name in (
            "_page_load_timer",
            "_page_build_timer",
            "_page_construct_timer",
            "_page_preload_start_timer",
        ):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()

        index = self._page_loading_index
        if index is None:
            return
        if self._page_loading_is_preload:
            self._page_states[index] = "unloaded"
            if index not in self._page_preload_queue:
                self._page_preload_queue.appendleft(index)
        else:
            self._page_states[index] = "queued"
            if index not in self._page_load_queue:
                self._page_load_queue.appendleft(index)
        self._page_loading_index = None
        self._page_loading_is_preload = False

    def changeEvent(self, event):
        super().changeEvent(event)
        if IS_WINDOWS and event.type() == QEvent.Type.ActivationChange:
            # DWM can refresh the non-client frame when activation changes.
            QTimer.singleShot(
                0, lambda: self._apply_window_frame_border(force_native=True)
            )
        if event.type() == QEvent.Type.WindowStateChange:
            if IS_LINUX:
                self._sync_linux_client_surface_corners()
                QTimer.singleShot(0, self._sync_linux_client_surface_corners)
            if IS_WINDOWS:
                # Keep the custom maximize/restore glyph in sync when Windows
                # maximizes the window through Snap, Win+Arrow or the taskbar.
                titlebar = getattr(self, "title_bar", None)
                if titlebar is not None:
                    titlebar._sync_maximize_button()
                self._apply_window_frame_border(force_native=True)
                # Window-state transitions can complete after the first notification.
                QTimer.singleShot(
                    0, lambda: self._apply_window_frame_border(force_native=True)
                )
            if self.isMinimized():
                self._pause_deferred_page_loading()
            else:
                self._page_preloading_paused = False
                self._resume_deferred_page_loading()
                QTimer.singleShot(0, self._refresh_layout_after_restore)

    def _apply_native_window_corners(self, *, square_edges=None):
        """Keep DWM's whole-window corner mode aligned with the custom frame."""
        # Keep native DWM metrics in logical pixels; do not multiply it by Qt's DPR.
        if not IS_WINDOWS or not self.isVisible():
            return False
        # DWMWA_WINDOW_CORNER_PREFERENCE was introduced with Windows 11.
        # Keep Windows 10 on its native square corner policy.
        if not _supports_native_window_corners():
            return False

        try:
            hwnd = int(self.winId())
            if not hwnd:
                return False
            dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
            set_window_attribute = dwmapi.DwmSetWindowAttribute
            set_window_attribute.argtypes = (
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.c_void_p,
                ctypes.c_uint,
            )
            set_window_attribute.restype = ctypes.c_long

            if square_edges is None:
                square_edges = self._window_frame_square_edges()
            # DWMWCP_DONOTROUND = 1; DWMWCP_ROUND = 2; DWMWCP_ROUNDSMALL = 3.
            # DWMWA_WINDOW_CORNER_PREFERENCE is whole-HWND, not per-corner.
            if self.isMaximized() or self.isFullScreen() or square_edges:
                native_preference = 1  # DWMWCP_DONOTROUND
            else:
                native_preference = 2  # DWMWCP_ROUND
            preference = ctypes.c_int(native_preference)
            result = set_window_attribute(
                ctypes.c_void_p(hwnd),
                _DWMWA_WINDOW_CORNER_PREFERENCE,
                ctypes.byref(preference),
                ctypes.sizeof(preference),
            )
            if result != 0:
                logger.debug(
                    "Windows DWM rounded-corner preference is unavailable (HRESULT 0x%08X).",
                    result & 0xFFFFFFFF,
                )
                return False

                # The custom overlay is the only visible border. Clear DWM's
            # independently painted border to avoid a second outline.
            border_none = ctypes.c_uint(_DWMWA_COLOR_NONE)
            border_result = set_window_attribute(
                ctypes.c_void_p(hwnd),
                _DWMWA_BORDER_COLOR,
                ctypes.byref(border_none),
                ctypes.sizeof(border_none),
            )
            if border_result != 0:
                logger.debug(
                    "Windows DWM border color is unavailable (HRESULT 0x%08X).",
                    border_result & 0xFFFFFFFF,
                )
            return True
        except (AttributeError, OSError, TypeError, ValueError):
            logger.debug("Could not apply the native Windows window frame.", exc_info=True)
            return False

    def _screen_for_geometry(self, geometry):
        center = geometry.center()
        screen = QGuiApplication.screenAt(center)
        if screen is not None:
            return screen
        screens = QGuiApplication.screens()
        if not screens:
            return None

        def distance_to_screen(candidate):
            area = candidate.availableGeometry()
            nearest_x = min(max(center.x(), area.left()), area.right())
            nearest_y = min(max(center.y(), area.top()), area.bottom())
            return (center.x() - nearest_x) ** 2 + (center.y() - nearest_y) ** 2

        return min(screens, key=distance_to_screen)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # WindowFrameOverlay tracks the central widget's geometry independently.
        # Defer snap-edge/DWM policy checks until the native interaction settles;
        # running them during live sizing can make the frame compete with Qt's
        # child-layout repaints, especially when the left edge also moves.
        if (
            getattr(self, "window_frame_overlay", None) is not None
            and not self._native_move_loop_active
            and not self._native_size_loop_active
        ):
            self._schedule_window_frame_border_refresh()

    def moveEvent(self, event):
        super().moveEvent(event)

        if IS_WINDOWS:
            # Windows owns interactive top-level movement through WM_MOVING and
            # interactive resizing through WM_SIZING. Never call QWidget.move()
            # from a Windows MoveEvent: left-edge resizing changes both X and
            # width, so a second position write here can fight the native RECT,
            # trigger another Move/Resize pair, and produce visible oscillation.
            # WM_EXITSIZEMOVE performs the single final frame-policy refresh.
            return

        if getattr(self, "window_frame_overlay", None) is not None:
            self._schedule_window_frame_border_refresh()
        if (
            self._constraining_move
            or self.isMinimized()
            or self.isMaximized()
            or self.isFullScreen()
        ):
            return
        screen = self._screen_for_geometry(self.frameGeometry())
        if screen is None:
            return
        area = screen.availableGeometry()
        visible_width = min(120, max(88, area.width() // 12))
        visible_titlebar = min(40, max(28, area.height() // 12))
        frame = self.frameGeometry()
        min_x = area.left() - frame.width() + visible_width
        max_x = area.right() - visible_width + 1
        min_y = area.top()
        max_y = area.bottom() - visible_titlebar + 1
        target_x = min(max(self.x(), min_x), max_x)
        target_y = min(max(self.y(), min_y), max_y)
        if target_x != self.x() or target_y != self.y():
            self._constraining_move = True
            try:
                self.move(target_x, target_y)
            finally:
                self._constraining_move = False

    def _sync_tray_toggle_action(self) -> str:
        """Set the tray command from the window's current, real visibility state."""
        source_text = tray_visibility_action_text(
            self.isVisible(),
            self.isMinimized(),
        )
        manager = get_language_manager()
        language = (
            manager.language
            if manager is not None
            else CONFIG.get("language", "en")
        )
        rendered = translate_text(source_text, language)

        action = getattr(self, "tray_toggle_action", None)
        if action is not None:
            # Preserve the English source so LanguageManager can switch back and
            # forth without treating the previous Persian rendering as its source.
            setattr(action, "_torproxy_i18n_source_text", source_text)
            setattr(action, "_torproxy_i18n_rendered_text", rendered)
            if action.text() != rendered:
                action.setText(rendered)

        button = getattr(self, "tray_toggle_button", None)
        if button is not None:
            set_localized_text(button, source_text)
        return source_text

    def _toggle_visibility(self):
        if self.isVisible() and not self.isMinimized():
            self.hide_to_tray()
            return
        self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        self._sync_tray_toggle_action()

    def hide_to_tray(self):
        """Hide the main window without stopping Tor or removing the tray icon."""
        self.hide()
        if hasattr(self, "tray_icon") and not self.tray_icon.isVisible():
            self.tray_icon.show()
        self._sync_tray_toggle_action()
        logger.debug("TorProxy window hidden to the system tray.")

    @contextmanager
    def shortcut_capture_scope(self):
        """Suspend every registered shortcut while a key-binding dialog listens.

        Global bindings are unregistered by HotkeyManager and the QActions
        attached to this main window are disabled temporarily. New navigation
        or application shortcuts can use these same registries without being
        triggered by keys being recorded in the capture dialog.
        """
        actions = [
            action for action in self.actions()
            if not action.shortcut().isEmpty()
        ]
        action_states = [(action, action.isEnabled()) for action in actions]
        manager = getattr(self, "hotkey_manager", None)
        suspended = False
        try:
            if manager is not None:
                manager.suspend()
                suspended = True
            for action, _was_enabled in action_states:
                action.setEnabled(False)
            yield
        finally:
            for action, was_enabled in action_states:
                action.setEnabled(was_enabled)
            if suspended:
                manager.resume()

    def _set_global_shortcut(self, shortcut):
        """Apply and persist a global shortcut as one transaction."""
        from torproxy.hotkeys import parse_hotkey

        normalized = parse_hotkey(shortcut).text
        previous = str(CONFIG["global_shortcut"])
        if normalized == previous:
            return normalized

        # Register first. Native Windows registration is synchronous for edits,
        # so a conflicting key combination can be rejected before config changes.
        self._ensure_hotkey_manager()
        self.hotkey_manager.update_shortcut("window_visibility", normalized)
        try:
            CONFIG["global_shortcut"] = normalized
        except Exception:
            try:
                self.hotkey_manager.update_shortcut("window_visibility", previous)
            except Exception:
                logger.exception("Failed to roll back the previous global shortcut.")
            raise

        shortcuts_page = getattr(self, "shortcutsWidget", None)
        if shortcuts_page is not None:
            shortcuts_page.update_global_shortcut(normalized)
        logger.info("Global show/hide shortcut changed to %s.", normalized)
        self.proxyWidget.logs_widget.update_log(
            "Global show/hide shortcut changed to {}.".format(normalized), level="success"
        )
        return normalized

    def _on_hotkey_error(self, message):
        """Surface native registration conflicts in Event Log and the tray."""
        logger.warning("Global shortcut issue: %s", message)
        try:
            self.proxyWidget.logs_widget.update_log(
                "Global shortcut: {}".format(message), level="warning"
            )
        except Exception:
            logger.debug("Could not append hotkey warning to Event Log.", exc_info=True)
        try:
            language = CONFIG.get("language", "en")
            self.tray_icon.showMessage(
                translate_text("Global shortcut", language),
                translate_text(message, language),
                QSystemTrayIcon.MessageIcon.Warning,
                4500,
            )
        except Exception:
            logger.debug("Could not show global-hotkey tray notification.", exc_info=True)

    def show_tray(self):
        self.hide()
        self._sync_tray_toggle_action()
        if hasattr(self, "tray_icon") and not self.tray_icon.isVisible():
            self.tray_icon.show()
    
    def _on_tray_activated(self, reason):
        if sys.platform.startswith("linux"):
            if reason in (
                QSystemTrayIcon.ActivationReason.Context,
                QSystemTrayIcon.ActivationReason.Trigger,
            ):
                # A context menu assigned to QSystemTrayIcon is normally opened
                # by the shell for Context. Trigger covers Ubuntu panels that
                # use a single left click for the application indicator menu.
                # Defer one event turn so we do not open a second copy if the
                # native tray host has already displayed it.
                QTimer.singleShot(0, self._ensure_native_tray_menu_visible)
            elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
                self._toggle_visibility()
            return

        if reason == QSystemTrayIcon.ActivationReason.Context:
            self._show_tray_context_menu()
        elif reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._toggle_visibility()

    def _tray_icon_anchor_rect(self) -> QRect:
        """Return the shell-reported tray icon geometry, with a pointer fallback."""
        geometry = self.tray_icon.geometry()
        if geometry.isValid() and not geometry.isEmpty():
            return QRect(geometry)
        pointer = QCursor.pos()
        return QRect(pointer.x(), pointer.y(), 1, 1)

    def _tray_menu_screen(self, anchor_rect: QRect):
        center = anchor_rect.center()
        return (
            QGuiApplication.screenAt(center)
            or QGuiApplication.screenAt(QCursor.pos())
            or QGuiApplication.primaryScreen()
        )

    def _ensure_native_tray_menu_visible(self) -> None:
        menu = getattr(self, "tray_native_menu", None)
        if menu is None or menu.isVisible():
            return
        self._show_native_tray_menu()

    def _show_native_tray_menu(self) -> None:
        """Show Linux's native tray menu using the actual icon geometry."""
        menu = getattr(self, "tray_native_menu", None)
        if menu is None:
            return
        self._sync_tray_toggle_action()
        self._sync_tray_menu_theme()
        menu.ensurePolished()
        menu.adjustSize()
        anchor_rect = self._tray_icon_anchor_rect()
        screen = self._tray_menu_screen(anchor_rect)
        if screen is None:
            position = QCursor.pos()
        else:
            position = tray_popup_position(
                anchor_rect,
                menu.sizeHint(),
                screen.availableGeometry(),
            )
        menu.popup(position)

    def show_window(self, reason):
        # Retain the old signal-handler name for integrations and tests.
        self._on_tray_activated(reason)

    def _set_tray_system_proxy_mode(self, mode):
        """Route manual tray actions through Home; automatic mode owns the OS setting."""
        if bool(CONFIG.get("system_proxy_auto", True)):
            self._sync_tray_system_proxy_actions()
            return
        combo = getattr(getattr(self, "proxyWidget", None), "system_proxy_mode", None)
        if combo is None:
            logger.warning("System proxy tray action is unavailable because the Home policy control is missing.")
            return

        index = combo.findData(mode)
        if index < 0:
            logger.warning("Unknown system proxy mode selected from the tray: %r", mode)
            self._sync_tray_system_proxy_actions()
            return

        if combo.currentIndex() == index:
            # Re-selecting the current tray option is also a useful explicit retry,
            # for example after Tor finishes connecting or an OS action previously failed.
            self.proxyWidget._on_system_proxy_mode_changed(index)
        else:
            # The currentIndexChanged signal invokes the authoritative existing handler.
            combo.setCurrentIndex(index)
        self._sync_tray_system_proxy_actions()

    def _sync_tray_system_proxy_actions(self, *_args):
        """Keep the right-aligned tray checkmark in sync with Home's policy."""
        rows = getattr(self, "tray_system_proxy_mode_rows", {})
        current_mode = CONFIG.get("system_proxy_mode", "unchanged")
        automatic = bool(CONFIG.get("system_proxy_auto", True))
        for mode, row in rows.items():
            # Keep the check column reserved so labels never shift on selection.
            row["button"].setEnabled(not automatic)
            action = self.tray_system_proxy_mode_actions.get(mode)
            if action is not None:
                action.setCheckable(True)
                action.setChecked(mode == current_mode)
                action.setEnabled(not automatic)
            check = row["check"]
            check.setText("✓" if mode == current_mode else "")
            check.setAccessibleName(
                "Selected system proxy policy" if mode == current_mode else ""
            )

    def _show_tray_context_menu(self):
        """Open the custom popup toward the nearest screen edge, not always upward."""
        if not hasattr(self, "tray_menu"):
            return
        self._sync_tray_toggle_action()
        self._sync_tray_menu_theme()
        self.tray_menu.ensurePolished()
        self.tray_menu.adjustSize()
        anchor_rect = self._tray_icon_anchor_rect()
        screen = self._tray_menu_screen(anchor_rect)
        if screen is None:
            position = anchor_rect.topLeft()
        else:
            position = tray_popup_position(
                anchor_rect,
                self.tray_menu.sizeHint(),
                screen.availableGeometry(),
            )
        self.tray_menu.move(position)
        self.tray_menu.show()
        self.tray_menu.raise_()
        self.tray_menu.activateWindow()
   
    def _createMenuBar(self):
        # Use regular buttons: their icons and labels render consistently on every
        # platform, unlike native menu items whose icon/text style is OS-dependent.
        menu_bar = TopMenuBar(self.main_widget)
        menu_layout = menu_bar.navigation_layout
        self.menu_bar = menu_bar
        self.main_layout.addWidget(menu_bar)

        actions = [
            ("Home", "Home", "Ctrl+H", "fa6s.house", self._show_home, self.stack.indexOf(self.proxyWidget)),
            (
                "Custom Tor",
                "Manage independent Tor services and profiles",
                "Ctrl+Alt+T",
                "fa6s.server",
                self._show_custom_tor,
                self.PAGE_CUSTOM_TOR,
            ),
            (
                "Developer Tor",
                "Host Onion Services with an isolated Tor runtime",
                "Ctrl+Alt+D",
                "fa6s.code",
                self._show_developer_tor,
                self.PAGE_DEVELOPER_TOR,
            ),
            ("Settings", "Settings", "Ctrl+S", "fa6s.gear", self._show_setting, self.PAGE_SETTINGS),
            (
                "Help",
                "Keyboard shortcuts",
                "F1",
                "fa6s.circle-question",
                self._show_help,
                self.PAGE_HELP,
            ),
        ]
        self.page_action_group = QActionGroup(self)
        self.page_action_group.setExclusive(True)
        self.page_actions = []
        self.page_icon_names = []
        self.page_nav_buttons = []
        self.page_nav_page_indices = []
        self.page_action_pages = []
        self.page_nav_group = QButtonGroup(self)
        self.page_nav_group.setExclusive(True)
        icon_color = "#eff1f4" if CONFIG["mode"] == "dark" else "#202832"

        for index, (label, tooltip, shortcut, icon_name, callback, page_index) in enumerate(actions):
            action = QAction(label, self)
            action.setIcon(qta.icon(icon_name, color=icon_color))
            action.setCheckable(True)
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.setToolTip("{} ({})".format(tooltip, shortcut))
            action.triggered.connect(callback)
            self.page_action_group.addAction(action)
            self.addAction(action)
            self.page_actions.append(action)
            self.page_icon_names.append(icon_name)
            self.page_action_pages.append(page_index)

            button = GlassNavigationButton(label, menu_bar)
            button.setObjectName("topNavButton")
            button.setIcon(qta.icon(icon_name, color=icon_color))
            button.setIconSize(QSize(17, 17))
            button.setCheckable(True)
            button.setToolTip("{} ({})".format(tooltip, shortcut))
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.clicked.connect(
                self._on_settings_navigation_clicked
                if label == "Settings" else callback
            )
            menu_layout.addWidget(button)
            self.page_nav_group.addButton(button, page_index)
            self.page_nav_buttons.append(button)
            self.page_nav_page_indices.append(page_index)
            if label == "Help":
                self.help_action = action
                self.help_nav_button = button

        # Preserve the host-rule keyboard shortcuts without taking up top-level
        # navigation space. Both shortcuts now open the corresponding Settings tab.
        self.block_hosts_shortcut_action = QAction("Blocked Hosts", self)
        self.block_hosts_shortcut_action.setShortcut("Ctrl+B")
        self.block_hosts_shortcut_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.block_hosts_shortcut_action.triggered.connect(self._show_block_host)
        self.addAction(self.block_hosts_shortcut_action)
        self.exclude_hosts_shortcut_action = QAction("Excluded Hosts", self)
        self.exclude_hosts_shortcut_action.setShortcut("Ctrl+E")
        self.exclude_hosts_shortcut_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.exclude_hosts_shortcut_action.triggered.connect(self._show_exclude_host)
        self.addAction(self.exclude_hosts_shortcut_action)

        self.updates_nav_button = UpdatesMenuButton(menu_bar)
        self.updates_nav_button.setObjectName("updatesNavButton")
        set_localized_text(self.updates_nav_button, "Updates")
        self._sync_updates_nav_icon()
        self.updates_nav_button.setIconSize(QSize(17, 17))
        self.updates_nav_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.updates_nav_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.updates_nav_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.updates_nav_button.setCheckable(True)
        self.updates_nav_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.updates_nav_button.setToolTip("Manage Tor bundles and the system tunnel")
        self.updates_menu = RoundedPopupMenu(self.updates_nav_button)
        self.updates_menu.setObjectName("updatesMenu")
        self.updates_menu.setMinimumWidth(268)
        self.updates_menu.setSeparatorsCollapsible(False)

        self.updates_menu_header = QWidget(self.updates_menu)
        self.updates_menu_header.setObjectName("updatesMenuHeader")
        updates_header_layout = QVBoxLayout(self.updates_menu_header)
        updates_header_layout.setContentsMargins(14, 10, 14, 8)
        updates_header_layout.setSpacing(2)
        updates_header_title = QLabel("UPDATES", self.updates_menu_header)
        updates_header_title.setObjectName("updatesMenuEyebrow")
        updates_header_subtitle = QLabel(
            "Manage software components", self.updates_menu_header
        )
        updates_header_subtitle.setObjectName("updatesMenuSubtitle")
        updates_header_layout.addWidget(updates_header_title)
        updates_header_layout.addWidget(updates_header_subtitle)
        self.updates_menu_header_action = QWidgetAction(self.updates_menu)
        self.updates_menu_header_action.setDefaultWidget(self.updates_menu_header)
        self.updates_menu.addAction(self.updates_menu_header_action)
        self.updates_menu.addSeparator()

        self.bundles_update_action = self.updates_menu.addAction(
            qta.icon("fa6s.boxes-stacked", color=icon_color), "Bundles"
        )
        self.bundles_update_action.setToolTip("Download and manage Tor Expert Bundles")
        self.bundles_update_action.triggered.connect(self._show_updater)
        self.bundles_update_action.setShortcut("Ctrl+U")
        self.bundles_update_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.addAction(self.bundles_update_action)
        self.tunnel_update_action = self.updates_menu.addAction(
            qta.icon("fa6s.network-wired", color=icon_color), "Tunnel"
        )
        self.tunnel_update_action.setToolTip("Install and manage the system tunnel engine")
        self.tunnel_update_action.triggered.connect(self._show_tunnel_page)
        self.updates_nav_button.setMenu(self.updates_menu)
        self.updates_menu.aboutToShow.connect(self._on_updates_menu_about_to_show)
        self.updates_menu.aboutToHide.connect(self._on_updates_menu_about_to_hide)
        menu_layout.addWidget(self.updates_nav_button)
        # Updates is a top-level dropdown between the two Tor tools and
        # Settings, not a trailing control after Help.
        menu_layout.removeWidget(self.updates_nav_button)
        menu_layout.insertWidget(3, self.updates_nav_button)

        self.exit_action = QAction("Exit", self)
        self.exit_action.setIcon(qta.icon("fa6s.right-from-bracket", color=icon_color))
        self.exit_action.setShortcut("Ctrl+Q")
        self.exit_action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.exit_action.setToolTip("Exit TorProxy")
        self.exit_action.triggered.connect(self.ask_close)
        self.addAction(self.exit_action)

        self.exit_nav_button = HoverIconButton(
            "Exit", "fa6s.right-from-bracket", icon_color, menu_bar
        )
        self.exit_nav_button.setObjectName("topNavExitButton")
        self.exit_nav_button.setIconSize(QSize(17, 17))
        self.exit_nav_button.setToolTip("Exit TorProxy (Ctrl+Q)")
        self.exit_nav_button.setAccessibleName("Exit TorProxy")
        self.exit_nav_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.exit_nav_button.clicked.connect(self.ask_close)

        self.global_state = TopStatusButton(menu_bar)
        self.global_state.setProperty("torState", "initializing")
        self.global_state.setToolTip("Open the Home Event Log when Tor reports a failure.")
        self.global_state.clicked.connect(self._open_event_log)
        self.global_state.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._notification_entries = []
        self.notifications_menu = RoundedPopupMenu(self)
        self.notifications_menu.setObjectName("notificationsMenu")
        self.notifications_menu.setMinimumWidth(344)
        self.notifications_menu.setSeparatorsCollapsible(False)
        self.notifications_menu.aboutToShow.connect(self._on_notifications_menu_about_to_show)
        self.notifications_menu.aboutToHide.connect(self._on_notifications_menu_about_to_hide)

        self.notifications_menu_header = QWidget(self.notifications_menu)
        self.notifications_menu_header.setObjectName("notificationsMenuHeader")
        notifications_header_layout = QHBoxLayout(self.notifications_menu_header)
        notifications_header_layout.setContentsMargins(14, 10, 12, 9)
        notifications_header_layout.setSpacing(8)
        notifications_heading_layout = QVBoxLayout()
        notifications_heading_layout.setContentsMargins(0, 0, 0, 0)
        notifications_heading_layout.setSpacing(1)
        notifications_title = QLabel("Notifications", self.notifications_menu_header)
        notifications_title.setObjectName("notificationsMenuTitle")
        notifications_subtitle = QLabel(
            "Recent activity", self.notifications_menu_header
        )
        notifications_subtitle.setObjectName("notificationsMenuSubtitle")
        notifications_heading_layout.addWidget(notifications_title)
        notifications_heading_layout.addWidget(notifications_subtitle)
        notifications_header_layout.addLayout(notifications_heading_layout)
        notifications_header_layout.addStretch(1)
        self.notification_count_label = QLabel("0", self.notifications_menu_header)
        self.notification_count_label.setObjectName("notificationCountBadge")
        self.notification_count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        notifications_header_layout.addWidget(self.notification_count_label)
        self.notification_clear_button = QToolButton(self.notifications_menu_header)
        self.notification_clear_button.setObjectName("notificationClearButton")
        self.notification_clear_button.setText("Clear all")
        self.notification_clear_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.notification_clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notification_clear_button.clicked.connect(self._clear_notifications)
        notifications_header_layout.addWidget(self.notification_clear_button)
        self.notifications_menu_header_action = QWidgetAction(self)
        self.notifications_menu_header_action.setDefaultWidget(
            self.notifications_menu_header
        )
        self.notifications_menu.addAction(self.notifications_menu_header_action)
        self.notifications_menu.addSeparator()
        self._notification_menu_actions = []
        self.notification_btn = TopNotificationButton(self)
        self.notification_btn.setObjectName("notificationButton")
        self.notification_btn.setToolTip("Notifications")
        self.notification_btn.setAccessibleName(translate_text("Notifications"))
        self.notification_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.notification_btn.setCheckable(True)
        self.notification_btn.clicked.connect(self._show_notifications)

        self.toggle_btn = _ReleaseSafeButton(self)
        self.toggle_btn.setObjectName("themeToggle")
        self.toggle_btn.setToolTip("Toggle light/dark appearance")
        self.toggle_btn.setFixedSize(34, 34)
        self.toggle_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toggle_btn.clicked.connect(self._toggle_theme)

        corner = GlassIsland(menu_bar)
        initial_panel_palette = desktop_palette(CONFIG.get("mode", "light"))
        corner.set_palette(
            initial_panel_palette.surface,
            initial_panel_palette.header,
            initial_panel_palette.border,
        )
        self.menu_corner_widget = corner
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(8, 5, 8, 5)
        corner_layout.setSpacing(7)
        corner_layout.addWidget(self.global_state, alignment=Qt.AlignmentFlag.AlignVCenter)
        corner_layout.addWidget(self.notification_btn)
        corner_layout.addWidget(self.toggle_btn)
        corner_layout.addWidget(self.exit_nav_button)

        menu_bar.set_corner(
            corner,
            exit_button=self.exit_nav_button,
            status_button=self.global_state,
            notification_button=self.notification_btn,
        )

        # A release outside the island may be delivered to another widget, not
        # to the pressed button. Observe Qt's application event stream so all
        # four controls return to their normal visual state in that case too.
        self._home_island_mouse_guard = _HomeIslandMouseReleaseGuard(self)
        self._home_island_mouse_guard.set_buttons((
            self.exit_nav_button,
            self.notification_btn,
            self.toggle_btn,
            self.global_state,
        ))
        self._home_island_mouse_guard.set_panel(corner)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._home_island_mouse_guard)

    def _check_for_celebration(self) -> None:
        """Show an active calendar event once per year, without touching Tor state."""
        today = date.today()
        event = active_celebration(today)
        if event is None:
            return
        seen_key = f"{event.key}:{today.year}"
        if seen_key in self._celebration_seen_keys:
            return
        if not claim_celebration_announcement(event.key, today.year):
            self._celebration_seen_keys.add(seen_key)
            return
        self._celebration_seen_keys.add(seen_key)
        try:
            previous = self._celebration_banner
            if previous is not None:
                previous.hide()
                previous.deleteLater()
            self._celebration_banner = CelebrationBanner(
                self.main_widget,
                event,
                language=str(CONFIG.get("language", "en") or "en"),
            )
            self._celebration_banner.show_for_event(
                event,
                language=str(CONFIG.get("language", "en") or "en"),
                animate=system_animations_enabled(),
            )
        except (RuntimeError, TypeError, ValueError):
            logger.exception("Could not display the %s celebration card.", event.key)

    def _show_notifications(self):
        """Open or dismiss the non-blocking notification menu explicitly."""
        if self.notifications_menu.isVisible():
            self.notifications_menu.hide()
            return
        self.notifications_menu.popup(
            self.notification_btn.mapToGlobal(self.notification_btn.rect().bottomLeft())
        )

    def _on_notifications_menu_about_to_show(self):
        """Keep the bell button selected only while its menu is visible."""
        self.notification_btn.setChecked(True)

    def _on_notifications_menu_about_to_hide(self):
        """Restore the bell button after the notification menu closes."""
        self.notification_btn.setChecked(False)

    def notify_user(self, title, message, level="info"):
        """Add a persistent, user-openable notification to the top-bar bell."""
        self._notification_entries.append({
            "title": str(title),
            "message": str(message),
            "level": "warning" if level == "warning" else "info",
        })
        self._notification_entries = self._notification_entries[-30:]
        count = len(self._notification_entries)
        self.notification_btn.setCount(count if count < 100 else "99+")
        set_localized_tooltip(self.notification_btn, "{}: {}".format(title, message))
        self._rebuild_notifications_menu()

    def _rebuild_notifications_menu(self, mode=None):
        """Refresh the notification popup while keeping its branded header intact."""
        menu = getattr(self, "notifications_menu", None)
        if menu is None:
            return

        for action in getattr(self, "_notification_menu_actions", []):
            menu.removeAction(action)
            action.deleteLater()
        self._notification_menu_actions = []

        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        muted, accent, warning = p.muted, p.accent, p.warning

        count = len(self._notification_entries)
        self.notification_count_label.setText(str(count if count < 100 else "99+"))
        set_localized_tooltip(self.notification_count_label, "{} stored notification{}".format(count, "" if count == 1 else "s"))
        self.notification_clear_button.setEnabled(count > 0)
        self.notification_clear_button.setVisible(count > 0)

        if not count:
            empty_action = menu.addAction(
                qta.icon("fa6s.inbox", color=muted), "You're all caught up"
            )
            empty_action.setEnabled(False)
            set_localized_tooltip(empty_action, "New TorProxy activity will appear here.")
            self._notification_menu_actions.append(empty_action)
            return

        for index, notice in enumerate(reversed(self._notification_entries)):
            is_warning = notice["level"] == "warning"
            icon = qta.icon(
                "fa6s.triangle-exclamation" if is_warning else "fa6s.circle-info",
                color=warning if is_warning else accent,
            )
            action = menu.addAction(icon, notice["title"])
            set_localized_tooltip(action, notice["message"])
            action.setStatusTip(notice["message"])
            action.triggered.connect(
                lambda _checked=False, t=notice["title"], m=notice["message"], lv=notice["level"]:
                    self._show_notice(t, m, lv)
            )
            self._notification_menu_actions.append(action)

            description_widget = QWidget(menu)
            description_widget.setObjectName("notificationDescriptionContainer")
            description_layout = QHBoxLayout(description_widget)
            description_layout.setContentsMargins(38, 0, 14, 8)
            description_layout.setSpacing(0)
            description_label = QLabel(description_widget)
            set_localized_text(description_label, notice["message"])
            description_label.setObjectName("notificationDescription")
            description_label.setWordWrap(True)
            description_label.setMinimumWidth(260)
            description_label.setMaximumWidth(304)
            description_layout.addWidget(description_label)
            description_action = QWidgetAction(self)
            description_action.setDefaultWidget(description_widget)
            menu.addAction(description_action)
            self._notification_menu_actions.append(description_action)

            if index < count - 1:
                separator = menu.addSeparator()
                self._notification_menu_actions.append(separator)

    def _show_notice(self, title, message, level):
        if level == "warning":
            QMessageBox.warning(self, title, message)
        else:
            QMessageBox.information(self, title, message)

    def _clear_notifications(self):
        self._notification_entries.clear()
        self.notification_btn.setCount(0)
        set_localized_tooltip(self.notification_btn, "No new notifications")
        self._rebuild_notifications_menu()

    def _on_updates_menu_about_to_show(self):
        """Point the dropdown chevron upward while the menu is visible."""
        self.updates_nav_button.setMenuIndicatorOpen(True)
        self._sync_updates_nav_icon()

    def _on_updates_menu_about_to_hide(self):
        """Restore the dropdown chevron after the menu closes."""
        self.updates_nav_button.setMenuIndicatorOpen(False)
        self._sync_updates_nav_icon()

    def _sync_updates_nav_icon(self, mode=None):
        """Make the Updates text, cloud icon, and dropdown chevron share one state."""
        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        selected = self.stack.currentWidget() in (
            getattr(self, "updater_window", None),
            getattr(self, "tunnel_window", None),
        )
        self.updates_nav_button.setChecked(selected)
        color = p.accent if selected else p.text
        self.updates_nav_button.setIcon(qta.icon("fa6s.cloud-arrow-down", color=color))
        self.updates_nav_button.setLabelColor(color)
        self.updates_nav_button.setMenuIndicatorColor(color)

    def _apply_shell_styles(self, mode=None):
        mode = mode or CONFIG["mode"]
        dark = mode == "dark"
        p = desktop_palette(mode)
        # Keep the one application-wide rounded tooltip bubble in sync with
        # live theme changes, including tips on lazily-created child windows.
        application = QApplication.instance()
        tooltip_controller = (
            getattr(application, "_torproxy_tooltip_controller", None)
            if application is not None else None
        )
        if tooltip_controller is not None:
            tooltip_controller.set_theme_mode(mode, visual_theme_key())
        # Native tooltip windows do not always inherit the main window's QSS.
        # Keep their explicit QPalette colors synchronized with the active theme.
        apply_tooltip_palette(mode, visual_theme_key())
        border, surface, menu_surface = p.border, p.canvas, p.header
        text, accent, hover = p.text, p.accent, p.hover

        def qss_rgba(color: str, alpha: int) -> str:
            red, green, blue, _ = QColor(color).getRgb()
            return f"rgba({red}, {green}, {blue}, {max(0, min(255, int(alpha)))})"

        # Use a true red for destructive and failed states in every theme;
        # the violet palette's shared danger token leans pink in dark mode.
        exit_red = "#D92D20" if not dark else "#F04438"
        ready_surface = qss_rgba(p.success, 28)
        starting_surface = qss_rgba(p.accent, 26)
        stopping_surface = qss_rgba(p.warning, 28)
        failed_surface = qss_rgba(exit_red, 28)
        notification_surface = qss_rgba(p.accent, 22)
        exit_surface = qss_rgba(exit_red, 24)

        island = getattr(self, "menu_corner_widget", None)
        if island is not None:
            island.set_palette(p.surface, p.header, p.border)
        for popup_menu in (
            getattr(self, "updates_menu", None),
            getattr(self, "notifications_menu", None),
        ):
            if popup_menu is not None:
                popup_menu.set_surface_colors(p.surface, p.border)

        def tinted(color: str, alpha: int) -> QColor:
            value = QColor(color)
            value.setAlpha(max(0, min(255, int(alpha))))
            return value

        glass_colors = (
            tinted(p.surface, 232),
            tinted(p.header, 224),
            tinted(p.hover, 232),
            tinted(p.selected, 242),
            tinted(p.pressed, 242),
            tinted(p.border, 176),
            tinted(p.accent, 228),
        )
        glass_buttons = list(getattr(self, "page_nav_buttons", ()))
        updates_button = getattr(self, "updates_nav_button", None)
        if updates_button is not None:
            glass_buttons.append(updates_button)
        for nav_button in glass_buttons:
            nav_button.setGlassPalette(*glass_colors)

        # Keep the application-wide QDarkStyle base unchanged at runtime.
        # Generic widget overrides are applied to the active page only; shell
        # styles are confined to the small chrome/menu subtrees. Setting a broad
        # stylesheet on QMainWindow here used to repolish every hidden page.
        shell_stylesheet_started = time.perf_counter()
        shell_stylesheet = f"""
            QWidget#topMenuBar {{ background-color: {menu_surface}; }}
            QWidget#topMenuNavigation {{ background-color: {menu_surface}; border: none; }}
            QFrame#menuBarCorner {{
                background: transparent;
                border: none;
                border-radius: 0;
            }}
            QWidget#topMenuBar {{ border: none; border-bottom: 1px solid {border}; }}
            QPushButton#topNavButton, QToolButton#updatesNavButton {{
                min-height: 32px; max-height: 32px;
                padding: 0 8px; margin: 0;
                color: {text};
                background: transparent;
                border: none;
                border-radius: 0;
                font-size: 9pt; font-weight: 600;
            }}
            QPushButton#topNavButton:checked, QToolButton#updatesNavButton:checked {{
                color: {accent}; font-weight: 700;
            }}
            QPushButton#topNavButton:disabled, QToolButton#updatesNavButton:disabled {{
                color: {p.disabled};
            }}
            /* Reserve a clear lane for the bottom-right dropdown chevron. */
            QToolButton#updatesNavButton {{ padding-left: 16px; padding-right: 30px; }}
            QToolButton#updatesNavButton::menu-indicator {{
                image: none;
                width: 12px;
                height: 12px;
                subcontrol-origin: padding;
                subcontrol-position: bottom right;
            }}
            QPushButton#topNavExitButton {{
                min-height: 32px; padding: 0 9px; margin: 0 1px;
                border: none; border-radius: 16px;
                color: {exit_red}; background: {exit_surface};
                font-size: 9pt; font-weight: 700;
            }}
            QWidget#menuBarCorner QPushButton#topNavExitButton {{
                border: none; border-radius: 16px; padding: 0 11px;
                color: {exit_red}; background: {exit_surface};
            }}
            QWidget#menuBarCorner QPushButton#topNavExitButton[compact="true"] {{
                min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
                border-radius: 17px; padding: 0;
            }}
            QPushButton#topNavExitButton:hover,
            QWidget#menuBarCorner QPushButton#topNavExitButton:hover,
            QPushButton#topNavExitButton:pressed,
            QWidget#menuBarCorner QPushButton#topNavExitButton:pressed {{
                color: #ffffff; background: {exit_red}; border: none;
            }}
            QPushButton#topNavExitButton:focus,
            QWidget#menuBarCorner QPushButton#topNavExitButton:focus {{
                background: {qss_rgba(accent, 48)};
                border: none;
            }}
            QWidget#menuBarCorner QLabel {{
                background: transparent; color: {text}; border: none; padding: 0 4px;
            }}
            QWidget#menuBarCorner QPushButton#globalState {{
                min-height: 28px;
                background: {p.field}; color: {p.muted};
                border: none; border-radius: 14px;
                padding: 0 11px; margin: 0;
                font-size: 9pt; font-weight: 700;
            }}
            QWidget#menuBarCorner QPushButton#globalState[compact="true"] {{
                min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
                border-radius: 17px; padding: 0;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="ready"] {{
                background: {ready_surface}; color: {p.success};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="bootstrapping"],
            QWidget#menuBarCorner QPushButton#globalState[torState="starting"] {{
                background: {starting_surface}; color: {p.accent};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="stopping"] {{
                background: {stopping_surface}; color: {p.warning};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="failed"] {{
                background: {failed_surface}; color: {exit_red};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="ready"]:hover {{
                background: {qss_rgba(p.success, 46)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="bootstrapping"]:hover,
            QWidget#menuBarCorner QPushButton#globalState[torState="starting"]:hover {{
                background: {qss_rgba(p.accent, 42)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="stopping"]:hover {{
                background: {qss_rgba(p.warning, 44)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[torState="failed"]:hover {{
                background: {qss_rgba(exit_red, 44)}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#globalState[keyboardFocus="true"] {{
                background: {p.selected};
                border: none;
            }}
            QWidget#menuBarCorner QPushButton,
            QWidget#menuBarCorner QToolButton {{
                background: transparent; color: {text}; border: none; border-radius: 17px;
            }}
            QWidget#menuBarCorner QPushButton:hover,
            QWidget#menuBarCorner QToolButton:hover {{ background: {hover}; }}
            QWidget#menuBarCorner QPushButton#notificationButton {{
                min-width: 46px; max-width: 46px; min-height: 34px; max-height: 34px;
                background: {notification_surface}; color: {accent};
                border: none; border-radius: 17px;
                padding: 0 7px; font-size: 9pt; font-weight: 750;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton[compact="true"] {{
                min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
                border-radius: 17px; padding: 0;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton::menu-indicator {{ image: none; width: 0; }}
            QWidget#menuBarCorner QPushButton#themeToggle {{
                min-width: 34px; max-width: 34px; min-height: 34px; max-height: 34px;
                background: {p.field}; color: {accent};
                border: none; border-radius: 17px;
                padding: 0;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton:hover,
            QWidget#menuBarCorner QPushButton#notificationButton:checked,
            QWidget#menuBarCorner QPushButton#themeToggle:hover {{
                background: {p.selected}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton:pressed,
            QWidget#menuBarCorner QPushButton#themeToggle:pressed {{
                background: {p.pressed}; border: none;
            }}
            QWidget#menuBarCorner QPushButton#notificationButton[keyboardFocus="true"],
            QWidget#menuBarCorner QPushButton#themeToggle[keyboardFocus="true"] {{
                border: none;
                background: {p.selected};
            }}
            QWidget#customTitleBar {{ background: {menu_surface}; border-bottom: 1px solid {border}; }}
            QLabel#windowTitle {{ color: {text}; font-size: 13px; font-weight: 700; }}
            QLabel#windowTitleActivity {{
                color: {p.muted}; font-size: 11px; font-weight: 550;
                padding-left: 9px; border-left: 1px solid {border};
            }}
            QWidget#titleBarWindowControls {{ background: transparent; border: none; }}
            QPushButton#titleBarButton, QPushButton#titleBarCloseButton {{
                min-width: 46px; max-width: 46px; min-height: 40px; max-height: 40px;
                background: transparent; border: none; border-radius: 0px;
                padding: 0px; margin: 0px;
            }}
            QPushButton#titleBarButton:hover {{ background: {hover}; }}
            QPushButton#titleBarButton:pressed {{ background: rgba(90, 105, 125, 0.24); }}
            QPushButton#titleBarCloseButton:hover {{ background: #c42b1c; }}
            QPushButton#titleBarCloseButton:pressed {{ background: #a61f16; }}
            QMenu {{ background: {menu_surface}; color: {text}; border: 1px solid {border}; padding: 5px; }}
            QMenu::item {{ padding: 7px 20px 7px 10px; border-radius: 5px; }}
            QMenu::item:selected {{ background: {hover}; }}
            QMenu#updatesMenu, QMenu#notificationsMenu {{
                background: {p.surface}; color: {text};
                border: 1px solid {border};
                border-radius: 11px;
                padding: 6px;
                margin: 0;
            }}
            QMenu#updatesMenu::item, QMenu#notificationsMenu::item {{
                color: {text};
                background: transparent;
                padding: 8px 15px 8px 36px;
                margin: 1px 3px;
                min-height: 22px;
                border-radius: 7px;
            }}
            QMenu#updatesMenu::item:selected, QMenu#notificationsMenu::item:selected {{
                color: {text};
                background: {p.selected};
            }}
            QMenu#updatesMenu::item:disabled, QMenu#notificationsMenu::item:disabled {{
                color: {"#94a2b5" if dark else "#7b8798"};
            }}
            QMenu#updatesMenu::separator, QMenu#notificationsMenu::separator {{
                height: 1px;
                background: {border};
                margin: 5px 11px;
            }}
            QWidget#updatesMenuHeader, QWidget#notificationsMenuHeader,
            QWidget#notificationDescriptionContainer {{
                background: transparent;
                border: none;
            }}
            /* Header copy should sit directly on the menu surface, never on its own tile. */
            QLabel#updatesMenuEyebrow, QLabel#updatesMenuSubtitle,
            QLabel#notificationsMenuTitle, QLabel#notificationsMenuSubtitle,
            QLabel#notificationDescription {{
                background: transparent;
                border: none;
            }}
            QLabel#updatesMenuEyebrow {{
                color: {"#94a2b5" if dark else "#7b8798"};
                font-size: 8pt;
                font-weight: 750;
                letter-spacing: 1px;
            }}
            QLabel#updatesMenuSubtitle, QLabel#notificationsMenuSubtitle {{
                color: {"#94a2b5" if dark else "#7b8798"};
                font-size: 8pt;
            }}
            QLabel#notificationsMenuTitle {{
                color: {text};
                font-size: 10pt;
                font-weight: 750;
            }}
            QLabel#notificationCountBadge {{
                color: {accent};
                background: {p.selected}; border: 1px solid {border};
                border-radius: 9px;
                min-width: 22px;
                min-height: 19px;
                padding: 1px 6px;
                font-size: 8pt;
                font-weight: 750;
            }}
            QToolButton#notificationClearButton {{
                color: {accent};
                background: transparent;
                border: none;
                border-radius: 6px;
                padding: 5px 7px;
                font-size: 8pt;
                font-weight: 650;
            }}
            QToolButton#notificationClearButton:hover {{
                background: {"#29384d" if dark else "#edf3fb"};
            }}
            QLabel#notificationDescription {{
                color: {"#94a2b5" if dark else "#7b8798"};
                background: transparent;
                font-size: 8pt;
                padding: 0;
            }}
        """
        scoped_shell_stylesheet = desktop_theme_overrides(mode) + shell_stylesheet
        for shell_widget in (
            getattr(self, "menu_bar", None),
            getattr(self, "title_bar", None),
            getattr(self, "updates_menu", None),
            getattr(self, "notifications_menu", None),
        ):
            if shell_widget is not None and shell_widget.styleSheet() != scoped_shell_stylesheet:
                shell_widget.setStyleSheet(scoped_shell_stylesheet)

        # The title bar and navigation bar are separate paint surfaces above
        # the page stack. Give them explicit local palettes as well as QSS so
        # they cannot reveal the startup theme through transparent QWidget
        # backgrounds when the app switches modes at runtime.
        _set_palette_surface(getattr(self, "title_bar", None), p, menu_surface)
        _set_palette_surface(getattr(self, "menu_bar", None), p, menu_surface)
        _set_palette_surface(
            getattr(getattr(self, "menu_bar", None), "navigation", None),
            p,
            menu_surface,
        )

        # Keep the top-level palette authoritative for every widget state.
        # QApplication's one-argument setColor(role, color) updates only the
        # Active group; QSS palette(window) on inactive/disabled widgets would
        # otherwise fall back to QDarkStyle's stale light/dark colors.
        base_palette = application.palette() if application is not None else self.palette()
        window_palette = _build_desktop_palette(base_palette, p)
        if application is not None:
            application.setPalette(window_palette)
        self.setPalette(window_palette)
        main_surface = getattr(self, "main_widget", None)
        if main_surface is not None:
            main_surface.setPalette(window_palette)
            # NativeClientSurface paints the shared opaque canvas first, then
            # clears only its antialiased lower-corner cutouts in paintEvent.
            main_surface.setAutoFillBackground(True)
            if IS_LINUX:
                self._sync_linux_client_surface_corners()
                main_surface.update()

        # The stacked page surface is the canvas behind transparent page
        # controls (including Home's status capsule). Give it the same complete
        # palette instead of updating only two roles on its previous palette.
        page_stack = getattr(self, "stack", None)
        if page_stack is not None:
            # Keep the stack transparent so the updated main_widget canvas
            # paints the gaps around page layouts. Do not replace the stack QSS
            # here: that would repolish every hidden destination on each switch.
            page_stack.setPalette(window_palette)
            page_stack.setAutoFillBackground(False)
            page_stack.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            page_stack.update()

        shell_stylesheet_ms = (time.perf_counter() - shell_stylesheet_started) * 1000.0
        if self.isVisible() and shell_stylesheet_ms >= 8.0:
            logger.info(
                "Theme shell styles updated in %.1f ms (menu/title/menu surfaces only).",
                shell_stylesheet_ms,
            )
        icon_color = text
        for index, (action, icon_name) in enumerate(zip(self.page_actions, self.page_icon_names)):
            color = p.accent if action.isChecked() else icon_color
            action.setIcon(qta.icon(icon_name, color=color))
            if index < len(self.page_nav_buttons):
                self.page_nav_buttons[index].setIcon(qta.icon(icon_name, color=color))
        self._sync_updates_nav_icon(mode)
        self.bundles_update_action.setIcon(qta.icon("fa6s.boxes-stacked", color=icon_color))
        self.tunnel_update_action.setIcon(qta.icon("fa6s.network-wired", color=icon_color))
        self.exit_action.setIcon(qta.icon("fa6s.right-from-bracket", color=icon_color))
        self.exit_nav_button.setThemeColors(
            normal_foreground=exit_red,
            normal_background=exit_surface,
            danger_color=exit_red,
            focus_background=qss_rgba(accent, 48),
        )
        self.toggle_btn.setIcon(qta.icon("fa6s.sun" if dark else "fa6s.moon", color=accent))
        self.notification_btn.setIcon(qta.icon("fa6s.bell", color=accent))
        self.notification_btn.setCount(
            len(self._notification_entries) if len(self._notification_entries) < 100 else "99+"
        )
        self.notification_btn.setIconSize(QSize(15, 15))
        self._rebuild_notifications_menu(mode)
        if IS_WINDOWS and hasattr(self, "title_bar"):
            self.title_bar.update_theme(icon_color)
        if IS_WINDOWS and self.isVisible():
            # Theme changes must use the same snap/rounding policy as the frame
            # overlay, not the retired border-color-only DWM call.
            self._apply_window_frame_border(force_native=True)

        menu_bar = getattr(self, "menu_bar", None)
        if menu_bar is not None:
            menu_bar.refresh_responsive_layout()

    def _open_event_log(self):
        self._show_home()
        proxy = getattr(self, "proxyWidget", None)
        if proxy is not None and (
            getattr(proxy, "failed", False)
            or getattr(getattr(proxy, "tor", None), "state", "") == "FAILED"
        ):
            if not getattr(proxy, "logs_open", False):
                proxy.show_logs()

    def _on_navigation_changed(self, row):
        # Compatibility hook for integrations which select a page by index.
        self._show_page(row)

    def _show_page(self, index):
        if 0 <= index < self.stack.count():
            if index != self.PAGE_SETTINGS:
                self._developer_unlock_sequence.reset()
            page = self._ensure_page_created(index)
            # Apply local page styling only after the lazy page exists and just
            # before it becomes visible. Subsequent visits reuse that instance.
            self._ensure_page_theme(page)
            self.stack.setCurrentIndex(index)
            if self.seasonal_effects_overlay.isVisible():
                self.seasonal_effects_overlay.raise_()
            if hasattr(self, "page_actions"):
                self.page_action_group.setExclusive(False)
                for action, page_index in zip(self.page_actions, self.page_action_pages):
                    action.setChecked(page_index == index)
                self.page_action_group.setExclusive(True)
                if hasattr(self, "updates_nav_button"):
                    updates_pages = {
                        self.PAGE_BUNDLES,
                        self.PAGE_SYSTEM_TUNNEL,
                    }
                    self.updates_nav_button.setChecked(index in updates_pages)
                    self._sync_updates_nav_icon()
            if hasattr(self, "page_nav_buttons"):
                p = desktop_palette(CONFIG["mode"])
                # Updates is a separate menu destination, not one of the regular
                # top-level pages. Temporarily disable exclusivity so the old
                # Home/Settings button can actually become unchecked.
                self.page_nav_group.setExclusive(False)
                try:
                    for page_index, button, icon_name in zip(
                        self.page_nav_page_indices, self.page_nav_buttons, self.page_icon_names
                    ):
                        selected = page_index == index
                        button.setChecked(selected)
                        button.setIcon(qta.icon(icon_name, color=p.accent if selected else p.text))
                finally:
                    self.page_nav_group.setExclusive(True)
            self._update_global_state()

    def _set_connection_icon_state(self, connected: bool, *, force: bool = False) -> None:
        """Keep tray and custom title-bar icons in sync with verified Tor readiness."""
        connected = bool(connected)
        if not force and getattr(self, "_connection_icon_connected", None) == connected:
            return
        self._connection_icon_connected = connected

        title_bar = getattr(self, "title_bar", None)
        if title_bar is not None:
            set_connected = getattr(title_bar, "set_connected", None)
            if callable(set_connected):
                set_connected(connected)

        extension = "ico" if IS_WINDOWS else "png"
        asset_name = "icon-connected" if connected else "icon"
        icon = QIcon(resource_path(f"assets/{asset_name}.{extension}"))
        # Keep the native taskbar/dock icon synchronized as well as the tray.
        self.setWindowIcon(icon)
        application = QApplication.instance()
        if application is not None:
            try:
                application.setWindowIcon(icon)
            except (TypeError, RuntimeError):
                # The application-level icon is cosmetic. A platform/plugin
                # rejection must not block tray/title-bar state synchronization.
                logger.debug("Could not update the application window icon.", exc_info=True)
        tray_icon = getattr(self, "tray_icon", None)
        if tray_icon is not None:
            tray_icon.setIcon(icon)

    def _refresh_global_state_button_text(self) -> None:
        """Keep the full localized caption; the chip elides only when painting."""
        button = getattr(self, "global_state", None)
        if button is None:
            return
        status = getattr(self, "_global_state_status", "")
        if not status:
            return
        # This button has a dedicated renderer because it combines dynamic
        # state, Persian translation, and width-based elision. Never run it
        # through set_localized_text: the generic Paint translator would restore
        # its unelided value and compete with this renderer.
        manager = get_language_manager()
        language = (
            manager.language
            if manager is not None
            else ("fa" if str(CONFIG.get("language", "en")).lower() == "fa" else "en")
        )
        button.set_status_language(language)
        source_text = status
        rendered_text = translate_text(source_text, language)
        accessible_name = translate_text("Tor status: {status}", language).format(status=rendered_text)
        if button.accessibleName() != accessible_name:
            button.setAccessibleName(accessible_name)
        if language == "fa":
            rendered_text = "\u2067" + rendered_text + "\u2069"
        if button.text() != rendered_text:
            button.setText(rendered_text)

    def _set_global_state_display(self, status: str, state_key: str) -> None:
        """Update the top-bar status chip and repolish it only when state changes."""
        button = getattr(self, "global_state", None)
        if button is None:
            return
        self._global_state_status = str(status)
        self._refresh_global_state_button_text()
        if getattr(self, "_global_state_key", None) != state_key:
            self._global_state_key = state_key
            button.setProperty("torState", state_key)
            button.style().unpolish(button)
            button.style().polish(button)
        button.set_status_state(state_key)
        button.update()

    def _update_global_state(self):
        proxy_widget = getattr(self, "proxyWidget", None)
        if proxy_widget is None:
            self._set_connection_icon_state(False)
            self._set_global_state_display(TopStatusButton.CAPTIONS["initializing"], "initializing")
            return
        self._sample_traffic_session()
        refresh_tunnel = getattr(proxy_widget, "_update_tunnel_hint", None)
        if callable(refresh_tunnel):
            refresh_tunnel()
        tor = getattr(proxy_widget, "tor", None)
        if tor is not None and not getattr(tor, "path_set", False):
            # The notification bell carries actionable setup warnings; keep the
            # persistent top-bar status short and visually unobtrusive.
            state_key = "stopped"
        elif getattr(proxy_widget, "failed", False) or getattr(tor, "state", "") == "FAILED":
            state_key = "failed"
        elif getattr(tor, "state", "") == "STOPPING" or getattr(proxy_widget, "_stopping", False):
            state_key = "stopping"
        elif getattr(tor, "state", "") == "STARTING":
            state_key = "starting"
        elif getattr(tor, "state", "") in {"BOOTSTRAPPING", "CONNECTING"}:
            state_key = "bootstrapping"
        elif getattr(proxy_widget, "connected", False):
            state_key = "ready"
        elif getattr(proxy_widget, "running", False):
            state_key = "bootstrapping"
        else:
            state_key = "stopped"
        self._set_connection_icon_state(state_key == "ready")
        status = TopStatusButton.CAPTIONS[state_key]
        self._set_global_state_display(status, state_key)
        last_error = str(getattr(tor, "last_error", None) or "").strip()
        setup_hint = (
            "No Tor bundle is configured. Open Bundles or review the notification bell. "
            if tor is not None and not getattr(tor, "path_set", False) else ""
        )
        status_explanation = (
            "State is derived from TorRunner lifecycle and bootstrap/control-port checks. "
            "A running local HTTP proxy alone is not shown as Tor-ready."
        )
        tooltip_source = " ".join(
            part for part in (status, last_error, setup_hint, status_explanation) if part
        )
        set_localized_tooltip(self.global_state, tooltip_source)

    def _prewarm_theme_stylesheets(self):
        """Compatibility hook: warm QSS strings without touching the widget tree."""
        _theme_stylesheet(CONFIG.get("mode", "dark"))
        _theme_stylesheet("light" if CONFIG.get("mode", "dark") == "dark" else "dark")

    @staticmethod
    def _strip_scoped_theme_overrides(page) -> None:
        """Remove the previous inherited theme layer before a page rebuilds its QSS."""
        previous = getattr(page, "_torproxy_scoped_theme_overrides", "")
        if not previous:
            return
        stylesheet = page.styleSheet()
        if stylesheet.startswith(previous):
            page.setStyleSheet(stylesheet[len(previous):].lstrip())
        page._torproxy_scoped_theme_overrides = ""

    @staticmethod
    def _apply_scoped_theme_overrides(page, mode: str) -> None:
        """Apply the live palette to one page and its scrolling surfaces only."""
        if page is None:
            return

        p = desktop_palette(mode)
        overrides = desktop_theme_overrides(mode)
        # Keep child controls palette-aware. The Home page owns a custom
        # translucent status capsule and paints its own canvas, so skip the
        # opaque root surface only for that page. Other feature pages retain
        # the explicit canvas which prevents QDarkStyle's startup color leaking.
        page_palette = _build_desktop_palette(page.palette(), p)
        page.setPalette(page_palette)
        if getattr(page, "connection_status_frame", None) is not None:
            scoped_overrides = overrides
        else:
            page.setProperty("torproxyThemeSurface", True)
            page.setBackgroundRole(QPalette.ColorRole.Window)
            page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            root_surface_rule = (
                '\nQWidget[torproxyThemeSurface="true"] '
                f'{{ background-color: {p.canvas}; color: {p.text}; }}'
            )
            scoped_overrides = overrides + root_surface_rule

        local_stylesheet = page.styleSheet()
        combined = scoped_overrides + (
            f"\n{local_stylesheet}" if local_stylesheet else ""
        )
        if page.styleSheet() != combined:
            page.setStyleSheet(combined)
        page._torproxy_scoped_theme_overrides = scoped_overrides

        # QScrollArea viewports are independent QWidget paint surfaces. A
        # transparent scroll area does not inherit its parent's background,
        # even when the page's own palette has already changed.
        viewport_rule = (
            'QWidget[torproxyThemeViewport="true"] '
            f'{{ background-color: {p.canvas}; }}'
        )
        for scroll_area in page.findChildren(QScrollArea):
            viewport = scroll_area.viewport()
            if viewport is None:
                continue
            viewport.setProperty("torproxyThemeViewport", True)
            viewport_palette = _build_desktop_palette(viewport.palette(), p)
            for group in (
                QPalette.ColorGroup.Active,
                QPalette.ColorGroup.Inactive,
                QPalette.ColorGroup.Disabled,
            ):
                viewport_palette.setColor(
                    group, QPalette.ColorRole.Window, QColor(p.canvas)
                )
                viewport_palette.setColor(
                    group, QPalette.ColorRole.Base, QColor(p.canvas)
                )
            viewport.setPalette(viewport_palette)
            viewport.setBackgroundRole(QPalette.ColorRole.Window)
            viewport.setAutoFillBackground(True)
            if viewport.styleSheet() != viewport_rule:
                viewport.setStyleSheet(viewport_rule)
            viewport.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def _ensure_page_theme(self, page, mode=None, *, force: bool = False):
        """Apply a page's local theme before display, optionally forcing a refresh."""
        if page is None:
            return False
        mode = mode or CONFIG.get("mode", "dark")
        signature = (mode, visual_theme_key())
        if not force and getattr(page, "_torproxy_theme_signature", None) == signature:
            return False

        # SettingWindow owns many lazy child pages and has its own active-only
        # styling pipeline. Do not put generic QSS on that root or it would
        # repolish every hidden Settings destination again.
        settings_manages_its_own_scope = callable(
            getattr(page, "_apply_active_settings_stylesheet", None)
        )
        if not settings_manages_its_own_scope:
            self._strip_scoped_theme_overrides(page)

        apply_theme = getattr(page, "_apply_local_styles", None)
        if not callable(apply_theme):
            apply_theme = getattr(page, "apply_theme", None)
        if callable(apply_theme):
            apply_theme(mode)

        if not settings_manages_its_own_scope:
            self._apply_scoped_theme_overrides(page, mode)
        page._torproxy_theme_signature = signature
        return True

    def _theme_pages(self):
        return (
            getattr(self, "proxyWidget", None),
            getattr(self, "updater_window", None),
            getattr(self, "tunnel_window", None),
            getattr(self, "settingWidget", None),
            getattr(self, "shortcutsWidget", None),
            getattr(self, "statisticsWidget", None),
            getattr(self, "customTorWidget", None),
            getattr(self, "developerTorWidget", None),
            getattr(self, "statusWidget", None),
        )

    def _ensure_visible_theme_pages(self, mode=None, *, force: bool = False):
        """Catch up visible pages, optionally bypassing their cached theme signature."""
        for page in self._theme_pages():
            if page is None or not page.isVisible():
                continue
            started = time.perf_counter()
            self._ensure_page_theme(page, mode, force=force)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            if elapsed_ms >= 8.0:
                name = page.objectName() or type(page).__name__
                logger.info("Theme page styling: %s took %.1f ms.", name, elapsed_ms)

    def _apply_local_theme_styles(self, mode, *, force: bool = False):
        """Apply shell, visible pages and open dialogs before the next paint."""
        self._apply_shell_styles(mode)
        self._ensure_visible_theme_pages(mode, force=force)
        self._apply_visible_dialog_themes(mode)
        if hasattr(self, "window_system_menu"):
            self._sync_window_system_menu_theme(mode)
        if hasattr(self, "tray_menu"):
            self._sync_tray_menu_theme(mode)


    def _apply_visible_dialog_themes(self, mode: str) -> None:
        """Update open modal windows that are outside the stacked page tree."""
        application = QApplication.instance()
        if application is None:
            return

        for widget in application.topLevelWidgets():
            if widget is self or not isinstance(widget, QDialog) or not widget.isVisible():
                continue
            self._strip_scoped_theme_overrides(widget)
            apply_theme = getattr(widget, "apply_theme", None)
            try:
                if callable(apply_theme):
                    apply_theme(mode)
                self._apply_scoped_theme_overrides(widget, mode)
            except RuntimeError:
                # A modal dialog may be closing while the OS appearance changes.
                continue
            except Exception:
                logger.exception(
                    "Could not apply the %s theme to open dialog %s.",
                    mode,
                    type(widget).__name__,
                )

    def _sync_tray_menu_theme(self, mode=None):
        """Apply the current app theme to the floating system-tray menu."""
        menu = getattr(self, "tray_menu", None)
        if menu is None:
            return

        p = desktop_palette(mode or CONFIG.get("mode", "dark"))
        surface, border, text, muted = p.surface, p.border, p.text, p.muted
        hover, divider, danger = p.hover, p.border, p.danger

        # The root surface is painted by TrayPopupFrame; styling its background
        # here would leave transparent pixels in the frameless native popup.
        menu.set_surface_colors(surface, border)
        menu.setStyleSheet(f"""
            QFrame#trayContextMenu {{
                background: transparent;
                color: {text};
                border: none;
                border-radius: 14px;
                padding: 0;
            }}
            QWidget#trayMenuSection, QWidget#trayPolicyRow {{
                background: transparent;
                border: none;
            }}
            QLabel#trayMenuSectionLabel, QLabel#trayPolicyCheck {{
                background: transparent;
                border: none;
            }}
            QLabel#trayMenuSectionLabel {{
                color: {muted};
                font-size: 8pt;
                font-weight: 700;
            }}
            QLabel#trayPolicyCheck {{
                color: {text};
                font-size: 13pt;
                font-weight: 800;
                padding: 0;
            }}
            QPushButton#trayPopupAction, QPushButton#trayPolicyButton {{
                color: {text};
                background: transparent;
                border: none;
                border-radius: 8px;
                text-align: left;
                padding: 6px 9px;
                margin: 0;
                min-height: 32px;
                font-size: 9pt;
            }}
            QPushButton#trayPopupAction:hover,
            QPushButton#trayPolicyButton:hover {{
                background: {hover};
            }}
            QPushButton#trayPopupAction:pressed,
            QPushButton#trayPolicyButton:pressed {{
                background: {hover};
            }}
            QFrame#trayMenuSeparator {{
                background: {divider};
                border: none;
                max-height: 1px;
            }}
        """)

        native_menu = getattr(self, "tray_native_menu", None)
        if native_menu is not None:
            native_menu.setStyleSheet(f"""
                QMenu#trayNativeContextMenu {{
                    background: {surface};
                    color: {text};
                    border: 1px solid {border};
                    border-radius: 10px;
                    padding: 6px;
                }}
                QMenu#trayNativeContextMenu::item {{
                    color: {text};
                    background: transparent;
                    padding: 7px 22px 7px 10px;
                    margin: 1px 3px;
                    min-height: 20px;
                    border-radius: 7px;
                }}
                QMenu#trayNativeContextMenu::item:selected {{
                    color: {text};
                    background: {hover};
                }}
                QMenu#trayNativeContextMenu::item:disabled {{
                    color: {muted};
                }}
                QMenu#trayNativeContextMenu::separator {{
                    height: 1px;
                    background: {divider};
                    margin: 4px 8px;
                }}
            """)

        icon_color = p.text
        hidden = self.isHidden() or self.isMinimized()
        self.tray_toggle_action.setIcon(
            qta.icon("fa6s.eye" if hidden else "fa6s.eye-slash", color=icon_color)
        )
        self.tray_toggle_button.setIcon(self.tray_toggle_action.icon())
        proxy_icons = {
            "set": "fa6s.link",
            "unchanged": "fa6s.circle-minus",
            "clear": "fa6s.link-slash",
        }
        proxy_icon_colors = {
            "set": p.success,
            "unchanged": p.muted,
            "clear": danger,
        }
        for proxy_mode, row in self.tray_system_proxy_mode_rows.items():
            icon_color = proxy_icon_colors[proxy_mode]
            row["button"].setIcon(
                qta.icon(proxy_icons[proxy_mode], color=icon_color)
            )
            row["check"].setStyleSheet(
                f"QLabel#trayPolicyCheck {{ color: {icon_color}; background: transparent; border: none; }}"
            )
        self.tray_exit_action.setIcon(
            qta.icon("fa6s.right-from-bracket", color=danger)
        )
        self.tray_exit_button.setIcon(self.tray_exit_action.icon())

    def _theme_reveal_origin(self):
        """Choose the pointer position as the reveal origin, with a safe fallback."""
        pointer = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(pointer):
            return pointer
        toggle = getattr(self, "toggle_btn", None)
        if toggle is not None:
            return toggle.mapTo(self, toggle.rect().center())
        return self.rect().center()

    def _cancel_theme_reveal(self):
        overlay = getattr(self, "_theme_reveal", None)
        self._theme_reveal = None
        if overlay is not None:
            overlay.cancel()

    def _finish_theme_reveal(self, overlay):
        if getattr(self, "_theme_reveal", None) is overlay:
            self._theme_reveal = None

    def _set_visual_theme(self, visual_theme):
        return self._set_theme(CONFIG.get("mode", "dark"), visual_theme=visual_theme)

    def _set_theme(self, mode, *, preference=None, visual_theme=None):
        if mode not in {"dark", "light"}:
            return False
        if preference is not None and preference not in {"system", "dark", "light"}:
            return False
        if visual_theme is not None and visual_theme not in VISUAL_THEMES:
            return False

        theme_started = time.perf_counter()
        app = QApplication.instance()
        transition_requested = (
            app is not None
            and self.isVisible()
            and self.width() > 0
            and self.height() > 0
            and (CONFIG.get("mode") != mode or visual_theme not in (None, visual_theme_key()))
        )
        motion_check_started = time.perf_counter()
        motion_allowed = system_animations_enabled() if transition_requested else False
        motion_preference_ms = (time.perf_counter() - motion_check_started) * 1000.0
        # Capturing and blending two full-window pixmaps is expensive on
        # high-resolution displays. Keep the animation on modest surfaces, but
        # switch to a responsive non-capture update for large windows.
        device_scale = max(1.0, float(self.devicePixelRatioF()))
        snapshot_pixels = int(self.width() * device_scale) * int(
            self.height() * device_scale
        )
        snapshot_budget = 2_500_000
        should_animate = (
            transition_requested
            and motion_allowed
            and snapshot_pixels <= snapshot_budget
        )
        if transition_requested and motion_allowed and snapshot_pixels > snapshot_budget:
            logger.info(
                "Skipping full-window theme cross-fade for a large surface "
                "(%dx%d logical, DPR %.2f, approximately %d pixels; budget %d).",
                self.width(),
                self.height(),
                device_scale,
                snapshot_pixels,
                snapshot_budget,
            )

        generation = getattr(self, "_theme_change_generation", 0) + 1
        self._theme_change_generation = generation
        snapshot_ms = 0.0
        if should_animate:
            self._cancel_theme_reveal()
            capture_started = time.perf_counter()
            old_snapshot = self.grab()
            snapshot_ms = (time.perf_counter() - capture_started) * 1000.0
            if not old_snapshot.isNull():
                # Keep the animated Connect artwork live above the frozen
                # snapshot while the shell and visible pages are rethemed.
                live_widgets = []
                proxy_widget = getattr(self, "proxyWidget", None)
                connect_button = getattr(proxy_widget, "connect_btn", None)
                if callable(getattr(connect_button, "paint_theme_transition", None)):
                    live_widgets.append(connect_button)
                overlay = ThemeCrossfade(
                    self,
                    old_snapshot,
                    duration_ms=300,
                    live_widgets=live_widgets,
                )
                overlay.setGeometry(self.rect())
                overlay.finished.connect(
                    lambda current=overlay: self._finish_theme_reveal(current)
                )
                self._theme_reveal = overlay
                overlay.show()
                overlay.raise_()
                # Present the opaque old frame before changing any live colors.
                overlay.repaint()
                preparation_started_ms = (time.perf_counter() - theme_started) * 1000.0
                QTimer.singleShot(
                    0,
                    lambda selected_mode=mode, selected_preference=preference,
                    selected_visual_theme=visual_theme, selected_generation=generation,
                    selected_start=theme_started, selected_motion_ms=motion_preference_ms,
                    selected_snapshot_ms=snapshot_ms:
                    self._apply_theme_change(
                        selected_mode,
                        preference=selected_preference,
                        visual_theme=selected_visual_theme,
                        generation=selected_generation,
                        theme_started=selected_start,
                        motion_preference_ms=selected_motion_ms,
                        snapshot_ms=selected_snapshot_ms,
                    ),
                )
                logger.info(
                    "Theme transition preparation to %s shown %.1f ms after click "
                    "(motion preference %.1f ms, snapshot %.1f ms).",
                    mode,
                    preparation_started_ms,
                    motion_preference_ms,
                    snapshot_ms,
                )
                return True

        self._cancel_theme_reveal()
        return self._apply_theme_change(
            mode,
            preference=preference,
            visual_theme=visual_theme,
            generation=generation,
            theme_started=theme_started,
            motion_preference_ms=motion_preference_ms,
            snapshot_ms=snapshot_ms,
        )

    def _apply_theme_change(
        self,
        mode,
        *,
        preference=None,
        visual_theme=None,
        generation=None,
        theme_started=None,
        motion_preference_ms=0.0,
        snapshot_ms=0.0,
    ):
        """Apply the theme after the transition overlay is already on screen."""
        if generation != getattr(self, "_theme_change_generation", generation):
            return False

        theme_started = theme_started or time.perf_counter()
        persist_started = time.perf_counter()
        try:
            updates = {}
            if CONFIG.get("mode") != mode:
                updates["mode"] = mode
            if preference is not None and CONFIG.get("theme_preference") != preference:
                updates["theme_preference"] = preference
            if visual_theme is not None and CONFIG.get("visual_theme") != visual_theme:
                updates["visual_theme"] = visual_theme
            if updates:
                CONFIG.update_many(updates)
        except (ValueError, OSError, KeyError):
            logger.exception("Could not persist the selected theme preference.")
            self._cancel_theme_reveal()
            return False
        persist_ms = (time.perf_counter() - persist_started) * 1000.0

        # The large QDarkStyle application stylesheet is intentionally not
        # replaced here. _apply_shell_styles installs the cached, compact color
        # overrides on this window only, avoiding a global widget repolish.
        if hasattr(self, "settingWidget"):
            sync_theme = getattr(self.settingWidget, "set_theme_mode", None)
            if callable(sync_theme):
                sync_theme(mode)

        local_started = time.perf_counter()
        signature = (mode, visual_theme_key())
        try:
            # Always refresh theme-dependent child surfaces. Config may already
            # have been updated by Settings or a platform callback before this
            # method runs; a matching signature must not skip the actual repaint.
            self._apply_local_theme_styles(mode, force=True)
        except Exception:
            self._cancel_theme_reveal()
            raise
        self._shell_theme_signature = signature

        def finish_theme_apply() -> None:
            if generation != getattr(self, "_theme_change_generation", None):
                return
            self._apply_window_frame_border()

            # All visible pages now use the same target palette. Capture that
            # complete state behind the still-opaque old frame, then blend the
            # two full-window images. This avoids background/input colors
            # appearing in separate visual waves as individual QSS rules land.
            overlay = getattr(self, "_theme_reveal", None)
            if overlay is not None:
                overlay.hide()
                new_snapshot = self.grab()
                if overlay.set_new_snapshot(new_snapshot):
                    overlay.show()
                    overlay.raise_()
                    overlay.start()
                    crossfade_started_ms = (
                        time.perf_counter() - theme_started
                    ) * 1000.0
                    logger.info(
                        "Theme cross-fade to %s started %.1f ms after click "
                        "(style preparation %.1f ms, motion preference %.1f ms, "
                        "old snapshot %.1f ms).",
                        mode,
                        crossfade_started_ms,
                        (time.perf_counter() - local_started) * 1000.0,
                        motion_preference_ms,
                        snapshot_ms,
                    )
                else:
                    self._cancel_theme_reveal()

            local_styles_ms = (time.perf_counter() - local_started) * 1000.0
            total_ms = (time.perf_counter() - theme_started) * 1000.0
            logger.info(
                "Theme styling for %s prepared in %.1f ms "
                "(motion preference %.1f, old snapshot %.1f, config %.1f, "
                "visible-page and shell styling %.1f).",
                mode,
                total_ms,
                motion_preference_ms,
                snapshot_ms,
                persist_ms,
                local_styles_ms,
            )

        finish_theme_apply()
        return True

    def _set_language(self, language):
        """Persist the UI language and refresh visible controls immediately."""
        if language not in {"en", "fa"}:
            return
        try:
            CONFIG["language"] = language
        except (ValueError, OSError, KeyError):
            logger.exception("Could not persist the selected language.")
            QMessageBox.warning(
                self, "Language", "Could not save the language preference."
            )
            settings = getattr(self, "settingWidget", None)
            if settings is not None and hasattr(settings, "_sync_language_controls"):
                settings._sync_language_controls()
            return

        set_application_language(language)
        celebration_banner = getattr(self, "_celebration_banner", None)
        if celebration_banner is not None:
            celebration_banner.set_language(language)
        self._refresh_activity_status()
        self._refresh_global_state_button_text()
        menu_bar = getattr(self, "menu_bar", None)
        if menu_bar is not None:
            menu_bar.refresh_responsive_layout()
        settings = getattr(self, "settingWidget", None)
        if settings is not None and hasattr(settings, "_sync_language_controls"):
            settings._sync_language_controls()

        # Keep the application shell and every other feature page LTR. Only
        # Settings and Help follow the selected language's reading direction.
        for page in (settings, getattr(self, "shortcutsWidget", None)):
            refresh_direction = getattr(page, "refresh_localized_geometry", None)
            if callable(refresh_direction):
                try:
                    refresh_direction()
                except RuntimeError:
                    logger.debug("Could not refresh a localized page direction.", exc_info=True)

    def _set_theme_preference(self, preference):
        """Apply and persist one of the three supported theme preferences."""
        if preference not in {"system", "light", "dark"}:
            return
        mode = (
            resolve_system_theme(QApplication.instance())
            if preference == "system"
            else preference
        )
        self._set_theme(mode, preference=preference)

    def _on_system_color_scheme_changed(self, _scheme=None):
        """Refresh the UI when the OS changes appearance while System is selected."""
        if CONFIG.get("theme_preference", "system") != "system":
            return
        mode = resolve_system_theme(QApplication.instance())
        if mode != CONFIG.get("mode"):
            self._set_theme(mode)

    def _toggle_theme(self):
        # The title-bar shortcut is an explicit override, not a temporary
        # departure from System mode that would be undone by the next OS event.
        mode = "light" if CONFIG["mode"] == "dark" else "dark"
        self._set_theme(mode, preference=mode)

    def _request_exit(self):
        """Coalesce menu and native Alt+F4 requests into one confirmed exit."""
        if (
            getattr(self, "_exit_request_pending", False)
            or getattr(self, "_exit_request_in_progress", False)
            or getattr(self, "_exit_authorized", False)
            or getattr(self, "_shutdown_in_progress", False)
            or getattr(self, "_shutdown_complete", False)
        ):
            return

        self._exit_request_pending = True
        QTimer.singleShot(0, self._dispatch_exit_request)

    def _dispatch_exit_request(self):
        """Run the potentially modal exit confirmation outside native message handling."""
        self._exit_request_pending = False
        if (
            getattr(self, "_exit_request_in_progress", False)
            or getattr(self, "_exit_authorized", False)
            or getattr(self, "_shutdown_in_progress", False)
            or getattr(self, "_shutdown_complete", False)
        ):
            return

        self._exit_request_in_progress = True
        try:
            self.ask_close()
        finally:
            self._exit_request_in_progress = False

    def ask_close(self):
        """Perform a deliberate application exit from either Exit command."""
        if bool(CONFIG["confirm_exit"]):
            dialog = ExitConfirmDialog(self if self.isVisible() else None)
            dialog.exec()
            if dialog.dont_ask_checkbox.isChecked():
                try:
                    CONFIG["confirm_exit"] = False
                except (ValueError, OSError, KeyError):
                    logger.exception("Could not persist the do-not-ask-again preference.")
                if hasattr(self, "settingWidget"):
                    checkbox = getattr(self.settingWidget, "chk_confirm_exit", None)
                    if checkbox is not None:
                        checkbox.blockSignals(True)
                        checkbox.setChecked(bool(CONFIG["confirm_exit"]))
                        checkbox.blockSignals(False)
            if dialog.choice != QMessageBox.Yes:
                return
        self._exit_authorized = True
        self.close()
            
    
    def _show_help(self):
        self._show_page(self.PAGE_HELP)

    def _show_statistics(self):
        self._show_page(self.PAGE_STATISTICS)

    def _show_custom_tor(self):
        self._show_page(self.PAGE_CUSTOM_TOR)

    def _show_developer_tor(self):
        self._show_page(self.PAGE_DEVELOPER_TOR)

    def _show_status_page(self):
        self._show_page(self.PAGE_STATUS)

    def _show_home(self):
        self._show_page(self.PAGE_HOME)

    def _show_settings_subpage(
        self, page_index: int, focus_widget_name: str | None = None
    ) -> None:
        """Open a Settings subsection safely, including while its page is loading."""
        self._pending_settings_navigation = (
            int(page_index),
            str(focus_widget_name) if focus_widget_name else None,
        )
        self._show_page(self.PAGE_SETTINGS)
        self._apply_pending_settings_navigation()

    def _apply_pending_settings_navigation(self) -> bool:
        pending = self._pending_settings_navigation
        settings_page = getattr(self, "settingWidget", None)
        if pending is None or settings_page is None:
            return False

        page_index, focus_widget_name = pending
        select_page = getattr(settings_page, "_set_settings_page", None)
        if not callable(select_page):
            return False
        select_page(page_index)

        if focus_widget_name:
            target = getattr(settings_page, focus_widget_name, None)
            if target is not None:
                QTimer.singleShot(
                    0,
                    lambda widget=target: (
                        widget.setFocus(Qt.FocusReason.OtherFocusReason)
                        if widget is not None and widget.isVisible() and widget.isEnabled()
                        else None
                    ),
                )
        self._pending_settings_navigation = None
        return True

    def _on_settings_navigation_clicked(self, _checked: bool = False) -> None:
        """Count direct clicks on the top Settings button only while Settings is active."""
        if self.stack.currentIndex() != self.PAGE_SETTINGS:
            self._developer_unlock_sequence.reset()
            self._show_setting()
            return

        if self._developer_unlock_sequence.register_click():
            settings_page = getattr(self, "settingWidget", None)
            open_developer = getattr(settings_page, "_show_developer_settings", None)
            if callable(open_developer):
                open_developer()

    def _set_seasonal_effect_settings(self, event_key: str, enabled: bool) -> bool:
        """Persist the chosen app-wide seasonal treatment and apply it immediately."""
        selected = str(event_key or "auto")
        try:
            CONFIG.update_many({
                "seasonal_effect_event": selected,
                "seasonal_effects_enabled": bool(enabled),
            })
        except (OSError, ValueError, KeyError) as exc:
            logger.exception("Could not save the app-wide seasonal appearance.")
            QMessageBox.warning(
                self,
                "Seasonal appearance",
                f"Could not save the selected appearance: {exc}",
            )
            return False

        self._refresh_automatic_seasonal_event()
        return True

    def _refresh_automatic_seasonal_event(self) -> None:
        """Resolve the saved override or the real calendar event for the whole app."""
        if not bool(CONFIG.get("seasonal_effects_enabled", True)):
            self.seasonal_effects_overlay.set_event(None)
            return

        selected = str(CONFIG.get("seasonal_effect_event", "auto") or "auto")
        if selected == "auto":
            event = active_celebration()
        else:
            event = next((item for item in EVENTS if item.key == selected), None)
            if event is None:
                logger.warning("Unknown saved seasonal event %r; falling back to calendar.", selected)
                event = active_celebration()
        self.seasonal_effects_overlay.set_event(event)

    def _show_setting(self):
        self._developer_unlock_sequence.reset()
        self._show_page(self.PAGE_SETTINGS)

    def _show_block_host(self):
        self._show_setting()
        self.settingWidget.show_blocked_hosts()

    def _show_exclude_host(self):
        self._show_setting()
        self.settingWidget.show_excluded_hosts()

    def _show_updater(self):
        self._show_page(self.PAGE_BUNDLES)

    def _show_tunnel_page(self):
        self._show_page(self.PAGE_SYSTEM_TUNNEL)

    def _notify(self, title, message):
        language = CONFIG.get("language", "en")
        self.tray_icon.showMessage(
            translate_text(title, language),
            translate_text(message, language),
            QSystemTrayIcon.Information,
            2000,
        )

    def _begin_installer_shutdown(self) -> None:
        """Run the same verified asynchronous shutdown path used by tray Exit."""
        if (
            getattr(self, "_shutdown_in_progress", False)
            or getattr(self, "_shutdown_complete", False)
        ):
            return
        self._exit_authorized = True
        self.close()

    def closeEvent(self, event):
        # Ordinary window closes only hide to the tray. Explicit Exit performs
        # cleanup asynchronously, then closes again when the worker completes.
        if not getattr(self, "_exit_authorized", False):
            event.ignore()
            self.hide_to_tray()
            return

        if getattr(self, "_shutdown_complete", False):
            event.accept()
            return

        event.ignore()
        if self._shutdown_in_progress:
            return

        self._shutdown_in_progress = True
        self._closing = True
        updater_page = getattr(self, "updater_window", None)
        cancel_bundle_lookups = getattr(
            updater_page, "cancel_background_operations", None
        )
        if callable(cancel_bundle_lookups):
            try:
                cancel_bundle_lookups()
            except RuntimeError:
                logger.debug("Bundle discovery was already closing with the Updates page.")
        self._pause_deferred_page_loading()
        if hasattr(self, "_state_timer"):
            self._state_timer.stop()
        hotkey_manager = getattr(self, "hotkey_manager", None)
        if hotkey_manager is not None:
            hotkey_manager.stop()
        try:
            self.tray_icon.hide()
        except Exception:
            pass

        if not self.proxyWidget._request_stop_services(final_status="APPLICATION EXIT"):
            self._on_proxy_shutdown_complete(
                False,
                "Application exit could not start asynchronous cleanup. "
                "Resolve the active tunnel operation and try again.",
            )

    def _on_proxy_shutdown_complete(self, success: bool, error: str = "") -> None:
        """Finish or roll back an explicit asynchronous application shutdown."""
        self._shutdown_in_progress = False
        if success:
            self._shutdown_complete = True
            self._exit_authorized = True
            self.close()
            app = QApplication.instance()
            if app is not None:
                app.quit()
            return

        self._closing = False
        self._exit_authorized = False
        self._shutdown_complete = False
        updater_page = getattr(self, "updater_window", None)
        resume_bundle_lookups = getattr(
            updater_page, "resume_background_operations", None
        )
        if callable(resume_bundle_lookups):
            resume_bundle_lookups()
        # The exit worker may have stopped Developer Tor successfully before
        # another child (for example the system tunnel) failed. Re-open the
        # Developer Tor lifecycle when the application exit is rolled back.
        onion_manager = getattr(self.proxyWidget, "onion_hosting_manager", None)
        resume_runtime = getattr(onion_manager, "resume_after_cancelled_shutdown", None)
        if callable(resume_runtime):
            try:
                resume_runtime()
            except Exception:
                logger.exception("Could not resume Developer Tor after the application exit was cancelled.")
        try:
            self.tray_icon.show()
        except Exception:
            pass
        if hasattr(self, "_state_timer"):
            self._state_timer.start()
        self._start_hotkey_manager_async()
        QMessageBox.warning(
            self,
            "Could not exit TorProxy",
            str(error or "Cleanup failed; the app remains open for network-state inspection."),
        )
