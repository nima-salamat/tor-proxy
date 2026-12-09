"""Lifecycle adapter for TorProxy's optional local HTTP proxy.

This component owns the HTTP listener and traffic-accounting worker. Tor
process supervision remains owned by :mod:`torproxy.tor_manager`.
"""
from __future__ import annotations

import logging
import threading
import time

from config import CONFIG
from proxy import ProxyHandler, ThreadedHTTPServer, worker_data_usage_tracker

logger = logging.getLogger(__name__)


class Runner:
    """Own the optional loopback HTTP proxy and traffic-accounting worker."""

    def __init__(
        self,
        port,
        tor_socks_port,
        app_window,
        *,
        config=None,
        server_factory=None,
        traffic_worker=None,
    ):
        self._config = CONFIG if config is None else config
        self._server_factory = ThreadedHTTPServer if server_factory is None else server_factory
        self._traffic_worker = (
            worker_data_usage_tracker if traffic_worker is None else traffic_worker
        )
        self.app_window = app_window
        self.port = int(port)
        self.tor_socks_port = int(tor_socks_port)
        self.server = None
        self.thread = None
        self.data_usage_tracker = None
        self.stop_data_usage_tracker_event = None
        try:
            self.http_enabled = bool(self._config["http_proxy_enabled"])
        except (KeyError, TypeError):
            self.http_enabled = True
        try:
            self.http_bind_all_interfaces = bool(self._config["http_proxy_bind_all_interfaces"])
        except (KeyError, TypeError):
            self.http_bind_all_interfaces = False
        self._started = False
        self._lifecycle_lock = threading.RLock()

    @property
    def is_running(self) -> bool:
        """Whether the HTTP listener thread is currently serving requests."""
        with self._lifecycle_lock:
            return bool(self.server is not None and self.thread is not None and self.thread.is_alive())

    def _start_http_listener(self) -> None:
        if self.server is not None:
            thread = self.thread
            shutdown_event = getattr(self.server, "shutdown_event", None)
            shutting_down = bool(shutdown_event is not None and shutdown_event.is_set())
            if thread is not None and thread.is_alive() and not shutting_down:
                return
            # Keep the old server registered until all handlers and resolver
            # workers have exited; never reuse its port while work remains.
            self._stop_http_listener()

        ProxyHandler.app_window = self.app_window
        bind_host = "0.0.0.0" if self.http_bind_all_interfaces else "127.0.0.1"
        server = self._server_factory(
            (bind_host, self.port),
            ProxyHandler,
            self.tor_socks_port,
            allow_remote=self.http_bind_all_interfaces,
        )
        thread = threading.Thread(target=server.serve_forever, name="torproxy-http-proxy", daemon=True)
        try:
            thread.start()
        except Exception:
            server.server_close()
            raise
        self.server = server
        self.thread = thread
        logger.warning(
            "HTTP proxy started on %s:%s; LAN access is %s and the listener has no authentication.",
            bind_host,
            self.port,
            "ENABLED" if self.http_bind_all_interfaces else "disabled",
        )

    def _stop_http_listener(self) -> None:
        server = self.server
        if server is None:
            return
        thread = self.thread
        # Signal handlers and close upstream dials before waiting for
        # serve_forever(); otherwise an idle CONNECT can keep a handler in
        # select() for the full relay idle timeout on Windows.
        begin_shutdown = getattr(server, "begin_shutdown", None)
        if callable(begin_shutdown):
            begin_shutdown()
        if thread is not None and thread.is_alive():
            server.shutdown()
        server.server_close()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5)
        if thread is not None and thread.is_alive():
            raise RuntimeError("HTTP listener is still active; shutdown is incomplete.")

        def active_http_work() -> tuple[int, int, int]:
            metrics = getattr(server, "client_metrics", None)
            if callable(metrics):
                metrics = metrics()
            if isinstance(metrics, dict):
                try:
                    clients = max(0, int(metrics.get("active_clients", 0) or 0))
                    operations = max(0, int(metrics.get("active_operations", 0) or 0))
                    resolvers = max(0, int(metrics.get("active_resolvers", 0) or 0))
                    connects_value = metrics.get("active_connects")
                    connects = (
                        max(0, int(connects_value or 0))
                        if connects_value is not None
                        else max(0, operations - resolvers)
                    )
                    return clients, connects, resolvers
                except (TypeError, ValueError):
                    return 0, 0, 0
            return 0, 0, 0

        deadline = time.monotonic() + 5.0
        active_clients, active_connects, active_resolvers = active_http_work()
        while (active_clients or active_connects) and time.monotonic() < deadline:
            time.sleep(0.05)
            active_clients, active_connects, active_resolvers = active_http_work()
        if active_clients or active_connects:
            raise RuntimeError(
                "Local HTTP proxy shutdown is incomplete; "
                f"{active_clients} client handler(s) and {active_connects} socket-owning connect worker(s) remain active."
            )
        if active_resolvers:
            # A DNS resolver may remain inside the OS resolver after its handler
            # was cancelled. It owns no listener or socket and cannot start a
            # connection after shutdown, so it must not block safe listener reuse.
            logger.info(
                "HTTP proxy listener closed with %d detached DNS resolver worker(s) still completing; "
                "no client handler or socket-owning connect operation remains.",
                active_resolvers,
            )
        self.server = None
        self.thread = None
        logger.info("Loopback HTTP proxy stopped.")

    def set_http_enabled(self, enabled: bool) -> str:
        """Apply the persisted preference immediately when a Tor session is active."""
        target = bool(enabled)
        with self._lifecycle_lock:
            previous = self.http_enabled
            self.http_enabled = target
            try:
                if self._started:
                    if target:
                        self._start_http_listener()
                    else:
                        self._stop_http_listener()
            except Exception:
                self.http_enabled = previous
                raise
            if target:
                if self.is_running:
                    return f"HTTP proxy listening at 127.0.0.1:{self.port}."
                return "HTTP proxy enabled; it will start with the next Tor connection."
            return "HTTP proxy disabled. Tor SOCKS and System Tunnel remain available."

    def set_http_bind_all_interfaces(self, enabled: bool) -> str:
        """Switch the HTTP listener between loopback and wildcard LAN binding."""
        target = bool(enabled)
        with self._lifecycle_lock:
            previous = self.http_bind_all_interfaces
            if target == previous:
                host = "0.0.0.0" if target else "127.0.0.1"
                return f"HTTP proxy is already bound to {host}:{self.port}."
            self.http_bind_all_interfaces = target
            try:
                if self._started and self.http_enabled:
                    self._stop_http_listener()
                    self._start_http_listener()
            except Exception:
                self.http_bind_all_interfaces = previous
                try:
                    if self._started and self.http_enabled and not self.is_running:
                        self._start_http_listener()
                except Exception:
                    logger.exception("Could not restore the previous HTTP proxy bind address.")
                raise
            host = "0.0.0.0" if target else "127.0.0.1"
            if target:
                return (
                    f"HTTP proxy is listening on {host}:{self.port}. "
                    "Any device that can reach this computer may use it; no proxy authentication is configured."
                )
            return f"HTTP proxy is restricted to this device at {host}:{self.port}."

    def start(self):
        with self._lifecycle_lock:
            try:
                self.http_enabled = bool(self._config["http_proxy_enabled"])
            except (KeyError, TypeError):
                self.http_enabled = True
            if self._started:
                if self.http_enabled:
                    self._start_http_listener()
                else:
                    self._stop_http_listener()
                return

            if self.http_enabled:
                self._start_http_listener()

            tracker = self.data_usage_tracker
            if tracker is None or not tracker.is_alive():
                self.stop_data_usage_tracker_event = threading.Event()
                tracker = threading.Thread(
                    target=self._traffic_worker,
                    args=(self.stop_data_usage_tracker_event,),
                    name="torproxy-traffic-accounting",
                    daemon=True,
                )
                try:
                    tracker.start()
                except Exception:
                    self.stop_data_usage_tracker_event = None
                    if self.server is not None:
                        try:
                            self._stop_http_listener()
                        except Exception:
                            logger.exception("Could not roll back HTTP listener after tracker startup failed.")
                    raise
                self.data_usage_tracker = tracker
            self._started = True
            if self.http_enabled:
                logger.info("Local HTTP proxy is enabled for the primary Tor session on 127.0.0.1:%s.", self.port)
            else:
                logger.info("Local HTTP proxy is disabled by Settings.")

    def stop(self):
        with self._lifecycle_lock:
            errors = []
            try:
                self._stop_http_listener()
            except Exception as exc:
                errors.append(f"HTTP listener: {exc}")

            tracker = self.data_usage_tracker
            stop_event = self.stop_data_usage_tracker_event
            if stop_event is not None:
                stop_event.set()
            if tracker is not None and tracker is not threading.current_thread():
                tracker.join(timeout=5)
            if tracker is not None and tracker.is_alive():
                errors.append("traffic-accounting worker is still active")

            if errors:
                raise RuntimeError(
                    "Local proxy shutdown is incomplete; " + " | ".join(errors)
                    + ". Service references were retained for safe recovery."
                )

            self.data_usage_tracker = None
            self.stop_data_usage_tracker_event = None
            self._started = False
            logger.info("Local proxy services stopped.")
