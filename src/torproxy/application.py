"""TorProxy desktop entry point."""
from __future__ import annotations

import faulthandler
import logging
import os
import signal
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

# PyInstaller invokes this dedicated entry point for the elevated Linux firewall helper.
if sys.platform.startswith("linux") and sys.argv[1:2] == ["--killswitch-helper"]:
    # Windowed PyInstaller builds may not initialize console streams. The
    # privileged helper's JSON response must still reach pkexec's pipe.
    if sys.stdout is None:
        sys.stdout = open("/dev/stdout", "w", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = open("/dev/stderr", "w", encoding="utf-8", buffering=1)
    from torproxy.firewall.linux_helper import main as killswitch_helper_main
    raise SystemExit(killswitch_helper_main(sys.argv[2:]))

# The system TUN helper is shared by Windows (UAC) and Linux (PolicyKit).
# It must run before the Qt application, tray, workers or normal startup hooks.
if sys.argv[1:2] == ["--system-tunnel-helper"]:
    if sys.stdout is None:
        sys.stdout = open("/dev/stdout" if os.name != "nt" else os.devnull, "w", encoding="utf-8", buffering=1)
    if sys.stderr is None:
        sys.stderr = open("/dev/stderr" if os.name != "nt" else os.devnull, "w", encoding="utf-8", buffering=1)
    from torproxy.system_tunnel import system_tunnel_helper_main
    raise SystemExit(system_tunnel_helper_main(sys.argv[2:]))

_STARTUP_STREAM = None


def configure_launcher_streams() -> None:
    """Capture early Python startup errors for the native launcher, if present."""
    global _STARTUP_STREAM
    log_path = os.environ.get("TORPROXY_LAUNCHER_LOG", "").strip()
    if not log_path:
        return
    try:
        Path(log_path).parent.mkdir(parents=True, exist_ok=True)
        _STARTUP_STREAM = Path(log_path).open("a", encoding="utf-8", buffering=1)
        sys.stdout = _STARTUP_STREAM
        sys.stderr = _STARTUP_STREAM
    except OSError:
        # Log redirection is diagnostic only and must not block application startup.
        return


configure_launcher_streams()

# A dependency-free heartbeat lets the native Windows splash acknowledge that
# Python has begun executing, even while PySide6 is still importing.
try:
    from torproxy.launcher_ipc import notify_launcher as _notify_launcher

    if os.environ.get("TORPROXY_LAUNCHER_STATUS_FILE"):
        _notify_launcher("starting", "Starting the Python runtime…")
except Exception:
    _notify_launcher = None

LOGGER = logging.getLogger(__name__)
_CRASH_LOG_HANDLE = None


def enable_crash_reporting() -> None:
    """Keep a faulthandler file open so native crashes leave a diagnostic trace."""
    global _CRASH_LOG_HANDLE
    if _CRASH_LOG_HANDLE is not None:
        return
    try:
        from torproxy.paths import user_directories

        directories = user_directories().ensure()
        handle = (directories.logs / "torproxy-crash.log").open("ab", buffering=0)
        faulthandler.enable(file=handle, all_threads=True)
        _CRASH_LOG_HANDLE = handle
    except Exception:
        # Crash reporting must never prevent TorProxy from starting.
        if sys.stderr is not None:
            sys.stderr.write("TorProxy: could not enable native crash diagnostics.\n")


def _log_uncaught_exception(exc_type, exc_value, exc_traceback) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    LOGGER.critical(
        "Uncaught exception on the main thread.",
        exc_info=(exc_type, exc_value, exc_traceback),
    )
    sys.__excepthook__(exc_type, exc_value, exc_traceback)


def apply_logging_level(level_name: str) -> int:
    """Apply one threshold to root and every currently registered logger handler.

    Child loggers such as Stem may explicitly use DEBUG. Their records propagate
    directly to ancestor handlers without being re-filtered by the root logger's
    level, so the handler thresholds must be updated as well.
    """
    normalized = str(level_name or "INFO").strip().upper()
    level = getattr(logging, normalized, logging.INFO)
    if not isinstance(level, int):
        level = logging.INFO

    root = logging.getLogger()
    root.setLevel(level)

    handlers = {id(handler): handler for handler in root.handlers}
    for candidate in root.manager.loggerDict.values():
        if isinstance(candidate, logging.Logger):
            for handler in candidate.handlers:
                handlers[id(handler)] = handler

    for handler in handlers.values():
        handler.setLevel(level)
    return level


def configure_logging() -> None:
    from config import CONFIG
    from torproxy.paths import user_directories

    directories = user_directories().ensure()
    level_name = str(CONFIG["log_level"] or "INFO").upper()
    level = apply_logging_level(level_name)
    sys.excepthook = _log_uncaught_exception

    root = logging.getLogger()
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    log_path = (directories.logs / "torproxy.log").resolve()

    # Do not let an earlier basicConfig() call suppress TorProxy's persistent
    # file log. Reuse an existing handler for this exact path if one is present.
    file_handler = next(
        (
            handler for handler in root.handlers
            if isinstance(handler, logging.FileHandler)
            and Path(handler.baseFilename).resolve() == log_path
        ),
        None,
    )
    if file_handler is None:
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=4,
            encoding="utf-8",
        )
        root.addHandler(file_handler)

    # Reuse an existing console stream handler rather than duplicating output.
    console = next(
        (
            handler for handler in root.handlers
            if isinstance(handler, logging.StreamHandler)
            and not isinstance(handler, logging.FileHandler)
        ),
        None,
    )
    if console is None:
        root.addHandler(logging.StreamHandler())

    for handler in root.handlers:
        handler.setLevel(level)
        handler.setFormatter(formatter)

    # Include handlers attached directly to named child loggers too.
    apply_logging_level(level_name)


