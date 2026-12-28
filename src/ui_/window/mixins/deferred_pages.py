"""Main-window mixin for hotkey startup and lazy desktop-page lifecycle.

Window owns widget composition and runtime state; this mixin coordinates
background imports, idle-aware page preparation and activity status.
"""
from __future__ import annotations

from collections import deque
import importlib
import json
import logging
import time
from contextlib import nullcontext

from PySide6.QtCore import QThread, QThreadPool, QTimer, Qt
from PySide6.QtWidgets import QApplication, QWidget

from config import CONFIG
from torproxy.windows_performance import temporary_interactive_thread_priority
from ui_.worker.worker import Worker

logger = logging.getLogger("ui")


class DeferredPagesMixin:
    def set_activity_status(self, key: str, message: str, *, priority: int = 0) -> None:
        """Publish one named activity without erasing other concurrent work."""
        normalized_key = str(key or "").strip()
        normalized_message = str(message or "").strip()
        if not normalized_key:
            return
        if not normalized_message:
            self.clear_activity_status(normalized_key)
            return
        self._activity_status_sequence += 1
        self._activity_statuses[normalized_key] = (
            int(priority),
            self._activity_status_sequence,
            normalized_message,
        )
        self._refresh_activity_status()

    def clear_activity_status(self, key: str) -> None:
        """Remove only the activity owned by the completing operation."""
        normalized_key = str(key or "").strip()
        if normalized_key and normalized_key in self._activity_statuses:
            self._activity_statuses.pop(normalized_key, None)
            self._refresh_activity_status()

    def start_deferred_startup(self) -> None:
        """Start optional desktop services after the first Home frame is painted."""
        if self._deferred_startup_started:
            return
        self._deferred_startup_started = True
        start_proxy_deferred = getattr(self.proxyWidget, "start_deferred_startup", None)
        if callable(start_proxy_deferred):
            try:
                start_proxy_deferred()
            except Exception:
                logger.exception("Could not schedule the deferred system-tunnel status check.")
        # Secondary pages are warmed only after Home core preparation and the
        # optional startup workers finish. The preload queue remains idle-aware
        # and deliberately does not publish progress into the title bar.

    def _ensure_hotkey_manager(self):
        """Import and configure the optional global-hotkey backend on demand."""
        if self.hotkey_manager is None:
            from torproxy.hotkeys import HotkeyManager

            self.hotkey_manager = HotkeyManager(on_error=self.hotkey_error_signal.emit)
            self.hotkey_manager.register(
                "window_visibility",
                str(CONFIG["global_shortcut"]),
                lambda: self.toggle_visibility_signal.emit(),
            )
        return self.hotkey_manager

    def _start_hotkey_manager_async(self) -> None:
        """Initialize the global-hotkey backend away from the GUI thread."""
        if self._hotkey_start_worker is not None or getattr(self, "_closing", False):
            return
        self.set_activity_status(
            "startup.hotkeys", "Initializing keyboard shortcuts…", priority=10
        )
        manager = self._ensure_hotkey_manager()
        worker = Worker(manager.start)
        worker.signals.finished.connect(self._on_hotkey_manager_started)
        worker.signals.error.connect(self._on_hotkey_manager_start_failed)
        self._hotkey_start_worker = worker
        QThreadPool.globalInstance().start(worker)

    def _on_hotkey_manager_started(self, _result: str) -> None:
        self._hotkey_start_worker = None
        self.clear_activity_status("startup.hotkeys")
        # A close can race with the queued startup task. Stop again after the
        # backend confirms startup so no global shortcut survives application exit.
        manager = getattr(self, "hotkey_manager", None)
        if getattr(self, "_closing", False) and self.hotkey_manager is not None:
            self.hotkey_manager.stop()

    def _on_hotkey_manager_start_failed(self, error: str) -> None:
        self._hotkey_start_worker = None
        self.clear_activity_status("startup.hotkeys")
        logger.warning("Global hotkey initialization failed: %s", error)
        if not getattr(self, "_closing", False):
            self.hotkey_error_signal.emit(str(error))

    def _create_traffic_session_state(self):
        """Capture the initial traffic-counter baseline for this application run."""
        started_at = time.monotonic()
        try:
            directions = self.proxyWidget.traffic_direction_snapshot()
        except Exception:
            directions = {"upload": 0, "download": 0}
            logger.debug("Could not read initial traffic counters.", exc_info=True)
        return {
            "started_at": started_at,
            "last_sample_at": started_at,
            "last_directions": dict(directions),
            "session_upload": 0,
            "session_download": 0,
            "current_rate": 0.0,
            "peak_rate": 0.0,
            "samples": deque([(started_at, 0, 0, 0, 0.0)], maxlen=3600),
        }

    def _sample_traffic_session(self):
        """Sample cumulative counters even while Statistics is not open."""
        state = getattr(self, "_traffic_session_state", None)
        proxy_widget = getattr(self, "proxyWidget", None)
        if state is None or proxy_widget is None:
            return
        timestamp = time.monotonic()
        elapsed = timestamp - float(state["last_sample_at"])
        if elapsed < 0.75:
            return
        try:
            directions = proxy_widget.traffic_direction_snapshot()
        except Exception:
            logger.debug("Could not sample traffic counters.", exc_info=True)
            return
        previous = state["last_directions"]
        upload_delta = max(0, int(directions.get("upload", 0)) - int(previous.get("upload", 0)))
        download_delta = max(0, int(directions.get("download", 0)) - int(previous.get("download", 0)))
        transfer_delta = upload_delta + download_delta
        rate = transfer_delta / max(0.001, elapsed)
        state["session_upload"] += upload_delta
        state["session_download"] += download_delta
        state["current_rate"] = rate
        state["peak_rate"] = max(float(state["peak_rate"]), rate)
        state["samples"].append((timestamp, transfer_delta, upload_delta, download_delta, rate))
        state["last_sample_at"] = timestamp
        state["last_directions"] = dict(directions)

    def _build_deferred_page(self, index):
        """Construct one QWidget on the GUI thread after its loading surface paints."""
        if index == self.PAGE_SETTINGS:
            from ui_.window.setting_window import SettingWindow
            page = SettingWindow(self)
            self.settingWidget = page
            self.block_host_window = page.block_hosts_page
            self.exclude_host_window = page.exclude_hosts_page
        elif index == self.PAGE_BUNDLES:
            from ui_.window.updater_window import UpdaterWindow
            page = UpdaterWindow(self)
            self.updater_window = page
        elif index == self.PAGE_SYSTEM_TUNNEL:
            from ui_.window.tunnel_window import TunnelManagerWindow
            page = TunnelManagerWindow(self)
            self.tunnel_window = page
        elif index == self.PAGE_HELP:
            from ui_.window.shortcuts_window import ShortcutsWindow
            page = ShortcutsWindow(self)
            self.shortcutsWidget = page
        elif index == self.PAGE_STATISTICS:
            from ui_.window.statistics_window import StatisticsWindow
            page = StatisticsWindow(self.proxyWidget, self)
            self.statisticsWidget = page
        elif index == self.PAGE_CUSTOM_TOR:
            from ui_.window.tor_services_page import TorServicesPage
            page = TorServicesPage(self, app_window=self, management_only=True)
            self.customTorWidget = page
        elif index == self.PAGE_DEVELOPER_TOR:
            from ui_.window.onion_hosting_page import OnionHostingPage
            page = OnionHostingPage(self.proxyWidget, self)
            self.developerTorWidget = page
        elif index == self.PAGE_STATUS:
            from ui_.window.status_window import StatusWindow
            page = StatusWindow(self.proxyWidget, self)
            self.statusWidget = page
        else:
            raise ValueError(f"Unsupported deferred page index: {index}")
        return page

    def _ensure_page_created(self, index):
        """Return a ready page or its loading surface and queue one safe creation."""
        if not 0 <= index < self.stack.count():
            return None
        placeholder = self._page_placeholders.get(index)
        if placeholder is None:
            return self.stack.widget(index)

        self._request_deferred_page(index, prioritize=True)
        return placeholder

    def _request_deferred_page(self, index, *, prioritize=False):
        if index not in self._page_placeholders:
            return
        state = self._page_states.get(index)
        if state == "ready" or state == "failed":
            return
        if state == "loading":
            # A user can navigate to a page while its quiet warm-up constructor
            # is waiting for its turn. Promote that exact job to a visible load.
            if index == self._page_loading_index and self._page_loading_is_preload:
                self._page_loading_is_preload = False
                placeholder = self._page_placeholders.get(index)
                if placeholder is not None:
                    placeholder.set_loading()
                self.set_activity_status(
                    "page.load",
                    f"Loading {self._page_titles.get(index, 'page')}…",
                    priority=100,
                )
            return

        placeholder = self._page_placeholders.get(index)
        if placeholder is not None:
            placeholder.set_loading()
        self._page_states[index] = "queued"
        try:
            self._page_preload_queue.remove(index)
        except ValueError:
            pass
        if prioritize:
            try:
                self._page_load_queue.remove(index)
            except ValueError:
                pass
            self._page_load_queue.appendleft(index)
            self.set_activity_status(
                "page.load",
                f"Loading {self._page_titles.get(index, 'page')}…",
                priority=100,
            )
            # A quiet preload timer must not delay an explicit navigation.
            if self._page_load_timer.isActive():
                self._page_load_timer.stop()
        elif index not in self._page_load_queue:
            self._page_load_queue.append(index)
        self._schedule_deferred_page_load(0)

    def _schedule_deferred_page_load(self, delay_ms=180):
        """Schedule demand immediately, or warm one page only during idle time."""
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_page_preloading_paused", False)
            or self._page_loading_index is not None
            or self._page_load_timer.isActive()
            or self._page_build_timer.isActive()
        ):
            return
        if self._page_load_queue:
            self._page_load_timer.start(max(0, int(delay_ms)))
        elif self._deferred_page_preloading_started and self._page_preload_queue:
            self._page_load_timer.start(max(150, int(delay_ms)))

    def _resume_deferred_page_loading(self):
        """Resume queued navigation and arm quiet warm-up after Home is ready."""
        if getattr(self, "_closing", False):
            return
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        self._schedule_deferred_page_load(0)
        self._schedule_deferred_page_preloading(
            self._PAGE_PRELOAD_START_DELAY_MS
        )

    def _schedule_deferred_page_preloading(self, delay_ms=None):
        """Arm automatic page warm-up once core startup has completed."""
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_page_preloading_paused", False)
            or self._deferred_page_preloading_started
            or self._page_preload_start_timer.isActive()
        ):
            return
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        delay = (
            self._PAGE_PRELOAD_START_DELAY_MS
            if delay_ms is None
            else max(0, int(delay_ms))
        )
        self._page_preload_start_timer.start(delay)

    def _start_deferred_page_preloading(self):
        """Queue untouched pages without changing their visible placeholder state."""
        if getattr(self, "_closing", False):
            return
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        self._deferred_page_preloading_started = True
        queued = set(self._page_preload_queue)
        demanded = set(self._page_load_queue)
        for index in range(self.PAGE_SETTINGS, self.PAGE_STATUS + 1):
            if (
                index in self._page_placeholders
                and self._page_states.get(index) == "unloaded"
                and index not in queued
                and index not in demanded
            ):
                self._page_preload_queue.append(index)
        self._schedule_deferred_page_load(0)

    def _can_preload_deferred_page(self):
        """Return true only when startup is settled and the user has been idle."""
        if (
            getattr(self, "_closing", False)
            or getattr(self, "_page_preloading_paused", False)
            or not self._deferred_page_preloading_started
            or not self.isVisible()
            or self.isMinimized()
            or time.monotonic() - self._last_user_activity_at
            < self._PAGE_PRELOAD_IDLE_GRACE_SECONDS
        ):
            return False

        application = QApplication.instance()
        if application is None:
            return False
        try:
            if application.applicationState() != Qt.ApplicationState.ApplicationActive:
                return False
            if application.activeModalWidget() is not None:
                return False
            if application.activePopupWidget() is not None:
                return False
            if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
                return False
            if (
                QApplication.keyboardModifiers()
                != Qt.KeyboardModifier.NoModifier
            ):
                return False
        except RuntimeError:
            return False

        if getattr(self, "_native_move_loop_active", False):
            return False
        menu_bar = getattr(self, "menu_bar", None)
        if getattr(menu_bar, "_live_resize_active", False):
            return False

        proxy_widget = getattr(self, "proxyWidget", None)
        if proxy_widget is None:
            return False
        if (
            not getattr(proxy_widget, "_core_preparation_complete", True)
            or getattr(proxy_widget, "_core_preparation_busy", False)
            or getattr(proxy_widget, "_connect_operation_busy", False)
            or getattr(proxy_widget, "_stopping", False)
            or getattr(proxy_widget, "_disconnect_worker", None) is not None
            or getattr(proxy_widget, "_system_tunnel_busy", False)
        ):
            return False

        # Do not compete with the CPU-heavy Tor bootstrap transition. A stable,
        # already-connected session remains eligible after the normal idle gate.
        if getattr(proxy_widget, "running", False) and not getattr(
            proxy_widget, "connected", False
        ):
            return False

        return True

    def _retry_deferred_page(self, index):
        if index not in self._page_placeholders:
            return
        if self._page_states.get(index) != "failed":
            return
        placeholder = self._page_placeholders[index]
        placeholder.set_loading()
        self._page_states[index] = "queued"
        try:
            self._page_preload_queue.remove(index)
        except ValueError:
            pass
        try:
            self._page_load_queue.remove(index)
        except ValueError:
            pass
        self._page_load_queue.appendleft(index)
        self.set_activity_status(
            "page.load",
            f"Loading {self._page_titles.get(index, 'page')}…",
            priority=100,
        )
        if self._page_load_timer.isActive():
            self._page_load_timer.stop()
        self._schedule_deferred_page_load(0)

    def _load_next_deferred_page(self):
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            return
        if getattr(self, "_closing", False) or self._page_loading_index is not None:
            return

        is_preload = False
        index = None
        while self._page_load_queue:
            candidate = self._page_load_queue.popleft()
            if (
                candidate in self._page_placeholders
                and self._page_states.get(candidate) == "queued"
            ):
                index = candidate
                break

        if index is None and self._deferred_page_preloading_started:
            if not self._page_preload_queue:
                return
            if not self._can_preload_deferred_page():
                self._page_load_timer.start(self._PAGE_PRELOAD_RETRY_MS)
                return
            remaining = self._page_preload_next_allowed_at - time.monotonic()
            if remaining > 0:
                self._page_load_timer.start(max(200, int(remaining * 1000)))
                return
            while self._page_preload_queue:
                candidate = self._page_preload_queue.popleft()
                if (
                    candidate in self._page_placeholders
                    and self._page_states.get(candidate) == "unloaded"
                ):
                    index = candidate
                    is_preload = True
                    break

        if index is None:
            return

        self._page_loading_index = index
        self._page_loading_is_preload = is_preload
        self._page_states[index] = "loading"
        if not is_preload:
            self._page_placeholders[index].set_loading()
            self.set_activity_status(
                "page.load",
                f"Loading {self._page_titles.get(index, 'page')}…",
                priority=100,
            )

        # Importing page modules is ordinary Python work, so it runs on the
        # dedicated low-priority pool. QWidget constructors stay on the GUI
        # thread and are scheduled only after the module is ready.
        self._page_build_timer.start(0 if not is_preload else 35)

    def _deferred_page_module_spec(self, index):
        """Return the import target for a deferred page without constructing UI."""
        specs = {
            self.PAGE_SETTINGS: ("ui_.window.setting_window", "SettingWindow"),
            self.PAGE_BUNDLES: ("ui_.window.updater_window", "UpdaterWindow"),
            self.PAGE_SYSTEM_TUNNEL: ("ui_.window.tunnel_window", "TunnelManagerWindow"),
            self.PAGE_HELP: ("ui_.window.shortcuts_window", "ShortcutsWindow"),
            self.PAGE_STATISTICS: ("ui_.window.statistics_window", "StatisticsWindow"),
            self.PAGE_CUSTOM_TOR: ("ui_.window.tor_services_page", "TorServicesPage"),
            self.PAGE_DEVELOPER_TOR: ("ui_.window.onion_hosting_page", "OnionHostingPage"),
            self.PAGE_STATUS: ("ui_.window.status_window", "StatusWindow"),
        }
        try:
            return specs[index]
        except KeyError as exc:
            raise ValueError(f"Unsupported deferred page index: {index}") from exc

    def _import_deferred_page_module(self, index):
        """Import one page module off the GUI thread; never instantiate a QWidget."""
        module_name, class_name = self._deferred_page_module_spec(index)
        try:
            module = importlib.import_module(module_name)
            page_type = getattr(module, class_name, None)
            if not isinstance(page_type, type):
                raise ImportError(
                    f"Deferred page module {module_name!r} has no {class_name} widget class."
                )
            return json.dumps({"index": int(index), "ok": True})
        except Exception as exc:
            # Expected preload failures remain quiet until that page is actually
            # opened. The placeholder will expose a retry action on navigation.
            logger.debug(
                "Could not import deferred page %s in the background: %s",
                self._page_titles.get(index, index),
                exc,
            )
            return json.dumps({
                "index": int(index),
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            })

    def _prepare_active_deferred_page_module(self):
        """Start or reuse one low-priority page-module import."""
        index = self._page_loading_index
        if index is None or getattr(self, "_closing", False):
            return
        if self._page_import_worker is not None:
            return

        if index in self._page_import_errors:
            self._page_construct_timer.start(0)
            return

        if index in self._page_imported_indices:
            if self._page_loading_is_preload and not self._can_preload_deferred_page():
                self._requeue_active_deferred_preload()
                return
            self._page_construct_timer.start(
                35 if self._page_loading_is_preload else 0
            )
            return

        worker = Worker(self._import_deferred_page_module, index)
        worker.signals.finished.connect(self._on_deferred_page_module_imported)
        worker.signals.error.connect(self._on_deferred_page_module_import_failed)
        self._page_import_worker = worker
        self._page_importing_index = index
        self._page_import_pool.start(worker, int(QThread.Priority.LowPriority.value))

    def _on_deferred_page_module_imported(self, result):
        self._page_import_worker = None
        importing_index = self._page_importing_index
        self._page_importing_index = None
        try:
            payload = json.loads(str(result))
            if not isinstance(payload, dict):
                raise ValueError("Malformed deferred page import result.")
            completed_index = int(payload.get("index", importing_index))
        except (TypeError, ValueError, json.JSONDecodeError):
            completed_index = importing_index
            payload = {
                "ok": False,
                "error": "The background page import returned an invalid result.",
            }
        if completed_index is None:
            return
        if payload.get("ok"):
            self._page_imported_indices.add(completed_index)
            self._page_import_errors.pop(completed_index, None)
        else:
            self._page_import_errors[completed_index] = str(
                payload.get("error") or "Page module import failed."
            )

        if getattr(self, "_closing", False):
            return
        if self._page_loading_index != completed_index:
            if self._page_loading_index is not None:
                # A demand page may have taken the active slot while an older
                # import worker was finishing after a startup retry.
                self._page_build_timer.start(0)
            else:
                self._schedule_deferred_page_load(0)
            return
        if (
            self._page_loading_is_preload
            and not self._can_preload_deferred_page()
        ):
            self._requeue_active_deferred_preload()
            return
        self._page_construct_timer.start(
            35 if self._page_loading_is_preload else 0
        )

    def _on_deferred_page_module_import_failed(self, error):
        self._page_import_worker = None
        failed_index = self._page_importing_index
        self._page_importing_index = None
        if failed_index is None:
            return
        self._page_import_errors[failed_index] = str(
            error or "Page module import failed."
        )
        if getattr(self, "_closing", False):
            return
        if self._page_loading_index != failed_index:
            if self._page_loading_index is not None:
                self._page_build_timer.start(0)
            else:
                self._schedule_deferred_page_load(0)
            return
        self._page_construct_timer.start(0)

    def _requeue_active_deferred_preload(self):
        """Return a warm-up page to its quiet queue when user activity resumes."""
        index = self._page_loading_index
        if index is None:
            return
        self._page_states[index] = "unloaded"
        self._page_preload_queue.appendleft(index)
        self._page_loading_index = None
        self._page_loading_is_preload = False
        if self._page_load_queue:
            self._schedule_deferred_page_load(0)
        elif not self._page_load_timer.isActive():
            self._page_load_timer.start(self._PAGE_PRELOAD_RETRY_MS)

    def _construct_active_deferred_page(self):
        index = self._page_loading_index
        is_preload = bool(self._page_loading_is_preload)
        proxy_widget = getattr(self, "proxyWidget", None)
        if (
            proxy_widget is not None
            and not getattr(proxy_widget, "_core_preparation_complete", True)
        ):
            if index is not None:
                if is_preload:
                    self._page_states[index] = "unloaded"
                    self._page_preload_queue.appendleft(index)
                else:
                    self._page_states[index] = "queued"
                    self._page_load_queue.appendleft(index)
                self._page_loading_index = None
                self._page_loading_is_preload = False
            return
        if index is None:
            self._schedule_deferred_page_load(0)
            return
        if getattr(self, "_closing", False):
            self._page_loading_index = None
            self._page_loading_is_preload = False
            return

        # Re-check immediately before a synchronous QWidget constructor. User
        # activity during the background import cancels this warm-up attempt and
        # returns it to the quiet queue before any GUI-thread work begins.
        if is_preload and not self._can_preload_deferred_page():
            self._page_states[index] = "unloaded"
            self._page_preload_queue.appendleft(index)
            self._page_loading_index = None
            self._page_loading_is_preload = False
            if self._page_load_queue:
                self._schedule_deferred_page_load(0)
            else:
                self._page_load_timer.start(self._PAGE_PRELOAD_RETRY_MS)
            return

        placeholder = self._page_placeholders.get(index)
        if placeholder is None:
            self._page_loading_index = None
            self._page_loading_is_preload = False
            self._schedule_deferred_page_load(0)
            return

        if not is_preload:
            self.set_activity_status(
                "page.load",
                f"Loading {self._page_titles.get(index, 'page')}…",
                priority=100,
            )
        was_current = self.stack.currentWidget() is placeholder
        page = None
        page_load_started = time.perf_counter()
        try:
            module_error = self._page_import_errors.pop(index, None)
            if module_error:
                raise ImportError(module_error)

            # Imports are now cached by the worker. Only QWidget construction,
            # styling and stack insertion run synchronously on the GUI thread.
            priority_scope = (
                temporary_interactive_thread_priority("deferred-page-load")
                if not is_preload
                else nullcontext()
            )
            with priority_scope:
                page = self._build_deferred_page(index)
                if not isinstance(page, QWidget):
                    raise TypeError(
                        f"{self._page_titles.get(index, 'Page')} did not create a QWidget."
                    )
                # Style before inserting so a theme error cannot leave a partially
                # replaced stack entry or a stale page reference behind.
                self._ensure_page_theme(page)
                self.stack.removeWidget(placeholder)
                self.stack.insertWidget(index, page)
                # Reapply page-specific geometry after QStackedWidget reparents it.
                refresh_localized_geometry = getattr(
                    page, "refresh_localized_geometry", None
                )
                if callable(refresh_localized_geometry):
                    refresh_localized_geometry()
                    QTimer.singleShot(0, refresh_localized_geometry)
                self._page_placeholders.pop(index, None)
                self._page_states[index] = "ready"
                placeholder.set_ready()
                placeholder.deleteLater()
                if was_current:
                    self.stack.setCurrentWidget(page)
                    seasonal_overlay = getattr(self, "seasonal_effects_overlay", None)
                    if seasonal_overlay is not None and seasonal_overlay.isVisible():
                        seasonal_overlay.raise_()
                if index == self.PAGE_SETTINGS:
                    self._apply_pending_settings_navigation()
            elapsed_ms = (time.perf_counter() - page_load_started) * 1000.0
            if is_preload:
                logger.debug(
                    "Deferred page %s quietly preloaded in %.1f ms.",
                    self._page_titles.get(index, index),
                    elapsed_ms,
                )
                cooldown_ms = (
                    5000 if elapsed_ms >= 180.0
                    else 3000 if elapsed_ms >= 80.0
                    else self._PAGE_PRELOAD_GAP_MS
                )
                self._page_preload_next_allowed_at = (
                    time.monotonic() + cooldown_ms / 1000.0
                )
            else:
                logger.info(
                    "Deferred page %s loaded on demand in %.1f ms.",
                    self._page_titles.get(index, index),
                    elapsed_ms,
                )
        except Exception as exc:
            # Constructors and theme hooks may fail after allocating a QWidget.
            # Dispose of any unattached instance and clear its public references
            # so Retry always creates a fresh, internally consistent page.
            if isinstance(page, QWidget) and self.stack.indexOf(page) >= 0:
                self._page_placeholders.pop(index, None)
                self._page_states[index] = "ready"
                placeholder.set_ready()
                placeholder.deleteLater()
                if was_current:
                    self.stack.setCurrentWidget(page)
                    seasonal_overlay = getattr(self, "seasonal_effects_overlay", None)
                    if seasonal_overlay is not None and seasonal_overlay.isVisible():
                        seasonal_overlay.raise_()
            else:
                if isinstance(page, QWidget):
                    page.deleteLater()
                if self.stack.indexOf(placeholder) < 0:
                    self.stack.insertWidget(index, placeholder)
                if was_current:
                    self.stack.setCurrentWidget(placeholder)
                    seasonal_overlay = getattr(self, "seasonal_effects_overlay", None)
                    if seasonal_overlay is not None and seasonal_overlay.isVisible():
                        seasonal_overlay.raise_()
                if index == self.PAGE_SETTINGS:
                    self.settingWidget = None
                    self.block_host_window = None
                    self.exclude_host_window = None
                elif index == self.PAGE_BUNDLES:
                    self.updater_window = None
                elif index == self.PAGE_SYSTEM_TUNNEL:
                    self.tunnel_window = None
                elif index == self.PAGE_HELP:
                    self.shortcutsWidget = None
                elif index == self.PAGE_STATISTICS:
                    self.statisticsWidget = None
                elif index == self.PAGE_CUSTOM_TOR:
                    self.customTorWidget = None
                elif index == self.PAGE_DEVELOPER_TOR:
                    self.developerTorWidget = None
                elif index == self.PAGE_STATUS:
                    self.statusWidget = None
                self._page_states[index] = "failed"
                placeholder.set_error(f"{type(exc).__name__}: {exc}")
                if is_preload:
                    self._page_preload_next_allowed_at = time.monotonic() + 5.0
                    logger.debug(
                        "Could not quietly preload deferred page %s.",
                        self._page_titles.get(index, index),
                        exc_info=True,
                    )
                else:
                    logger.exception(
                        "Could not load deferred page %s.",
                        self._page_titles.get(index, index),
                    )
        finally:
            self._page_loading_index = None
            self._page_loading_is_preload = False
            next_queued_page = next(
                (
                    queued_index
                    for queued_index in self._page_load_queue
                    if queued_index in self._page_placeholders
                    and self._page_states.get(queued_index) == "queued"
                ),
                None,
            )
            if next_queued_page is None:
                self.clear_activity_status("page.load")
            else:
                self.set_activity_status(
                    "page.load",
                    f"Loading {self._page_titles.get(next_queued_page, 'page')}…",
                    priority=100,
                )
            self._update_global_state()
            self._schedule_deferred_page_load(0 if self._page_load_queue else 500)
