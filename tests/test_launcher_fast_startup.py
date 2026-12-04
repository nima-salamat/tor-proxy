"""Guard startup-latency optimizations against regressions."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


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


def test_windows_launcher_starts_application_before_optional_logo_decode():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    win_main = source[source.index("int WINAPI wWinMain"):source.rfind("#else\n#include <cerrno>")]
    assert win_main.index("createWindow(state, instance)") < win_main.index("startApp(state)")
    assert win_main.index("startApp(state)") < win_main.rindex("loadSplashLogo(state)")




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
    win_main = source[source.index("int WINAPI wWinMain"):source.rfind("#else\\n#include <cerrno>")]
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
    main_source = (repository / "main.py").read_text(encoding="utf-8")
    ui_source = (repository / "ui.py").read_text(encoding="utf-8")

    assert "from ui import Window, _theme_stylesheet" in main_source
    assert "app.setStyleSheet(_theme_stylesheet(CONFIG[\"mode\"]))" in main_source
    assert "cache_key = (mode, visual_theme_key())" in ui_source
    assert "cached = _THEME_STYLESHEET_CACHE.get(cache_key)" in ui_source



def test_linux_launcher_splash_uses_the_saved_desktop_visual_theme():
    main = (ROOT / "launcher" / "src" / "main.cpp").read_text(encoding="utf-8")
    source = (ROOT / "launcher" / "src" / "splash_window.cpp").read_text(encoding="utf-8")
    header = (ROOT / "launcher" / "src" / "splash_window.h").read_text(encoding="utf-8")

    assert "QString resolveSplashVisualTheme()" in main
    for theme in ("violet", "lagoon", "ember", "glacier"):
        assert f'QStringLiteral("{theme}")' in main
        assert f'QStringLiteral("{theme}")' in source
    assert "splash.setVisualTheme(resolveSplashVisualTheme())" in main
    assert "void SplashWindow::setVisualTheme(const QString &theme)" in source
    assert "QString SplashWindow::visualTheme() const" in source
    assert "splashPalette(m_themeMode, m_visualTheme)" in source
    assert "m_visualTheme = QStringLiteral(\"violet\")" in header
    assert "--expect-visual-theme=" in main


def test_windows_native_launcher_uses_the_same_saved_visual_theme_tokens():
    source = (ROOT / "launcher" / "src" / "bootstrap.cpp").read_text(encoding="utf-8")
    assert 'std::wstring visualTheme = L"violet";' in source
    assert "std::wstring resolveConfiguredVisualTheme()" in source
    assert 'readJsonStringProperty(config, L"visual_theme", selected)' in source
    assert "themePalette(bool dark, const std::wstring &theme)" in source
    for theme in ("violet", "lagoon", "ember", "glacier"):
        assert f'L"{theme}"' in source
    assert source.count("themePalette(s.darkTheme, s.visualTheme)") == 3
    linux_boundary = source.rfind("\n#else\n#include <cerrno")
    win_main = source[source.index("int WINAPI wWinMain"):linux_boundary]
    normal_start = win_main[win_main.index("// UpdateWindow() has already shown"):]
    assert normal_start.index("startApp(state)") < normal_start.index("state.visualTheme = resolveConfiguredVisualTheme()")
    assert "--expect-visual-theme=" in win_main



def test_tor_connection_only_dependencies_are_imported_on_demand():
    repository = Path(__file__).resolve().parents[1]
    source = (repository / "tor.py").read_text(encoding="utf-8")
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