def main() -> int:
    startup_started = time.perf_counter()
    # Keep the splash informed while dependencies and the application UI load.
    from torproxy.launcher_ipc import notify_launcher

    notify_launcher("starting", "Loading Python and desktop components…")
    startup_import_timings: list[tuple[str, float]] = []
    import_phase_started = time.perf_counter()
    import portalocker
    startup_import_timings.append(
        ("portalocker", (time.perf_counter() - import_phase_started) * 1000.0)
    )

    import_phase_started = time.perf_counter()
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    startup_import_timings.append(
        ("PySide6 bootstrap modules", (time.perf_counter() - import_phase_started) * 1000.0)
    )

    import_phase_started = time.perf_counter()
    from config import CONFIG
    from torproxy.paths import user_directories
    startup_import_timings.append(
        ("configuration and user paths", (time.perf_counter() - import_phase_started) * 1000.0)
    )

    import_phase_started = time.perf_counter()
    from ui import Window, _theme_stylesheet
    startup_import_timings.append(
        ("Home UI module and its import graph", (time.perf_counter() - import_phase_started) * 1000.0)
    )

    import_phase_started = time.perf_counter()
    from ui_.window.button_focus import install_button_focus_policy
    from ui_.window.dialogs import QMessageBox
    from ui_.window.startup import resolve_startup_context
    from ui_.window.i18n import install_language_support
    from ui_.window.combo_wheel_guard import install_combo_box_wheel_guard
    from ui_.widgets.status_tooltip import install_status_tooltip_controller
    from torproxy.paths import resource_path
    startup_import_timings.append(
        ("remaining startup UI helpers", (time.perf_counter() - import_phase_started) * 1000.0)
    )

    imports_finished = time.perf_counter()
    enable_crash_reporting()
    # Preserve each display's actual DPI ratio when moving between monitors.
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    config_started = time.perf_counter()
    try:
        CONFIG.load()
    except Exception as exc:
        message = f"Configuration error: {exc}"
        if not notify_launcher("failed", message):
            QMessageBox.critical(None, "TorProxy configuration error", str(exc))
        return 2
    config_finished = time.perf_counter()

    language_started = time.perf_counter()
    install_button_focus_policy(app)
    install_language_support(app, CONFIG.get("language", "en"))
    install_combo_box_wheel_guard(app)
    language_finished = time.perf_counter()

    # Resolve platform and appearance once, before creating the first widget.
    # The immutable snapshot is shared with the main window so its constructor
    # cannot independently choose a different initial frame or theme.
    theme_started = time.perf_counter()
    startup_context = resolve_startup_context(CONFIG, app)
    startup_mode = startup_context.theme_mode
    theme_resolved = time.perf_counter()
    if CONFIG.get("mode") != startup_mode:
        CONFIG["mode"] = startup_mode

    configure_logging()
    LOGGER.info(
        "Startup phase: Python, Qt and application modules imported in %.1f ms.",
        (imports_finished - startup_started) * 1000.0,
    )
    for import_group, elapsed_ms in startup_import_timings:
        LOGGER.info("Startup import group: %s %.1f ms.", import_group, elapsed_ms)
    LOGGER.info(
        "Startup phase: configuration load and validation %.1f ms.",
        (config_finished - config_started) * 1000.0,
    )
    LOGGER.info(
        "Startup phase: language initialization %.1f ms.",
        (language_finished - language_started) * 1000.0,
    )
    LOGGER.info(
        "Startup phase: platform and appearance resolution %.1f ms.",
        (theme_resolved - theme_started) * 1000.0,
    )
    LOGGER.info(
        "Startup appearance snapshot: platform=%s, decoration=%s, theme=%s, "
        "visual_theme=%s, language=%s.",
        startup_context.platform,
        startup_context.window_decoration,
        startup_context.theme_mode,
        startup_context.visual_theme,
        startup_context.language,
    )
    notify_launcher("starting", "Preparing TorProxy settings…")
    app.setApplicationName("TorProxy")
    app.setApplicationDisplayName("TorProxy")
    if sys.platform.startswith("linux"):
        # Wayland/GNOME uses the desktop-entry ID to group windows and choose
        # their taskbar icon. Register a user-local entry for source and frozen
        # launches, and set the matching app ID before creating the first window.
        try:
            from torproxy.desktop_integration import ensure_linux_desktop_entry

            app.setDesktopFileName("torproxy")
            icon_path = resource_path("assets/icon.png")
            desktop_entry = ensure_linux_desktop_entry(icon_path=icon_path)
            if desktop_entry is not None:
                LOGGER.info(
                    "Linux desktop integration entry: %s (icon: %s)",
                    desktop_entry,
                    icon_path,
                )
            else:
                LOGGER.warning(
                    "Linux desktop icon registration did not complete. "
                    "Check the source icon at %s and user icon-theme permissions.",
                    icon_path,
                )
        except (AttributeError, OSError, RuntimeError):
            LOGGER.debug("Could not register Linux desktop identity.", exc_info=True)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TorProxy.Desktop")
        except (AttributeError, OSError):
            LOGGER.debug("Could not set the Windows taskbar application identity.", exc_info=True)

    directories = user_directories().ensure()
    lock_path = directories.state / "application.lock"
    try:
        with portalocker.Lock(str(lock_path), mode="a", timeout=0):
            stylesheet_started = time.perf_counter()
            app.setStyleSheet(_theme_stylesheet(startup_context.theme_mode, startup_context.visual_theme))
            LOGGER.info(
                "Startup phase: stylesheet generation and install %.1f ms.",
                (time.perf_counter() - stylesheet_started) * 1000.0,
            )
            app.setWindowIcon(QIcon(resource_path("assets/icon.png")))
            notify_launcher("starting", "Building the TorProxy window…")
            window_started = time.perf_counter()
            win = Window(startup_context=startup_context)
            # Install once at the QApplication level so every widget and menu
            # action uses the same rounded, theme-aware tooltip surface.
            install_status_tooltip_controller(
                app,
                CONFIG.get("mode", "dark"),
                CONFIG.get("visual_theme", "violet"),
            )
            window_constructed = time.perf_counter()
            # Keep the normal Windows DWM presentation path. Display-affinity
            # restrictions are not needed for Tor operation and can interfere
            # with capture/restore behavior for frameless Qt windows.
            win.show()
            # Process the initial show/paint events before closing the external splash.
            app.processEvents()
            LOGGER.info(
                "Startup phase: Window.__init__ %.1f ms; first show/paint %.1f ms; total to first frame %.1f ms.",
                (window_constructed - window_started) * 1000.0,
                (time.perf_counter() - window_constructed) * 1000.0,
                (time.perf_counter() - startup_started) * 1000.0,
            )
            # READY means that the real Home window has been shown and its first
            # paint events have been processed. Connection checks and page warm-up
            # are deliberately not part of launcher readiness.
            launcher_expected = bool(
                os.environ.get("TORPROXY_LAUNCHER_STATUS_FILE")
                or os.environ.get("TORPROXY_LAUNCHER_SERVER")
            )
            if launcher_expected and not notify_launcher("ready"):
                LOGGER.error("The launcher readiness signal could not be delivered; the application will continue running.")

            deferred_started = time.perf_counter()
            try:
                # Yield to the real Qt event loop before kicking off any disk,
                # socket, bundle or page-preparation work.
                QTimer.singleShot(0, win.start_deferred_startup)
            except Exception:
                LOGGER.exception("Could not schedule deferred desktop startup tasks.")
            LOGGER.info(
                "Startup phase: deferred Home checks and global hotkeys queued in %.1f ms.",
                (time.perf_counter() - deferred_started) * 1000.0,
            )
            signal.signal(signal.SIGINT, lambda *_: QTimer.singleShot(0, app.quit))
            try:
                return app.exec()
            finally:
                try:
                    # The Qt close path already performs asynchronous shutdown.
                    # This is a final idempotent cleanup after app.exec() returns,
                    # when no GUI event loop remains to protect from blocking.
                    win.proxyWidget._stop_services_worker()
                except Exception:
                    LOGGER.exception("Error during final application shutdown cleanup.")
    except portalocker.exceptions.LockException:
        message = "TorProxy is already running. Close the existing instance first."
        if not notify_launcher("failed", message):
            QMessageBox.information(None, "TorProxy is already running", message)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
