"""Guard startup-latency optimizations against regressions."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _proxy_window_constructor(source: str) -> str:
    class_start = source.index("class ProxyWindow(QWidget)")
    constructor_start = source.index("    def __init__", class_start)
    next_method = source.index("\n    def ", constructor_start + len("    def __init__"))
    return source[constructor_start:next_method]


def test_linux_bootstrap_starts_python_before_loading_qt_runtime():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    linux = source[source.index("bool reapChildWithin"):]
    assert "fork()" in linux
    assert "TORPROXY_LAUNCHER_STATUS_FILE" in linux
    assert "TORPROXY_LAUNCHER_PID" in linux
    assert linux.index("fork()") < linux.index("execv(gui.c_str()")


def test_linux_qt_launcher_attaches_to_child_without_artificial_delay():
    source = (ROOT / "launcher" / "src" / "main.cpp").read_text(encoding="utf-8")
    assert "pollPrestartedProcess()" in source
    assert "waitpid(child" in source
    assert "QTimer::singleShot(80" not in source
    assert "controller.start();" in source


def test_splash_caches_static_background_and_uses_lower_cpu_animation():
    header = (ROOT / "launcher" / "src" / "splash_window.h").read_text(encoding="utf-8")
    source = (ROOT / "launcher" / "src" / "splash_window.cpp").read_text(encoding="utf-8")
    assert "m_backgroundCache" in header
    assert "rebuildBackgroundCache()" in source
    assert "setInterval(50)" in source


def test_windows_launcher_enters_message_loop_while_splash_assets_load_in_worker():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    win_main = source[source.index("int WINAPI wWinMain"):source.rfind("#else\n#include <cerrno")]
    assert win_main.index("createWindow(state, instance)") < win_main.index("startApp(state)")
    assert win_main.index("startApp(state)") < win_main.index("std::thread assetsThread")
    assert win_main.index("std::thread assetsThread") < win_main.index("MSG msg{};")
    assert "PostMessageW(splashWindow, kSplashAssetsReady" in win_main
    assert "case kSplashAssetsReady:" in source
    normal_start = win_main[win_main.index("startApp(state)") :]
    assert "resolveConfiguredDarkTheme()" not in normal_start
    assert "resolveConfiguredVisualTheme()" not in normal_start
    assert "resolveConfiguredLanguage()" not in normal_start
    assert "loadSplashLogo(state)" not in normal_start



def test_windows_native_splash_caches_static_artwork_and_uses_low_cpu_animation():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    assert "std::unique_ptr<Gdiplus::Bitmap> staticFrame" in source
    assert "paintStaticFrame(" in source
    assert "paintDynamicFrame(" in source
    assert "PixelFormat32bppPARGB" in source
    assert "graphics.DrawImage(" in source
    assert "SetTimer(hwnd, kTimer, 100, nullptr)" in source


def test_windows_launcher_releases_cached_gdi_frame_before_renderer_shutdown():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    win_main = source[source.index("int WINAPI wWinMain"):source.rfind("#else\n#include <cerrno>")]
    assert win_main.count("state.staticFrame.reset();") == 3
    assert win_main.count("state.logo.reset();") == 3
    for marker in ("state.staticFrame.reset();",):
        position = 0
        while True:
            position = win_main.find(marker, position)
            if position < 0:
                break
            shutdown = win_main.find("Gdiplus::GdiplusShutdown", position)
            assert shutdown > position
            position += len(marker)


def test_windows_native_theme_frame_is_rendered_before_it_reaches_the_message_thread():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    loader = source[source.index("SplashAssets loadSplashAssets(") : source.index("std::wstring logTail(")]
    message = source[source.index("case kSplashAssetsReady:") : source.index("case WM_CREATE:")]
    assert "paintStaticFrame(imageLoader, frameGraphics)" in loader
    assert "assets.staticFrame = std::move(frame)" in loader
    assert "s->staticFrame = std::move(assets->staticFrame)" in message
    assert "s->staticFrameDirty = !s->staticFrame" in message
    monitor = source[source.index("void updateMonitorLayout(") : source.index("LRESULT CALLBACK windowProc")]
    assert "s.staticFrameDirty = true" not in monitor


def test_core_startup_has_a_dedicated_worker_and_phase_watchdog():
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    assert "self._core_startup_pool = QThreadPool(self)" in proxy
    assert "self._core_startup_pool.setMaxThreadCount(1)" in proxy
    assert "self._core_startup_pool.start(worker)" in proxy
    assert "self._core_startup_progress = CoreStartupProgress()" in proxy
    assert "self._core_startup_progress = CoreStartupProgress(self)" not in proxy
    assert "self._core_preparation_watchdog.setInterval(1000)" in proxy
    assert "idle_seconds >= 20.0" in proxy
    for stage in (
        "Loading host rules",
        "Checking listener ports",
        "Inspecting the Tor installation",
        "Checking the previous system-proxy state",
        "Initializing the system-tunnel manager",
    ):
        assert f'changed.emit("{stage}")' in proxy


def test_core_startup_phase_stays_out_of_connection_pill_and_remains_in_logs_and_tooltips():
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    runtime = proxy[
        proxy.index("def _start_runtime_controller_import_async"):
        proxy.index("def _on_runtime_controller_modules_loaded")
    ]
    preparation = proxy[
        proxy.index("def _start_core_preparation_async"):
        proxy.index("def _on_core_preparation_progress")
    ]
    progress = proxy[
        proxy.index("def _on_core_preparation_progress"):
        proxy.index("def _update_core_preparation_tooltip")
    ]
    finished = proxy[
        proxy.index("def _on_core_preparation_finished"):
        proxy.index("def _on_core_preparation_failed")
    ]
    failed = proxy[
        proxy.index("def _on_core_preparation_failed"):
        proxy.index("def _on_optional_home_info_finished")
    ]
    watchdog = proxy[
        proxy.index("def _tick_core_preparation_watchdog"):
        proxy.index("def _stop_core_preparation_watchdog")
    ]

    assert '"Loading Tor and proxy components…", level="info' in runtime
    assert 'self.set_btn_status_style("disconnected")' in runtime
    assert 'self._set_home_status_text("NOT CONNECTED")' in preparation
    assert 'set_localized_text(self.btn_status, "PREPARING CORE SERVICES")' not in preparation
    assert 'self.set_btn_status_style("connecting")' not in preparation
    assert 'self.logs_widget.update_log(stage, level="info")' in progress
    assert 'self._set_titlebar_activity("startup.core", stage, 55)' in progress
    assert "self._set_home_status_text(stage)" not in progress
    assert 'self._set_home_status_text("NOT CONNECTED")' in finished
    assert 'self._set_home_status_text("NOT CONNECTED")' in failed
    assert "STARTUP CHECK FAILED" not in finished + failed
    assert "STARTUP CHECKS TAKING LONGER" not in watchdog
    assert "current stage: {self._core_preparation_current_stage}" in watchdog


def test_listener_port_preflight_does_not_discard_edits_made_during_the_check():
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    checked = proxy[proxy.index("def _on_ports_checked") : proxy.index("def _check_ports_worker")]
    cancelled = proxy[proxy.index("def _on_port_check_cancelled") : proxy.index("def _on_ports_checked")]
    failed = proxy[proxy.index("def _on_port_check_error") : proxy.index("def _on_ports_checked")]
    assert "_pending_listener_ports.clear()" not in checked
    assert "_apply_pending_listener_ports()" in cancelled
    assert "_apply_pending_listener_ports()" in failed


def test_listener_port_settings_use_the_central_home_port_api():
    settings = (ROOT / "src/ui_/window/setting_window.py").read_text(encoding="utf-8")
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    assert "def set_port(self, port: str, value: int) -> bool:" in proxy
    assert "update_port(port, port_value)" in settings
    assert "setattr(proxy, port, port_value)" not in settings
    setter = proxy[proxy.index("def set_port(") : proxy.index("def _apply_pending_listener_ports(")]
    assert "self.proxy.port = self.proxy_port" in setter
    assert "self.tor.socks_port = self.tor_socks_port" in setter
    assert "_refresh_home_endpoint_display(" in setter


def test_linux_launcher_shutdown_never_waits_forever_for_child_reaping():
    source = (ROOT / "launcher" / "src" / "main.cpp").read_text(encoding="utf-8")
    stop = source[source.index("bool stopCurrentProcess()"):source.index("void stopAndQuit()")]
    assert "waitpid(child, &childStatus, 0)" not in stop
    assert "waitpid(child, &childStatus, WNOHANG)" in stop
    assert "elapsed.elapsed() < 1500" in stop
    assert "return false;" in stop


def test_linux_bootstrap_bounds_child_cleanup_when_splash_exec_fails():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    linux = source[source.index("bool reapChildWithin"):]
    assert "terminateAndReapChild(applicationPid)" in linux
    assert "waitpid(child, &childStatus, WNOHANG)" in linux
    assert "reapChildWithin(child, 500)" in linux
    assert "reapChildWithin(child, 1500)" in linux
    assert "waitpid(applicationPid, nullptr, 0)" not in linux

def test_startup_stylesheet_is_reused_by_window_theme_setup():
    repository = Path(__file__).resolve().parents[1]
    main_source = (repository / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")

    assert "from ui import Window, _theme_stylesheet" in main_source
    assert "app.setStyleSheet(_theme_stylesheet(startup_context.theme_mode, startup_context.visual_theme))" in main_source
    assert "selected_visual_theme = visual_theme or visual_theme_key()" in ui_source
    assert "cache_key = (mode, selected_visual_theme)" in ui_source
    assert "cached = _THEME_STYLESHEET_CACHE.get(cache_key)" in ui_source



def test_linux_launcher_splash_uses_the_saved_desktop_visual_theme():
    main = (ROOT / "launcher" / "src" / "main.cpp").read_text(encoding="utf-8")
    source = (ROOT / "launcher" / "src" / "splash_window.cpp").read_text(encoding="utf-8")
    header = (ROOT / "launcher" / "src" / "splash_window.h").read_text(encoding="utf-8")

    assert "QJsonObject readLauncherConfiguration()" in main
    assert "QString resolveSplashVisualTheme(const QJsonObject &configuration)" in main
    for theme in ("violet", "lagoon", "ember", "glacier"):
        assert f'QStringLiteral("{theme}")' in main
        assert f'QStringLiteral("{theme}")' in source
    assert "const QJsonObject splashConfiguration = readLauncherConfiguration();" in main
    assert "splash.setVisualTheme(resolveSplashVisualTheme(splashConfiguration))" in main
    assert main.count("QFile configFile(launcherConfigPath());") == 1
    assert "void SplashWindow::setVisualTheme(const QString &theme)" in source
    assert "QString SplashWindow::visualTheme() const" in source
    assert "splashPalette(m_themeMode, m_visualTheme)" in source
    assert "m_visualTheme = QStringLiteral(\"violet\")" in header
    assert "--expect-visual-theme=" in main


def test_windows_native_launcher_uses_the_same_saved_visual_theme_tokens():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    assert 'std::wstring visualTheme = L"violet";' in source
    assert "SplashAssets loadSplashAssets(const std::wstring &root)" in source
    assert "readFile(configuredSplashConfigPath(), 1024u * 1024u)" in source
    assert "resolveConfiguredDarkTheme()" not in source
    assert "resolveConfiguredVisualTheme()" not in source
    assert "resolveConfiguredLanguage()" not in source
    assert "catch (const std::system_error &)" in source
    assert "assetsThread.detach()" in source
    assert "attempt < 50" in source
    assert "if (!detachedAssetWorker) Gdiplus::GdiplusShutdown(gdiplusToken)" in source
    assert "SplashPreferences loadSplashPreferences()" in source
    assert "const SplashPreferences initialPreferences = loadSplashPreferences();" in source
    assert "state.visualTheme = initialPreferences.visualTheme;" in source
    assert "themePalette(bool dark, const std::wstring &theme)" in source
    for theme in ("violet", "lagoon", "ember", "glacier"):
        assert f'L"{theme}"' in source
    assert source.count("themePalette(s.darkTheme, s.visualTheme)") == 3
    linux_boundary = source.rfind("\n#else\n#include <cerrno")
    win_main = source[source.index("int WINAPI wWinMain"):linux_boundary]
    normal_start = win_main[win_main.index("// The lightweight splash has already painted"):]
    assert normal_start.index("startApp(state)") < normal_start.index("std::thread assetsThread")
    assert "loadSplashAssets(\n                        splashRoot, splashPreferences," in normal_start
    assert "const SplashPreferences initialPreferences = loadSplashPreferences();" in win_main
    assert win_main.index("loadSplashPreferences()") < win_main.index("createWindow(state, instance)")
    assert "Gdiplus::UnitPixel" in source
    assert "s.staticFrameWidth, s.staticFrameHeight" in source
    assert "case kSplashAssetsReady:" in source
    assert "paintStaticFrame(imageLoader, frameGraphics)" in source
    assert "s->staticFrame = std::move(assets->staticFrame);" in source
    assert "s.staticFrameDirty || !s.staticFrame;" in source
    assert "--expect-visual-theme=" in win_main



def test_tor_connection_only_dependencies_are_imported_on_demand():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "src" / "tor.py").read_text(encoding="utf-8")
    module_imports = source.split('logger = logging.getLogger(__name__)', 1)[0]

    for optional_module in (
        "torproxy.bridge_distribution",
        "torproxy.bridge_health",
        "torproxy.circuit_monitor",
        "torproxy.health",
        "torproxy.network_quality",
        "torproxy.socks_gateway",
        "torproxy.socks_gateway_credentials",
    ):
        assert f"from {optional_module} import" not in module_imports
        assert f"from {optional_module} import" in source



def test_linux_qt_launcher_does_not_exit_when_startup_child_stop_fails():
    source = (ROOT / "launcher" / "src" / "main.cpp").read_text(encoding="utf-8")
    start = source.index("    void stopAndQuit()")
    end = source.index("\n    SplashWindow *m_splash", start)
    shutdown = source[start:end]

    assert "if (!stopCurrentProcess())" in shutdown
    assert shutdown.index("if (!stopCurrentProcess())") < shutdown.index("QCoreApplication::quit()")
    failure = shutdown.split("if (!stopCurrentProcess())", 1)[1].split("m_server.close()", 1)[0]
    assert "showStartupError(" in failure
    assert "return;" in failure



def test_linux_bootstrap_keeps_child_pid_when_pid_environment_registration_fails():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    linux = source[source.index("int main(int argc, char *argv[])"):]

    failure = linux.index('if (setenv("TORPROXY_LAUNCHER_PID", pidText.c_str(), 1) != 0)')
    preserve = linux.index("if (terminateAndReapChild(applicationPid))", failure)
    fallback = linux.index("--torproxy-prestarted-pid=", preserve)
    assert failure < preserve < fallback
    assert "applicationPid = -1;" in linux[preserve:fallback]
    assert "clearStartupEnvironment();" in linux[preserve:fallback]
    assert "startup child remains active; attaching the splash to PID" in linux[failure:fallback]


def test_linux_qt_splash_accepts_prestarted_pid_argument_fallback():
    source = (ROOT / "launcher" / "src" / "main.cpp").read_text(encoding="utf-8")
    assert "--torproxy-prestarted-pid=" in source
    assert "m_prestartedPid = static_cast<pid_t>(argumentPid);" in source
    assert "arguments.removeAt(index);" in source


def test_launcher_ready_means_first_home_frame_not_background_preparation():
    main_source = (ROOT / "src" / "torproxy" / "application.py").read_text(encoding="utf-8")
    frame = main_source.index("app.processEvents()")
    ready = main_source.index('if launcher_expected and not notify_launcher("ready")')
    deferred = main_source.index("QTimer.singleShot(0, win.start_deferred_startup)")
    assert frame < ready < deferred


def test_home_core_preparation_gates_connect_and_moves_blocking_work_off_gui_thread():
    repository = Path(__file__).resolve().parents[1]
    proxy = (repository / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    ui_source = (repository / "src" / "ui.py").read_text(encoding="utf-8")
    constructor = _proxy_window_constructor(proxy)
    assert "load_blocked()" not in constructor
    assert "load_exclude()" not in constructor
    assert "resolve_listener_ports(" not in constructor
    assert "SystemTunnelManager()" not in constructor
    runtime_init = proxy[proxy.index("def _on_runtime_controller_modules_loaded") : proxy.index("def _on_runtime_controller_modules_failed")]
    assert "defer_path_discovery=True" in runtime_init
    assert "self.connect_btn.setEnabled(False)" in constructor
    assert "worker = Worker(self._prepare_core_startup)" in proxy
    assert "resolve_listener_ports(CONFIG, strict_manual=True)" in proxy
    assert "self.tor.update_path(CONFIG[\"tor_path\"], verify=True)" in proxy
    assert "def _set_connect_enabled" in proxy
    assert "and self._connect_prerequisites_ready" in proxy
    assert "def _read_monthly_traffic_worker" in proxy
    assert "Worker(self._read_monthly_traffic_worker)" in proxy
    core_worker = proxy[proxy.index("def _prepare_core_startup") : proxy.index("def _on_core_preparation_finished")]
    assert "TrafficHistoryStore" not in core_worker
    assert "_resolve_lan_ipv4" not in core_worker
    assert "def _read_optional_home_info_worker" in proxy
    assert "Worker(self._read_optional_home_info_worker)" in proxy
    assert "def _set_connect_enabled" in proxy
    assert "self.proxyWidget = ProxyWindow(self)" in ui_source


def test_optional_hotkeys_start_after_home_core_preparation():
    deferred_source = (ROOT / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")
    proxy = (ROOT / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    start = deferred_source[deferred_source.index("def start_deferred_startup(self)") : deferred_source.index("def _ensure_hotkey_manager(self)")]
    assert "_start_hotkey_manager_async()" not in start
    assert "start_hotkeys = getattr(owner, \"_start_hotkey_manager_async\", None)" in proxy
    assert "def _load_next_deferred_page(self)" in deferred_source
    load_next = deferred_source[deferred_source.index("def _load_next_deferred_page(self)") : deferred_source.index("def _construct_active_deferred_page(self)")]
    assert "_core_preparation_complete" in load_next


def test_periodic_monthly_traffic_refresh_uses_worker_owned_sqlite_connection():
    proxy = (ROOT / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    assert "worker = Worker(self._read_monthly_traffic_worker)" in proxy
    assert "history_store = TrafficHistoryStore(initialize=False)" in proxy
    assert "history_store.close()" in proxy


def test_connect_is_unlocked_before_display_only_home_information_is_loaded():
    proxy = (ROOT / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    finished = proxy[proxy.index("def _on_core_preparation_finished") : proxy.index("def _on_core_preparation_failed")]
    optional = proxy.index("self._start_optional_home_info_async()", proxy.index("def _on_core_preparation_finished"))
    unlocked = proxy.index("self._set_connect_enabled(True)", proxy.index("def _on_core_preparation_finished"))
    assert unlocked < optional
    assert "monthly_bytes" not in finished
    assert 'payload.get("lan_ip")' not in finished
    assert "_resolve_lan_ipv4()" not in finished


def test_startup_callbacks_do_not_reactivate_ui_during_shutdown():
    proxy = (ROOT / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    core = proxy[proxy.index("def _on_core_preparation_finished") : proxy.index("def _on_core_preparation_failed")]
    assert 'getattr(self._parent, \"_closing\", False)' in core
    optional = proxy[proxy.index("def _on_optional_home_info_finished") : proxy.index("def _read_system_tunnel_home_snapshot")]
    assert 'getattr(self._parent, \"_closing\", False)' in optional


def test_listener_endpoint_updates_never_scan_network_interfaces_on_the_gui_thread():
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    constructor = _proxy_window_constructor(proxy)
    public_refresh = proxy[proxy.index("def refresh_home_endpoint_display") : proxy.index("def _copy_home_endpoint_part")]
    assert "self._refresh_home_endpoint_display(resolve_lan_ip=False)" in constructor
    assert "self._resolve_lan_ipv4()" not in constructor
    assert "resolve_lan_ip=False" in public_refresh
    assert "_start_optional_home_info_async()" in public_refresh


def test_startup_tooltips_and_traffic_placeholder_use_persian_localization():
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    i18n = (ROOT / "src/ui_/window/i18n.py").read_text(encoding="utf-8")
    assert 'set_localized_tooltip(self.connect_btn, "TorProxy is preparing the connection services.")' in proxy
    assert 'set_localized_tooltip(self.btn_retry_startup, "Retry startup checks")' in proxy
    assert 'QLabel("Loading monthly traffic…")' in proxy
    assert '"Monthly traffic unavailable":' in i18n


def test_system_tunnel_status_callbacks_ignore_results_after_shutdown():
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    success = proxy[proxy.index("def _on_system_tunnel_status_refreshed") : proxy.index("def _on_system_tunnel_status_failed")]
    failure = proxy[proxy.index("def _on_system_tunnel_status_failed") : proxy.index("def _update_tunnel_hint")]
    assert 'getattr(self._parent, "_closing", False)' in success
    assert 'getattr(self._parent, "_closing", False)' in failure
    assert "self._stopping or bool(" in success and "self._stopping or bool(" in failure


def test_core_startup_updates_home_ports_before_optional_network_and_history_data():
    proxy = (ROOT / "src/ui_/window/proxy_window.py").read_text(encoding="utf-8")
    finished = proxy[proxy.index("def _on_core_preparation_finished") : proxy.index("def _on_core_preparation_failed")]
    refresh = finished.index("self._refresh_home_endpoint_display(")
    complete = finished.index("self._core_preparation_complete = True")
    optional = finished.index("self._start_optional_home_info_async()")
    assert refresh < complete < optional
    assert "resolve_lan_ip=False" in finished



def test_secondary_pages_preload_quietly_after_startup_only_when_the_app_is_idle():
    ui = (ROOT / "src" / "ui.py").read_text(encoding="utf-8")
    deferred = (ROOT / "src/ui_/window/mixins/deferred_pages.py").read_text(encoding="utf-8")
    proxy = (ROOT / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")

    assert "self._page_load_queue = deque()" in ui
    assert "self._page_preload_queue = deque()" in ui
    assert 'self._page_states[page_index] = "unloaded"' in ui
    assert "_PAGE_PRELOAD_START_DELAY_MS = 450" in ui
    assert "_PAGE_PRELOAD_IDLE_GRACE_SECONDS = 0.9" in ui
    assert "def _start_deferred_page_preloading" in deferred
    assert "def _can_preload_deferred_page" in deferred
    assert "application.applicationState() != Qt.ApplicationState.ApplicationActive" in deferred
    assert "application.activeModalWidget() is not None" in deferred
    assert "_last_user_activity_at" in deferred
    assert "_schedule_deferred_page_preloading(" in deferred
    assert "_resume_deferred_page_loading" in proxy
    assert "Deferred page %s loaded on demand in %.1f ms." in deferred
    assert 'temporary_interactive_thread_priority("deferred-page-load")' in deferred
    assert "self._page_import_pool.setMaxThreadCount(1)" in ui
    assert "QThread.Priority.LowPriority" in deferred
    assert "def _import_deferred_page_module(self, index)" in deferred
    assert "Worker(self._import_deferred_page_module, index)" in deferred
    assert "module = importlib.import_module(module_name)" in deferred

    request = deferred[deferred.index("def _request_deferred_page") : deferred.index("def _schedule_deferred_page_load")]
    assert 'self._page_states[index] = "queued"' in request
    assert "self._page_preload_queue.remove(index)" in request
    assert "self._page_load_queue.appendleft(index)" in request

    loader = deferred[deferred.index("def _load_next_deferred_page") : deferred.index("def _construct_active_deferred_page")]
    assert "while self._page_load_queue" in loader
    assert "if not self._can_preload_deferred_page()" in loader
    assert "self._page_preload_queue.popleft()" in loader
    assert loader.index("while self._page_load_queue") < loader.index("self._page_preload_queue.popleft()")

    retry = proxy[proxy.index("def _start_core_preparation_async") : proxy.index("def _on_core_preparation_progress")]
    assert 'getattr(owner, "_page_preload_start_timer", None)' in retry
    assert 'getattr(owner, "_page_loading_is_preload", False)' in retry
    assert "preload_queue.appendleft(loading_index)" in retry

def test_optional_process_monitoring_does_not_import_psutil_with_the_home_module_graph():
    proxy = (ROOT / "src" / "proxy.py").read_text(encoding="utf-8")
    manager = (ROOT / "src" / "torproxy" / "tor_manager.py").read_text(encoding="utf-8")

    proxy_header = proxy[:proxy.index("def get_traffic_direction_snapshot")]
    manager_header = manager[:manager.index("LOGGER = logging.getLogger(__name__)")]
    assert not any(line.startswith("import psutil") for line in proxy_header.splitlines())
    assert not any(line.startswith("import psutil") for line in manager_header.splitlines())
    assert "class _LazyPsutil" in manager


def test_windows_launcher_uses_a_temporary_startup_qos_hint_and_restores_defaults():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    start = source[source.index("void startApp(State &s)") : source.index("void readStartupStatus(State &s)")]
    ready = source[source.index('} else if (status == L"ready") {') : source.index('} else if (status == L"failed") {')]

    assert "CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED" in start
    assert "applyStartupSchedulingHint(s.process)" in start
    assert "ResumeThread(s.thread)" in start
    assert start.index("applyStartupSchedulingHint(s.process)") < start.index("ResumeThread(s.thread)")
    assert "ABOVE_NORMAL_PRIORITY_CLASS" in source
    assert "PROCESS_POWER_THROTTLING_EXECUTION_SPEED" in source
    assert "ProcessPowerThrottling" in source
    assert "releaseStartupSchedulingHint(s.process)" in ready
    assert "NORMAL_PRIORITY_CLASS" in source
    assert "ControlMask = 0" in source



def test_home_module_does_not_eagerly_import_tor_process_backend_or_event_log():
    source = (ROOT / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    module_header = source[:source.index("logger = logging.getLogger(__name__)")]

    for eager_import in (
        "from tor import TorRunner",
        "from proxy import get_traffic_direction_snapshot",
        "from set_proxy import has_proxy_snapshot",
        "from torproxy.traffic_history import TrafficHistoryStore",
        "from torproxy.ports import PortAllocationError",
        "from ui_.window.log_window import LogWindow",
    ):
        assert eager_import not in module_header

    assert "from ui_.window.lazy_log_window import LazyLogWindow" in module_header
    assert "self.logs_widget = LazyLogWindow(" in source
    assert "def _create_log_widget(self)" in source
    log_factory = source[source.index("def _create_log_widget(self)") : source.index("def _logs_drawer_width(self)")]
    assert "from ui_.window.log_window import LogWindow" in log_factory
    assert "def _load_runtime_controller_modules()" in source
    assert "worker = Worker(self._load_runtime_controller_modules)" in source
    assert "from tor import Runner, TorRunner" in source
    runtime_ready = source[source.index("def _on_runtime_controller_modules_loaded") : source.index("def _on_runtime_controller_modules_failed")]
    assert "self.tor = TorRunner(" in runtime_ready
    assert "self.proxy = Runner(" in runtime_ready
    assert runtime_ready.index("self.tor = TorRunner(") < runtime_ready.index("self.tor.log_message.connect")
    assert "self.tor.log_message.connect(self._append_tor_log_message)" in runtime_ready
    assert "@Slot(str)" in source
    assert "def _append_tor_log_message(self, message: str)" in source
    assert runtime_ready.index("self._runtime_controllers_ready = True") < runtime_ready.index("self._start_core_preparation_async()")


def test_core_startup_waits_for_deferred_runtime_import_and_qobject_construction():
    source = (ROOT / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    start = source[source.index("def start_deferred_startup") : source.index("def _load_runtime_controller_modules")]
    assert "self._start_runtime_controller_import_async()" in start

    guard = source[source.index("def _start_core_preparation_async") : source.index("def _on_core_preparation_progress")]
    assert "if not self._runtime_controllers_ready:" in guard
    assert "self._start_runtime_controller_import_async()" in guard

    worker = source[source.index("def _load_runtime_controller_modules") : source.index("def _start_runtime_controller_import_async")]
    assert "import tor" in worker
    assert "import proxy" in worker



def test_home_startup_recovery_actions_flank_the_status_capsule():
    repository = Path(__file__).resolve().parents[1]
    proxy = (repository / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    updater = (repository / "src" / "ui_" / "window" / "updater_window.py").read_text(encoding="utf-8")

    assert "self.connection_status_frame = ConnectionStatusPill(self._home_status_row)" in proxy
    assert "self.btn_retry_startup = QToolButton(self._home_status_left_slot)" in proxy
    assert "self.btn_install_bundle = QToolButton(self._home_status_action_slot)" in proxy
    assert "self._home_status_row_layout.addWidget(\n            self._home_status_left_slot" in proxy
    assert "self._home_status_row_layout.addWidget(\n            self.connection_status_frame" in proxy
    assert "self._home_status_row_layout.addWidget(\n            self._home_status_action_slot" in proxy
    assert "self.btn_retry_startup.clicked.connect(self._on_startup_retry_clicked)" in proxy
    assert "self.btn_install_bundle.clicked.connect(self._on_startup_action_clicked)" in proxy
    assert "self.btn_retry_startup.setVisible(bool(str(reason or \"\").strip()))" in proxy
    assert "self.btn_install_bundle.setVisible(mode == \"install_bundle\")" in proxy

    bundle_action = proxy[
        proxy.index("def _on_startup_action_clicked"):
        proxy.index("def _on_startup_retry_clicked")
    ]
    retry_action = proxy[
        proxy.index("def _on_startup_retry_clicked"):
        proxy.index("def _update_home_connection_status_icon")
    ]
    assert 'getattr(self._parent, "_show_updater", None)' in bundle_action
    assert "self._start_core_preparation_async()" in retry_action

    selection = updater[updater.index("def set_default_version"):updater.index("def delete_version")]
    assert 'CONFIG["tor_path"] = path' in selection
    assert 'retry_preparation()' in selection



def test_missing_tor_bundle_is_named_in_the_home_status_capsule():
    repository = Path(__file__).resolve().parents[1]
    proxy = (repository / "src" / "ui_" / "window" / "proxy_window.py").read_text(encoding="utf-8")
    i18n = (repository / "src" / "ui_" / "window" / "i18n.py").read_text(encoding="utf-8")

    assert '"TOR BUNDLE REQUIRED" if not self.tor.path_set else "NOT CONNECTED"' in proxy
    assert '"TOR BUNDLE REQUIRED":' in i18n
