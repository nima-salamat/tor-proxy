"""Compatibility adapters backed by the supervised Tor manager and loopback proxy."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from config import BUNDLE_DIR, CONFIG, IS_WINDOWS
from proxy import ProxyHandler, ThreadedHTTPServer, route_host, worker_data_usage_tracker, _record_bytes as record_proxy_traffic
from torproxy.paths import user_directories
from torproxy.tor_manager import TorManager, TorManagerError, TorSettings, TorState
from torproxy.bridges import SUPPORTED_BRIDGE_TRANSPORTS, bridge_identity_fingerprint
from utils import resource_path
from torproxy.http_proxy_runner import Runner as _HttpProxyRunner

logger = logging.getLogger(__name__)


def _run_bounded_shutdown_tasks(
    items,
    callback,
    *,
    thread_name_prefix: str,
    parallel: bool = True,
):
    """Run bounded shutdown work in parallel, or synchronously when threads are unavailable."""
    selected = tuple(items)
    if not selected:
        return []
    if not parallel or len(selected) == 1:
        return [callback(item) for item in selected]
    with ThreadPoolExecutor(
        max_workers=min(4, len(selected)),
        thread_name_prefix=thread_name_prefix,
    ) as executor:
        return list(executor.map(callback, selected))


# Restart a backend only after a worker that was previously usable has
# failed several consecutive end-to-end egress checks. This avoids cycling
# Tor on one transient probe failure while still recovering a stuck instance.
TOR_BACKEND_RESTART_AFTER_FAILED_PROBES = 4
TOR_BACKEND_HEALTHY_STABILITY_SECONDS = 300.0


class Runner(_HttpProxyRunner):
    """Compatibility facade preserving the historical tor-module patch points."""

    def __init__(self, port, tor_socks_port, app_window):
        super().__init__(
            port,
            tor_socks_port,
            app_window,
            config=CONFIG,
            server_factory=ThreadedHTTPServer,
            traffic_worker=worker_data_usage_tracker,
        )


def probe_tor_socks(*args, **kwargs):
    """Load the health-probe implementation only when a Tor pool is checking readiness."""
    from torproxy.health import probe_tor_socks as implementation

    return implementation(*args, **kwargs)


def read_socks_gateway_credentials():
    """Load separate LAN SOCKS credentials only when that optional listener is requested."""
    from torproxy.socks_gateway_credentials import (
        read_socks_gateway_credentials as implementation,
    )

    return implementation()


def _bundle_root_for_path(path: Path, managed_root: Path) -> Path | None:
    """Return the managed bundle directory containing a path, if any."""
    try:
        resolved = path.resolve()
        if resolved == managed_root or managed_root not in resolved.parents:
            return None
        for parent in (resolved, *resolved.parents):
            if parent.parent == managed_root and parent.name.startswith("tor-expert-bundle-"):
                return parent
    except OSError:
        return None
    return None


def _verified_managed_bundles(managed_root: Path, *, verify: bool = True) -> list[Path]:
    """List managed Tor bundles, optionally deferring only the archive digest."""
    try:
        from updater import (
            get_own_bundles,
            get_packaged_bundles,
            get_version_by_bundle,
            tor_version_sort_key,
        )

        paths = list(dict.fromkeys(
            Path(item).resolve()
            for item in (
                *get_own_bundles(verify=verify),
                *get_packaged_bundles(verify=verify),
            )
        ))
        return sorted(
            paths,
            key=lambda item: tor_version_sort_key(get_version_by_bundle(item.name + ".tar.gz")),
            reverse=True,
        )
    except (ImportError, OSError, ValueError, RuntimeError):
        logger.exception("Could not resolve a verified managed Tor bundle.")
        return []


def _find_executable(
    candidate: str | os.PathLike[str] | None,
    *,
    verify_managed: bool = True,
) -> tuple[Path | None, Path | None]:
    """Resolve Tor without implicitly trusting arbitrary files inside the managed bundle directory."""
    managed_root = Path(resource_path(BUNDLE_DIR)).resolve()
    executable_name = "tor.exe" if IS_WINDOWS else "tor"

    def _usable(path: Path) -> bool:
        return path.is_file() and (os.name == "nt" or os.access(path, os.X_OK))

    if candidate:
        path = Path(candidate).expanduser()
        try:
            resolved = path.resolve()
        except OSError:
            return None, path
        managed_bundle = _bundle_root_for_path(resolved, managed_root)
        if resolved == managed_root or (managed_root in resolved.parents):
            # Managed content is never trusted from its filename alone. Strict mode
            # verifies the archive digest; Startup mode checks marker and layout only.
            verified = (
                _verified_managed_bundles(managed_root)
                if verify_managed
                else _verified_managed_bundles(managed_root, verify=False)
            )
            if managed_bundle is None or managed_bundle not in verified:
                logger.error(
                    "Selected managed Tor bundle is missing or has not passed the requested "
                    "metadata/integrity and structure checks."
                )
                return None, managed_bundle or resolved
            if resolved.is_file():
                expected = managed_bundle / "tor" / executable_name
                if resolved == expected and _usable(resolved):
                    return resolved, managed_bundle
                logger.error("Selected executable does not match the verified bundle layout.")
                return None, managed_bundle
            for executable in (
                managed_bundle / "tor" / executable_name,
                managed_bundle / executable_name,
            ):
                if _usable(executable):
                    return executable.resolve(), managed_bundle
            return None, managed_bundle
        if resolved.is_file():
            # An explicit external executable is a user-selected trust decision, not an
            # automatically discovered/downloaded bundle. Still validate that it can run.
            if _usable(resolved):
                parent = resolved.parent
                root = parent.parent if parent.name.lower() == "tor" else parent
                return resolved, root
            return None, resolved.parent
        if resolved.is_dir():
            candidates = [
                resolved / "tor" / executable_name,
                resolved / executable_name,
                resolved / "tor" / "tor",
                resolved / "tor" / "tor.exe",
            ]
            for executable in candidates:
                if _usable(executable):
                    root = resolved.parent if resolved.name.lower() == "tor" else resolved
                    return executable.resolve(), root
            return None, resolved
        return None, resolved

    # Do not auto-select merely because an old/unverified folder contains tor.exe.
    bundles = (
        _verified_managed_bundles(managed_root)
        if verify_managed
        else _verified_managed_bundles(managed_root, verify=False)
    )
    for bundle in bundles:
        for executable in (
            bundle / "tor" / executable_name,
            bundle / executable_name,
        ):
            if _usable(executable):
                return executable.resolve(), bundle
    return None, None


def inspect_tor_installation(candidate=None) -> dict[str, str | None]:
    """Inspect the selected Tor bundle without performing the connection-time integrity hash.

    This is safe to run during asynchronous desktop preparation. The full archive
    digest and platform validation remain mandatory in the connection preflight.
    """
    executable, root = _find_executable(candidate, verify_managed=False)
    return {
        "tor_path": str(executable) if executable is not None else None,
        "bundle_root": str(root) if root is not None else None,
    }


class TorRunner(QObject):
    """Bridge the old GUI contract to the new supervised TorManager."""
    log_message = Signal(str)
    service_failed = Signal(str)
    bridges_updated = Signal(str)
    bridge_usage_changed = Signal(object)

    def __init__(
        self,
        socks_port: int,
        contorl_port: int,
        dns_port: int,
        *,
        defer_path_discovery: bool = False,
    ):
        super().__init__()
        self.proc = None
        self.thread: threading.Thread | None = None
        self.socks_port = socks_port
        self.bridge = False
        self.bridges = ""
        self.bridge_mode = "direct"
        self.builtin_bridge = "snowflake"
        self._bridge_runtime_options: dict[str, object] | None = None
        self._builtin_bridge_config = None
        self._builtin_bridge_preset: str | None = None
        self.contorl_port = contorl_port  # retained misspelled attribute for old callers
        self.control_port = contorl_port
        self.dns_port = dns_port
        self.ExcludeNodes: list[str] = []
        self.ExitNodes: list[str] = []
        self.StrictNodes = 0
        try:
            self.MaxCircuitDirtiness = max(10, min(86400, int(CONFIG["MaxCircuitDirtiness"] or 600)))
        except (TypeError, ValueError):
            self.MaxCircuitDirtiness = 600
        try:
            self.NewCircuitPeriod = max(10, min(86400, int(CONFIG["NewCircuitPeriod"] or 60)))
        except (TypeError, ValueError):
            self.NewCircuitPeriod = 60
        self.Log = "notice"
        self.bridge_types = ["obfs4", "webtunnel", "snowflake"]
        self.tor_path: str | None = None
        self.lyrebird_path: str | None = None
        self.geoip_path: str | None = None
        self.geoip6_path: str | None = None
        self.path_set = False
        self.manager: TorManager | None = None
        self.app_window = None
        self._stopping = threading.Event()
        self._lifecycle_lock = threading.RLock()
        self._terminal_lock = threading.Lock()
        self._last_report: tuple[str, int | None, str] | None = None
        self._last_bridge_usage_report: tuple[object, ...] | None = None
        self._last_bridge_fingerprint_refresh = 0.0
        self._cached_active_bridge_fingerprints: set[str] = set()
        self._cached_active_bridge_fingerprints_by_instance: dict[int, set[str]] = {}
        self._bridge_fingerprints_initialized = False
        self._backend_managers: list[TorManager] = []
        self._backend_threads: list[threading.Thread] = []
        self._backend_start_locks: list[threading.Lock] = []
        self._backend_statuses: dict[int, str] = {}
        self._backend_errors: dict[int, str] = {}
        self._backend_progress: dict[int, int] = {}
        self._backend_messages: dict[int, str] = {}
        self._backend_health: dict[int, dict[str, object]] = {}
        self._backend_quality_windows: dict[int, NetworkQualityWindow] = {}
        self._backend_event_monitors: dict[int, TorEventMonitor] = {}
        try:
            self._backend_selection_mode = str(
                CONFIG.get("tor_backend_selection_mode", "balanced") or "balanced"
            ).strip().lower()
            if self._backend_selection_mode not in {"balanced", "latency"}:
                self._backend_selection_mode = "balanced"
        except Exception:
            self._backend_selection_mode = "balanced"
        self._pool_ever_healthy = False
        self._backend_ever_ready: set[int] = set()
        self._backend_ever_healthy: set[int] = set()
        self._backend_restart_attempts: dict[int, int] = {}
        self._backend_restart_at: dict[int, float] = {}
        self._backend_lock = threading.RLock()
        self._routing_fallback_active = False
        self._gateway: SocksFailoverGateway | None = None
        self._gateway_reconfigure_lock = threading.RLock()
        self._gateway_access_config: tuple[str, str, str] | None = None
        self._last_pool_ready_count = -1
        self._allocated_backend_ports: set[int] = set()
        self._bridge_distribution: BridgeDistribution | None = None
        self._verified_bridge_records: tuple[str, ...] = ()
        self.state = "STOPPED"
        self.last_error: str | None = None
        self._bundle_preflight_verified = False
        # Startup discovery checks only the saved marker and executable layout.
        # The Home controller may defer this filesystem work to its core-preparation
        # worker; strict archive verification always remains on the Connect path.
        if not defer_path_discovery:
            self.update_path(CONFIG["tor_path"], verify=False)

    def apply_prepared_installation(self, inspection: dict[str, str | None]) -> bool:
        """Apply a lightweight bundle inspection produced by a startup worker."""
        executable = inspection.get("tor_path")
        root_value = inspection.get("bundle_root")
        if not executable:
            self.tor_path = None
            self.lyrebird_path = None
            self.geoip_path = None
            self.geoip6_path = None
            self.path_set = False
            self._bundle_preflight_verified = False
            return False

        root = Path(root_value) if root_value else None
        self.tor_path = str(executable)
        self.geoip_path = str(root / "data" / "geoip") if root else None
        self.geoip6_path = str(root / "data" / "geoip6") if root else None
        self.lyrebird_path = (
            str(root / "tor" / "pluggable_transports" / ("lyrebird.exe" if IS_WINDOWS else "lyrebird"))
            if root else None
        )
        self.path_set = True
        # This is deliberately not a trust decision. Connect repeats strict
        # marker, platform and archive-digest validation before starting Tor.
        self._bundle_preflight_verified = False
        return True

    def set_backend_selection_mode(self, mode: str) -> None:
        """Apply the primary-pool backend policy without restarting Tor workers."""
        normalized = str(mode or "balanced").strip().lower()
        if normalized not in {"balanced", "latency"}:
            raise ValueError("Backend selection mode must be 'balanced' or 'latency'.")
        with self._backend_lock:
            self._backend_selection_mode = normalized
            gateway = self._gateway
        if gateway is not None:
            gateway.set_selection_mode(normalized)

    def _desired_socks_gateway_access(self) -> tuple[str, str, str]:
        """Resolve the Main SOCKS bind address and its separately stored LAN credentials."""
        if not bool(CONFIG.get("tor_socks_bind_all_interfaces", False)):
            return ("127.0.0.1", "", "")
        try:
            credentials = read_socks_gateway_credentials()
        except Exception as exc:
            raise TorManagerError(f"Could not load Main SOCKS gateway credentials: {exc}") from exc
        username = str(credentials.get("username", "") or "")
        password = str(credentials.get("password", "") or "")
        if not username or not password:
            raise TorManagerError(
                "Main SOCKS LAN access is enabled but no credentials are saved. "
                "Open Settings → Ports and generate or save a SOCKS username and password."
            )
        return ("0.0.0.0", username, password)

    def _build_socks_gateway(self, access: tuple[str, str, str]) -> SocksFailoverGateway:
        from torproxy.socks_gateway import SocksFailoverGateway

        host, username, password = access
        return SocksFailoverGateway(
            int(self.socks_port),
            self._ready_backend_endpoints,
            host=host,
            username=username,
            password=password,
            host_router=route_host,
            selection_mode=self._backend_selection_mode,
            traffic_recorder=record_proxy_traffic,
        )

    def reconfigure_socks_gateway(self) -> str:
        """Apply the saved loopback/LAN SOCKS exposure policy without restarting Tor workers."""
        with self._gateway_reconfigure_lock:
            if self._stopping.is_set():
                raise TorManagerError(
                    "The Main Tor gateway is stopping; change its access settings after it stops."
                )
            target = self._desired_socks_gateway_access()
            gateway = self._gateway
            if gateway is None or not gateway.running:
                self._gateway_access_config = target
                host = target[0]
                return (
                    f"Main SOCKS gateway will listen on {host}:{self.socks_port} "
                    "when the next Main Tor connection starts."
                )
            if target == self._gateway_access_config:
                return "Main SOCKS gateway access settings are already applied."

            previous = self._gateway_access_config or (str(gateway.host), "", "")
            try:
                gateway.stop()
            except Exception as exc:
                raise TorManagerError(
                    "The current Main SOCKS gateway did not stop cleanly; its settings were not changed. "
                    + str(exc)
                ) from exc

            try:
                if self._stopping.is_set():
                    raise TorManagerError("Main Tor is stopping; the SOCKS gateway change was cancelled.")
                replacement = self._build_socks_gateway(target)
                replacement.start()
            except Exception as exc:
                try:
                    gateway.start()
                    self._gateway = gateway
                    self._gateway_access_config = previous
                except Exception as restore_error:
                    self._gateway = gateway
                    detail = (
                        "Could not apply the new SOCKS gateway binding, and the previous listener "
                        f"could not be restored: {restore_error}"
                    )
                    self.state = "FAILED"
                    self.last_error = detail
                    raise TorManagerError(detail) from exc
                raise TorManagerError(
                    "Could not apply Main SOCKS gateway settings; the previous listener was restored: "
                    + str(exc)
                ) from exc

            self._gateway = replacement
            self._gateway_access_config = target
            if target[0] == "0.0.0.0":
                message = (
                    f"Main SOCKS gateway is listening on 0.0.0.0:{self.socks_port}; "
                    "remote clients must authenticate with the saved username and password. "
                    "Existing SOCKS sessions were closed to apply the change."
                )
            else:
                message = (
                    f"Main SOCKS gateway is restricted to 127.0.0.1:{self.socks_port}. "
                    "Existing SOCKS sessions were closed to apply the change."
                )
            self.log_message.emit(message)
            return message

    def _start_backend_event_monitor(self, index: int, manager: TorManager) -> None:
        """Attach aggregate ControlPort monitoring to the exact managed process."""
        with self._backend_lock:
            previous = self._backend_event_monitors.get(index)
            stopping = self._stopping.is_set()
        if stopping:
            return
        if previous is not None:
            try:
                previous.stop()
            except Exception:
                # Do not hide the old collector or create a duplicate monitor.
                logger.warning(
                    "Could not stop the previous Tor event monitor for instance %s; "
                    "the replacement monitor was not started.",
                    index + 1,
                    exc_info=True,
                )
                return
            with self._backend_lock:
                if self._backend_event_monitors.get(index) is previous:
                    self._backend_event_monitors.pop(index, None)

        settings = getattr(manager, "settings", None)
        process = getattr(manager, "process", None)
        control_port = getattr(settings, "control_port", None)
        identity_getter = getattr(manager, "process_identity_snapshot", None)
        expected_pid = None
        if callable(identity_getter):
            try:
                identity = identity_getter()
            except Exception:
                identity = {}
            if identity.get("alive") and identity.get("verified"):
                try:
                    candidate_pid = int(identity.get("pid"))
                    expected_pid = candidate_pid if candidate_pid > 0 else None
                except (TypeError, ValueError):
                    expected_pid = None
        # A systemd-run process is only the scope launcher; ControlPort reports
        # the Tor child PID. Never bind an event monitor to the wrapper PID.
        if expected_pid is None and not bool(getattr(settings, "isolate_in_cgroup", False)):
            candidate_pid = getattr(process, "pid", None)
            if type(candidate_pid) is int and candidate_pid > 0:
                expected_pid = candidate_pid
        if (
            type(control_port) is not int or not 1 <= control_port <= 65535
            or expected_pid is None
        ):
            logger.info(
                "Tor event monitor was not started for primary instance %s because its process identity is not verified.",
                index + 1,
            )
            return
        try:
            from torproxy.circuit_monitor import TorEventMonitor

            monitor = TorEventMonitor(
                control_port,
                expected_pid=expected_pid,
            )
            monitor.start()
        except Exception as exc:
            logger.info(
                "Tor event monitoring is unavailable for primary instance %s (%s).",
                index + 1,
                type(exc).__name__,
            )
            return

        with self._backend_lock:
            self._backend_event_monitors[index] = monitor
            stopping = self._stopping.is_set()
        if stopping:
            self._stop_backend_event_monitor(index)

    def _stop_backend_event_monitor(self, index: int) -> None:
        with self._backend_lock:
            monitor = self._backend_event_monitors.get(index)
        if monitor is None:
            return
        try:
            monitor.stop()
        except Exception:
            logger.warning(
                "Tor event monitor for instance %s is still active; its reference was retained.",
                index + 1,
                exc_info=True,
            )
            return
        with self._backend_lock:
            if self._backend_event_monitors.get(index) is monitor:
                self._backend_event_monitors.pop(index, None)

    def update_path(self, base_path=None, *, verify=True):
        executable, root = _find_executable(base_path, verify_managed=verify)
        if executable is None:
            self.path_set = False
            self.tor_path = None
            self.lyrebird_path = None
            self.geoip_path = None
            self.geoip6_path = None
            self._bundle_preflight_verified = False
            if base_path:
                logger.error("No compatible, structurally validated Tor executable was found under the selected path.")
            return False
        self.tor_path = str(executable)
        if root is not None:
            self.geoip_path = str(root / "data" / "geoip")
            self.geoip6_path = str(root / "data" / "geoip6")
            transport = root / "tor" / "pluggable_transports" / ("lyrebird.exe" if IS_WINDOWS else "lyrebird")
            self.lyrebird_path = str(transport)
        self.path_set = True
        self._bundle_preflight_verified = bool(verify)
        return True

    @staticmethod
    def _allocate_local_port(reserved: set[int], *, udp: bool = False) -> int:
        """Choose a free loopback port; DNSPort must be available over TCP and UDP."""
        udp_conflicts = 0
        tcp_conflicts = 0
        reserved_collisions = 0
        last_error = None

        for _attempt in range(64):
            failure_stage = "tcp"
            try:
                if udp:
                    # Select from the TCP ephemeral range first. On Windows,
                    # UDP and TCP exclusions are independent: a UDP-selected
                    # port can be excluded for TCP and fail with WinError 10013.
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp_probe:
                        tcp_probe.bind(("127.0.0.1", 0))
                        port = int(tcp_probe.getsockname()[1])
                        if port in reserved:
                            reserved_collisions += 1
                            continue

                        # Tor DNSPort uses the same numeric port for both
                        # protocols. Keep TCP reserved while checking UDP so
                        # the OS cannot hand this candidate to another process.
                        failure_stage = "udp"
                        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_probe:
                            udp_probe.bind(("127.0.0.1", port))
                        reserved.add(port)
                        return port

                else:
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp_probe:
                        tcp_probe.bind(("127.0.0.1", 0))
                        port = int(tcp_probe.getsockname()[1])
                        if port in reserved:
                            reserved_collisions += 1
                            continue
                        reserved.add(port)
                        return port

            except OSError as exc:
                last_error = exc
                if failure_stage == "udp":
                    udp_conflicts += 1
                else:
                    tcp_conflicts += 1

        if udp and udp_conflicts:
            # Windows maintains independent TCP and UDP excluded-port ranges.
            # When the TCP ephemeral allocator repeatedly chooses ports that
            # UDP cannot bind, try the inverse selection direction: reserve a
            # UDP-selected candidate first, then require TCP to share it.
            # Keep the UDP socket open while probing TCP to close the race.
            for _attempt in range(64):
                failure_stage = "udp"
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp_probe:
                        udp_probe.bind(("127.0.0.1", 0))
                        port = int(udp_probe.getsockname()[1])
                        if port in reserved:
                            reserved_collisions += 1
                            continue

                        failure_stage = "tcp"
                        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as tcp_probe:
                            tcp_probe.bind(("127.0.0.1", port))

                        reserved.add(port)
                        return port
                except OSError as exc:
                    last_error = exc
                    if failure_stage == "udp":
                        udp_conflicts += 1
                    else:
                        tcp_conflicts += 1

        detail = (
            f"UDP bind failures: {udp_conflicts}, TCP bind failures: {tcp_conflicts}, "
            f"already-reserved collisions: {reserved_collisions}"
        )
        if last_error is not None:
            detail += f"; last OS error: {type(last_error).__name__}: {last_error}"
        raise TorManagerError(
            "Could not allocate a distinct loopback listener port"
            + (" usable by both UDP and TCP" if udp else "")
            + f" after 64 attempts ({detail})."
        )

    def _snapshot_bridge_options(self) -> dict[str, object]:
        """Capture a stable bridge-mode snapshot for one Main Tor connection."""
        getter = getattr(CONFIG, "primary_bridge_options", None)
        if callable(getter):
            options = dict(getter())
        else:
            configured_mode = CONFIG.get("bridge_mode")
            if configured_mode in {"direct", "custom", "builtin"}:
                mode = str(configured_mode)
            else:
                mode = "custom" if bool(CONFIG.get("bridge", self.bridge)) else "direct"
            options = {
                "bridge_mode": mode,
                "bridge_transport": str(CONFIG.get("bridge_transport", "direct") or "direct")
                if mode == "custom" else "",
                "bridges_enabled": mode != "direct",
                "bridges": str(CONFIG.get("bridges", self.bridges) or "") if mode == "custom" else "",
                "builtin_bridge": str(CONFIG.get("builtin_bridge", self.builtin_bridge) or "snowflake")
                if mode == "builtin" else "",
            }

        mode = str(options.get("bridge_mode") or "direct")
        if mode not in {"direct", "custom", "builtin"}:
            raise TorManagerError(f"Unsupported primary Tor bridge mode: {mode}")
        return {
            "bridge_mode": mode,
            "bridge_transport": str(options.get("bridge_transport") or "") if mode == "custom" else "",
            "bridges_enabled": mode != "direct",
            "bridges": str(options.get("bridges") or "") if mode == "custom" else "",
            "builtin_bridge": str(options.get("builtin_bridge") or "snowflake")
            if mode == "builtin" else "",
        }

    def _current_bridge_mode(self) -> str:
        """Return the active launch snapshot, or the current saved mode when stopped."""
        if self._bridge_runtime_options is not None:
            return str(self._bridge_runtime_options["bridge_mode"])
        configured_mode = CONFIG.get("bridge_mode")
        if configured_mode in {"direct", "custom", "builtin"}:
            return str(configured_mode)
        return "custom" if self.bridge else "direct"

    def _make_manager(self, worker_index: int = 0) -> TorManager:
        if not self.path_set or not self.tor_path:
            self.update_path(CONFIG["tor_path"])
        if not self.path_set or not self.tor_path:
            raise TorManagerError(
                "No Tor executable is configured. Choose a trusted local Tor Expert Bundle in the updater."
            )

        dirs = user_directories()
        if not self._allocated_backend_ports:
            self._allocated_backend_ports = {int(self.socks_port), int(self.control_port)}
            if self.dns_port is not None:
                self._allocated_backend_ports.add(int(self.dns_port))
            proxy_port = getattr(getattr(self.app_window, "proxy", None), "port", None)
            if proxy_port:
                self._allocated_backend_ports.add(int(proxy_port))
            for profile in (CONFIG.get("tor_services", []) or []):
                if not isinstance(profile, dict):
                    continue
                for key in ("socks_port", "control_port", "dns_port"):
                    value = profile.get(key)
                    if type(value) is int and 1 <= value <= 65535:
                        self._allocated_backend_ports.add(value)
        reserved = self._allocated_backend_ports

        # The configured Tor SOCKS port is the stable gateway. Every Tor worker
        # gets its own private SOCKS listener behind that gateway.
        backend_socks_port = self._allocate_local_port(reserved)
        if worker_index == 0:
            control_port = int(self.control_port)
            dns_port = int(self.dns_port) if self.dns_port is not None else None
        else:
            control_port = self._allocate_local_port(reserved)
            dns_port = self._allocate_local_port(reserved, udp=True) if self.dns_port is not None else None

        if worker_index == 0:
            data_directory = dirs.data / "tor"
            log_path = dirs.logs / "tor.log"
        else:
            data_directory = dirs.data / "tor-workers" / f"instance-{worker_index + 1}"
            log_path = dirs.logs / "tor-workers" / f"instance-{worker_index + 1}.log"

        options = self._bridge_runtime_options
        if options is None:
            options = self._snapshot_bridge_options()
            self._bridge_runtime_options = options

        bridge_mode = str(options["bridge_mode"])
        bridges_enabled = bool(options["bridges_enabled"])
        bridge_text = str(options["bridges"])
        builtin_preset = str(options["builtin_bridge"] or "snowflake")
        builtin_config = None
        if bridge_mode == "builtin":
            if (
                self._builtin_bridge_config is None
                or self._builtin_bridge_preset != builtin_preset
            ):
                from torproxy.builtin_bridges import BuiltinBridgeError, load_builtin_bridge
                try:
                    self._builtin_bridge_config = load_builtin_bridge(
                        Path(self.tor_path),
                        builtin_preset,
                    )
                    self._builtin_bridge_preset = builtin_preset
                except BuiltinBridgeError as exc:
                    raise TorManagerError(str(exc)) from exc
            builtin_config = self._builtin_bridge_config

        return TorManager(TorSettings(
            executable=Path(self.tor_path),
            socks_port=backend_socks_port,
            control_port=control_port,
            dns_port=dns_port,
            data_directory=data_directory,
            log_path=log_path,
            geoip_path=Path(self.geoip_path) if self.geoip_path else None,
            geoip6_path=Path(self.geoip6_path) if self.geoip6_path else None,
            bridges_enabled=bridges_enabled,
            bridges=bridge_text,
            bridge_mode=bridge_mode,
            builtin_bridge=builtin_preset,
            builtin_bridge_config=builtin_config,
            bridge_source="main" if bridge_mode == "builtin" else bridge_mode,
            webtunnel_sni_imitation=str(CONFIG["webtunnel_sni_imitation"] or ""),
            webtunnel_use_default_tls=bool(CONFIG["webtunnel_use_default_tls"]),
            max_circuit_dirtiness_seconds=max(10, min(86400, int(self.MaxCircuitDirtiness))),
            new_circuit_period_seconds=max(10, min(86400, int(self.NewCircuitPeriod))),
        ))

    @staticmethod
    def _manager_process_liveness(manager: TorManager) -> tuple[bool, bool]:
        """Return (alive, verified) for the actual Tor child, not its launcher wrapper."""
        identity_getter = getattr(manager, "process_identity_snapshot", None)
        if callable(identity_getter):
            try:
                identity = identity_getter()
            except Exception:
                # Permission / OS inspection failure is not evidence of exit.
                # Fail closed: do not route through, replace, or forget this child.
                return True, False
            if isinstance(identity, dict) and identity:
                return bool(identity.get("alive")), bool(identity.get("verified"))

        # Legacy adapters may expose only the Popen handle. That handle is an
        # owned process reference in the current process; it is safer to rely on
        # it than to infer liveness from a PID found elsewhere.
        process = getattr(manager, "process", None)
        if process is None:
            return False, False
        try:
            return process.poll() is None, True
        except Exception:
            return True, False

    def _process_ready_managers(self) -> list[tuple[int, TorManager]]:
        """Return Tor processes that passed bootstrap and remain alive."""
        with self._backend_lock:
            managers = list(self._backend_managers)
            fallback = self.manager
            backend_statuses = dict(self._backend_statuses)
        if not managers and fallback is not None:
            managers = [fallback]
        ready = []
        for index, manager in enumerate(managers):
            # A backend marked FAILED is being safely stopped/replaced. Its
            # process may still answer OS liveness checks during that window,
            # but it must no longer receive traffic or control-plane commands.
            if backend_statuses.get(index) == "FAILED":
                continue
            state = getattr(manager, "state", None)
            state = str(getattr(state, "value", state)).lower().split(".")[-1]
            if state != "ready":
                continue

            identity_getter = getattr(manager, "process_identity_snapshot", None)
            if callable(identity_getter):
                try:
                    identity = identity_getter()
                except Exception:
                    # An OS-level inspection failure must not make this worker
                    # eligible for routing or identity-changing commands.
                    continue
                if identity:
                    if bool(identity.get("alive")) and bool(identity.get("verified")):
                        ready.append((index, manager))
                    continue

            # Compatibility for test doubles and legacy manager adapters that
            # do not implement persistent process-identity inspection.
            process = getattr(manager, "process", None)
            if process is None:
                continue
            try:
                if process.poll() is None:
                    ready.append((index, manager))
            except Exception:
                continue
        return ready

    def _healthy_managers(self) -> list[TorManager]:
        """Return usable workers ordered by their rolling end-to-end quality cost."""
        process_ready = self._process_ready_managers()
        if not process_ready:
            return []
        if not self._backend_managers:
            if str(self.state).upper() == "READY":
                return [manager for _index, manager in process_ready]
            return []
        with self._backend_lock:
            ranked = []
            for index, manager in process_ready:
                state = self._backend_health.get(index, {})
                if not bool(state.get("healthy", False)):
                    continue
                cost = state.get("quality_cost_ms")
                if cost is None:
                    cost = state.get("latency_ms")
                try:
                    score = max(0.0, float(cost)) if cost is not None else 750.0
                except (TypeError, ValueError, OverflowError):
                    score = 750.0
                ranked.append((score, manager))
        ranked.sort(key=lambda item: item[0])
        return [manager for _score, manager in ranked]

    def _ready_backend_endpoints(self) -> list[tuple[str, int, float | None]]:
        """Expose usable Tor SOCKS workers with their rolling quality cost."""
        usable: list[tuple[str, int, float | None]] = []
        fallback: list[tuple[str, int, float | None]] = []
        for index, manager in self._process_ready_managers():
            endpoint = ("127.0.0.1", int(manager.settings.socks_port))
            fallback.append((*endpoint, None))
            with self._backend_lock:
                health = dict(self._backend_health.get(index, {}))
            if health.get("healthy"):
                usable.append((
                    endpoint[0],
                    endpoint[1],
                    float(
                        health.get("quality_cost_ms")
                        if health.get("quality_cost_ms") is not None
                        else health.get("latency_ms")
                    ) if (
                        health.get("quality_cost_ms") is not None
                        or health.get("latency_ms") is not None
                    ) else None,
                ))

        # A READY Tor process has passed its authenticated ControlPort,
        # process-liveness and local SOCKS-listener checks. If all external
        # multi-target probes are temporarily unavailable, keep the gateway
        # available to try the requested destination through Tor SOCKS. This
        # fallback never opens a direct connection.
        use_fallback = not usable and bool(fallback)
        with self._backend_lock:
            previous_fallback = self._routing_fallback_active
            self._routing_fallback_active = use_fallback

        if use_fallback and not previous_fallback:
            logger.warning(
                "No primary Tor worker has passed the latest multi-target connectivity probes. "
                "Temporarily allowing %d bootstrap-ready Tor SOCKS backend(s) as a fallback; "
                "all destination traffic remains routed through Tor.",
                len(fallback),
            )
        elif usable and previous_fallback:
            logger.info(
                "One or more primary Tor SOCKS workers passed the multi-target probes again; "
                "routing has returned to the usable backend pool."
            )
        elif not fallback and previous_fallback:
            logger.error(
                "No primary Tor worker process remains READY; Tor SOCKS routing is unavailable."
            )

        return usable or fallback

    def _on_worker_status(self, index: int, manager: TorManager, state, progress, message) -> None:
        state_text = getattr(state, "value", str(state))
        normalized = str(state_text).upper().split(".")[-1]
        detail = " ".join(str(message or "").split())
        with self._backend_lock:
            self._backend_statuses[index] = normalized
            if progress is not None:
                try:
                    self._backend_progress[index] = max(0, min(100, int(progress)))
                except (TypeError, ValueError, OverflowError):
                    pass
            if detail:
                self._backend_messages[index] = detail
            if normalized == "FAILED":
                self._backend_errors[index] = detail or "Tor worker failed during startup."
                self._backend_health[index] = {
                    "healthy": False,
                    "latency_ms": None,
                    "consecutive_failures": 0,
                    "last_error": self._backend_errors[index],
                }
            elif normalized == "READY":
                self._backend_errors.pop(index, None)
                self._backend_ever_ready.add(index)
                self._backend_health.setdefault(index, {
                    "healthy": False,
                    "latency_ms": None,
                    "consecutive_failures": 0,
                    "last_error": "Waiting for an end-to-end Tor connectivity check.",
                })

        ready = self._healthy_managers()
        if ready:
            if self.manager not in ready:
                self.manager = ready[0]
            self.proc = getattr(self.manager, "process", None)
            self.state = "READY"
            self.last_error = None
            if self.app_window is not None:
                self.app_window.data.value = "100%"
        else:
            process_ready = self._process_ready_managers()
            pending = any(
                value in {"STARTING", "BOOTSTRAPPING"}
                for value in self._backend_statuses.values()
            )
            self.state = "BOOTSTRAPPING" if pending or process_ready else normalized
            if self.app_window is not None:
                if process_ready:
                    self.app_window.data.value = "Verifying Tor network access…"
                elif progress is not None and progress < 100:
                    self.app_window.data.value = f"{progress}%"

        self._publish_bridge_usage()
        if normalized == "READY":
            self.log_message.emit(
                f"Primary Tor instance {index + 1} completed bootstrap; checking real SOCKS connectivity."
            )
        elif normalized == "FAILED":
            self.log_message.emit(f"Primary Tor instance {index + 1} failed: {detail or 'startup error'}")
        elif progress is not None and normalized in {"BOOTSTRAPPING", "STARTING"}:
            self.log_message.emit(f"Primary Tor instance {index + 1}: {progress}% bootstrap.")

    def _probe_ready_backends(self) -> bool:
        """Probe each bootstrapped worker through its own SOCKS listener in parallel."""
        from torproxy.health import TorProbeResult
        from torproxy.network_quality import NetworkQualityWindow

        candidates = self._process_ready_managers()
        if not candidates or self._stopping.is_set():
            return False

        results: dict[int, TorProbeResult] = {}
        worker_count = max(1, min(4, len(candidates)))
        with ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix="torproxy-health-check",
        ) as executor:
            futures = {
                index: executor.submit(
                    probe_tor_socks,
                    int(manager.settings.socks_port),
                    timeout=8.0,
                )
                for index, manager in candidates
            }
            for index, future in futures.items():
                if self._stopping.is_set():
                    return False
                try:
                    # The multi-target probe performs the Tor Check request and,
                    # only when that API is unavailable, two bounded fallback
                    # requests. Keep the wait above the worst-case probe budget.
                    results[index] = future.result(timeout=22.0)
                except Exception as exc:
                    results[index] = TorProbeResult(
                        False,
                        detail=f"Tor connectivity probe failed ({type(exc).__name__}).",
                    )

        changed = []
        restart_requests: list[tuple[int, int]] = []
        with self._backend_lock:
            current_managers = list(self._backend_managers)
            for index, result in results.items():
                if index >= len(current_managers):
                    continue
                manager = dict(candidates).get(index)
                if current_managers[index] is not manager:
                    continue
                state = dict(self._backend_health.get(index, {}))
                was_healthy = bool(state.get("healthy", False))
                checked_at = time.monotonic()
                quality_window = self._backend_quality_windows.setdefault(
                    index, NetworkQualityWindow()
                )
                quality = quality_window.record(result)
                event_monitor = self._backend_event_monitors.get(index)
                event_snapshot = event_monitor.snapshot() if event_monitor is not None else None
                circuit_failure_ratio = (
                    event_snapshot.recent_circuit_failure_ratio
                    if event_snapshot is not None else None
                )
                or_connection_failure_ratio = (
                    event_snapshot.recent_or_connection_failure_ratio
                    if event_snapshot is not None else None
                )
                stream_sample_count = int(
                    getattr(event_snapshot, "recent_stream_sample_count", 0) or 0
                ) if event_snapshot is not None else 0
                stream_failure_ratio = (
                    getattr(event_snapshot, "recent_stream_transport_failure_ratio", None)
                    if event_snapshot is not None else None
                )
                circuit_penalty_ms = 0.0
                stream_failure_penalty_ms = 0.0
                if circuit_failure_ratio is not None:
                    circuit_penalty_ms += 250.0 * max(0.0, min(1.0, circuit_failure_ratio))
                if or_connection_failure_ratio is not None:
                    circuit_penalty_ms += 150.0 * max(
                        0.0, min(1.0, or_connection_failure_ratio)
                    )
                if stream_failure_ratio is not None and stream_sample_count >= 5:
                    # Only Tor-reported transport/path reasons contribute here;
                    # destination refusals and DNS failures are explicitly excluded.
                    stream_failure_penalty_ms = 180.0 * max(
                        0.0, min(1.0, float(stream_failure_ratio))
                    )
                quality_cost_ms = quality["quality_cost_ms"]
                if quality_cost_ms is not None:
                    quality_cost_ms += circuit_penalty_ms + stream_failure_penalty_ms
                # The restart threshold is checked for both healthy and failed
                # probes. A successful sample resets this cycle's failure count.
                failures = 0
                if result.healthy:
                    healthy_since = state.get("healthy_since")
                    if not was_healthy or not isinstance(healthy_since, (int, float)):
                        healthy_since = checked_at
                    sample_latency = (
                        max(0.0, float(result.latency_ms))
                        if result.latency_ms is not None else None
                    )
                    previous_latency = state.get("latency_ms")
                    if sample_latency is None:
                        latency = previous_latency
                    elif previous_latency is None:
                        latency = sample_latency
                    else:
                        latency = (
                            float(previous_latency) * 0.65
                            + sample_latency * 0.35
                        )
                    state.update({
                        "healthy": True,
                        "verified_tor": bool(result.verified_tor),
                        "latency_ms": latency,
                        "quality_cost_ms": quality_cost_ms,
                        "circuit_failure_ratio": circuit_failure_ratio,
                        "or_connection_failure_ratio": or_connection_failure_ratio,
                        "circuit_penalty_ms": circuit_penalty_ms,
                        "stream_transport_failure_ratio": stream_failure_ratio,
                        "stream_failure_sample_count": stream_sample_count,
                        "stream_failure_penalty_ms": stream_failure_penalty_ms,
                        "latency_p50_ms": quality["latency_p50_ms"],
                        "latency_p95_ms": quality["latency_p95_ms"],
                        "jitter_ms": quality["jitter_ms"],
                        "probe_failure_ratio": quality["failure_ratio"],
                        "probe_sample_count": quality["sample_count"],
                        "successful_targets": tuple(result.successful_targets),
                        "failed_targets": tuple(result.failed_targets),
                        "consecutive_failures": 0,
                        "healthy_since": healthy_since,
                        "last_error": "" if result.verified_tor else result.detail,
                        "last_check": checked_at,
                    })
                    self._backend_ever_healthy.add(index)
                    attempts = self._backend_restart_attempts.get(index, 0)
                    if (
                        attempts
                        and checked_at - float(healthy_since)
                        >= TOR_BACKEND_HEALTHY_STABILITY_SECONDS
                    ):
                        # A worker that has remained healthy for five minutes
                        # starts a fresh recovery budget for future outages.
                        self._backend_restart_attempts[index] = 0
                        self._backend_restart_at.pop(index, None)
                else:
                    failures = int(state.get("consecutive_failures", 0)) + 1
                    # Require two consecutive failed multi-target probe cycles
                    # before withdrawing a previously usable worker.
                    healthy = was_healthy and failures < 2
                    state.update({
                        "healthy": healthy,
                        "verified_tor": False,
                        "quality_cost_ms": quality_cost_ms,
                        "circuit_failure_ratio": circuit_failure_ratio,
                        "or_connection_failure_ratio": or_connection_failure_ratio,
                        "circuit_penalty_ms": circuit_penalty_ms,
                        "stream_transport_failure_ratio": stream_failure_ratio,
                        "stream_failure_sample_count": stream_sample_count,
                        "stream_failure_penalty_ms": stream_failure_penalty_ms,
                        "latency_p50_ms": quality["latency_p50_ms"],
                        "latency_p95_ms": quality["latency_p95_ms"],
                        "jitter_ms": quality["jitter_ms"],
                        "probe_failure_ratio": quality["failure_ratio"],
                        "probe_sample_count": quality["sample_count"],
                        "successful_targets": tuple(result.successful_targets),
                        "failed_targets": tuple(result.failed_targets),
                        "consecutive_failures": failures,
                        "healthy_since": None,
                        "last_error": result.detail,
                        "last_check": checked_at,
                    })
                self._backend_health[index] = state
                if (
                    failures >= TOR_BACKEND_RESTART_AFTER_FAILED_PROBES
                    and index in self._backend_ever_healthy
                    and self._backend_statuses.get(index) == "READY"
                ):
                    # Route withdrawal happens immediately; the supervisor's
                    # existing serialized stop/replacement path will reconcile
                    # the live process and its DataDirectory lock before relaunch.
                    self._backend_statuses[index] = "FAILED"
                    recovery_detail = (
                        f"Tor worker lost end-to-end network access after {failures} "
                        "consecutive health probes; scheduling a managed restart."
                    )
                    self._backend_errors[index] = recovery_detail
                    restart_requests.append((index, failures))
                if was_healthy != bool(state.get("healthy")):
                    changed.append((index, bool(state.get("healthy")), result))

        for index, failures in restart_requests:
            self.log_message.emit(
                f"Primary Tor instance {index + 1} failed {failures} consecutive "
                "egress checks; withdrawing it and scheduling a managed restart."
            )

        healthy = self._healthy_managers()
        if healthy:
            self._pool_ever_healthy = True
            if self.manager not in healthy:
                self.manager = healthy[0]
            self.proc = getattr(self.manager, "process", None)
            self.state = "READY"
            self.last_error = None
            if self.app_window is not None:
                self.app_window.data.value = "100%"
        elif self._process_ready_managers():
            self.proc = None
            self.state = "BOOTSTRAPPING"
            if self.app_window is not None:
                self.app_window.data.value = (
                    "Rechecking Tor network access…"
                    if self._pool_ever_healthy
                    else "Verifying Tor network access…"
                )

        for index, is_healthy, result in changed:
            if is_healthy:
                latency = result.latency_ms or 0.0
                verification = (
                    "Tor Check verified"
                    if result.verified_tor
                    else "independent HTTPS probes succeeded; Tor Check is unavailable"
                )
                self.log_message.emit(
                    f"Primary Tor instance {index + 1}: {verification} "
                    f"({latency:.0f} ms); it is available for new connections."
                )
            else:
                self.log_message.emit(
                    f"Primary Tor instance {index + 1} failed two consecutive multi-target "
                    "connectivity probes; new connections have been moved to remaining usable instances."
                )
        self._publish_bridge_usage()
        return bool(healthy)

    def _start_backend(self, index: int, manager: TorManager) -> None:
        if index >= len(self._backend_start_locks):
            return
        # Coordinate the gap between stop() and TorManager.start(): a late
        # worker must not clear TorManager's cancellation event and launch
        # another child after the application has begun shutting down.
        with self._backend_start_locks[index]:
            if self._stopping.is_set():
                return
            try:
                manager.start(
                    on_status=lambda state, progress, message: self._on_worker_status(
                        index, manager, state, progress, message
                    )
                )
                if not self._stopping.is_set():
                    self._start_backend_event_monitor(index, manager)
            except Exception as exc:
                # A cancelled startup is part of an orderly pool shutdown. Do
                # not let its expected exception become a backend failure.
                # Do not acquire _lifecycle_lock here: stop() holds it while
                # joining this worker, so doing so would deadlock shutdown.
                if self._stopping.is_set():
                    logger.debug(
                        "Primary Tor instance %s startup ended during pool shutdown.",
                        index + 1,
                        exc_info=True,
                    )
                    return
                with self._backend_lock:
                    if self._stopping.is_set():
                        return
                    self._backend_statuses[index] = "FAILED"
                    self._backend_errors[index] = str(exc)
                if not self._stopping.is_set():
                    self._on_worker_status(index, manager, TorState.FAILED, None, str(exc))

    def generate_torcc(self):
        """Preview the currently saved bridge settings, not a stale live-run snapshot."""
        previous_options = self._bridge_runtime_options
        self._bridge_runtime_options = self._snapshot_bridge_options()
        try:
            return self._make_manager().render_torrc()
        finally:
            self._bridge_runtime_options = previous_options

    def start(self):
        with self._lifecycle_lock:
            return self._start_locked()

    def _start_locked(self):
        if self.thread and self.thread.is_alive():
            return
        # Keep the strict integrity check on every launch path. The normal Home
        # flow performs it in _check_ports_worker; this guard protects other callers.
        if not self._bundle_preflight_verified:
            selected_path = self.tor_path or CONFIG["tor_path"]
            if not self.update_path(selected_path, verify=True):
                raise TorManagerError(
                    "A compatible Tor Expert Bundle must pass integrity and platform checks before Tor can start."
                )
        # Consume the one-launch preflight result. A later direct start must
        # validate again; the normal Home flow refreshes it in its Worker.
        self._bundle_preflight_verified = False
        with self._terminal_lock:
            self._stopping.clear()
        self._last_report = None
        self._last_bridge_usage_report = None
        self._last_bridge_fingerprint_refresh = 0.0
        self._cached_active_bridge_fingerprints = set()
        self._cached_active_bridge_fingerprints_by_instance = {}
        self._bridge_fingerprints_initialized = False
        self._last_pool_ready_count = -1
        self._bridge_distribution = None
        self._verified_bridge_records = ()
        # Settings may have changed since the previous connection.
        self._bridge_runtime_options = self._snapshot_bridge_options()
        self.bridge_mode = str(self._bridge_runtime_options["bridge_mode"])
        self.bridge = bool(self._bridge_runtime_options["bridges_enabled"])
        self.bridges = str(self._bridge_runtime_options["bridges"])
        self.builtin_bridge = str(self._bridge_runtime_options["builtin_bridge"] or "snowflake")
        self._builtin_bridge_config = None
        self._builtin_bridge_preset = None
        self._backend_managers = []
        self._backend_threads = []
        self._backend_start_locks = []
        self._backend_statuses = {}
        self._backend_errors = {}
        self._backend_progress = {}
        self._backend_messages = {}
        self._backend_health = {}
        self._routing_fallback_active = False
        self._pool_ever_healthy = False
        self._backend_ever_ready = set()
        self._backend_ever_healthy = set()
        self._backend_restart_attempts = {}
        self._backend_restart_at = {}
        self._allocated_backend_ports = {int(self.socks_port), int(self.control_port)}
        if self.dns_port is not None:
            self._allocated_backend_ports.add(int(self.dns_port))
        proxy_port = getattr(getattr(self.app_window, "proxy", None), "port", None)
        if proxy_port:
            self._allocated_backend_ports.add(int(proxy_port))
        # Keep manually configured independent profiles away from the primary
        # pool's dynamically allocated internal listener ports.
        for profile in (CONFIG.get("tor_services", []) or []):
            if not isinstance(profile, dict):
                continue
            for key in ("socks_port", "control_port", "dns_port"):
                value = profile.get(key)
                if type(value) is int and 1 <= value <= 65535:
                    self._allocated_backend_ports.add(value)
        self.last_error = None
        try:
            self.manager = self._make_manager(0)
            with self._gateway_reconfigure_lock:
                self._gateway_access_config = self._desired_socks_gateway_access()
                self._gateway = self._build_socks_gateway(self._gateway_access_config)
                self._gateway.start()
        except Exception as exc:
            self.state = "FAILED"
            self.last_error = str(exc)
            with self._gateway_reconfigure_lock:
                if self._gateway is not None:
                    try:
                        self._gateway.stop()
                    except Exception:
                        logger.exception("Could not clean up a failed SOCKS gateway startup.")
                    self._gateway = None
                self._gateway_access_config = None
            raise
        self.state = "STARTING"
        supervisor = threading.Thread(
            target=self._run,
            name="torproxy-primary-tor-pool",
            daemon=True,
        )
        self.thread = supervisor
        try:
            supervisor.start()
        except Exception as start_error:
            # No supervisor exists to own the resources if Thread.start fails.
            # Run the same bounded stop path now, and preserve any cleanup error.
            try:
                # The supervisor failed because the process could not create
                # another thread. Do not depend on ThreadPoolExecutor to clean
                # up the gateway and Tor manager in that same resource-starved
                # condition; execute every bounded shutdown step on this thread.
                self._stop_locked(parallel=False)
            except Exception as cleanup_error:
                detail = (
                    f"Could not start the primary Tor pool supervisor: {start_error}. "
                    f"Resource cleanup also failed: {cleanup_error}"
                )
                self.state = "FAILED"
                self.last_error = detail
                raise TorManagerError(detail) from cleanup_error
            self.state = "FAILED"
            self.last_error = f"Could not start the primary Tor pool supervisor: {start_error}"
            raise TorManagerError(self.last_error) from start_error
        logger.info("Primary Tor pool supervisor started behind the Main SOCKS gateway on port %s.", self.socks_port)

    @property
    def pool_health_snapshot(self) -> dict:
        """Return safe per-instance health and gateway capacity metadata."""
        gateway = self._gateway
        backend_metrics = gateway.backend_metrics if gateway is not None else {}
        gateway_sessions = (
            gateway.session_metrics
            if gateway is not None else
            {"active_sessions": 0, "max_sessions": 0, "rejected_sessions": 0}
        )
        with self._backend_lock:
            managers = list(self._backend_managers)
            statuses = dict(self._backend_statuses)
            health = {
                index: dict(value)
                for index, value in self._backend_health.items()
            }
            event_monitors = dict(self._backend_event_monitors)
            backend_progress = getattr(self, "_backend_progress", {})
            backend_messages = getattr(self, "_backend_messages", {})
            backend_errors = getattr(self, "_backend_errors", {})
            distribution = self._bridge_distribution
            active_by_instance = {
                int(index): set(fingerprints)
                for index, fingerprints in getattr(
                    self, "_cached_active_bridge_fingerprints_by_instance", {}
                ).items()
            }
            if not managers and self.manager is not None:
                managers = [self.manager]
            instances = []
            for index in range(len(managers)):
                state = health.get(index, {})
                worker_state = str(statuses.get(index, "stopped")).lower()
                healthy = bool(state.get("healthy", False)) and worker_state == "ready"
                failures = int(state.get("consecutive_failures", 0) or 0)
                if healthy and worker_state == "ready":
                    worker_state = "healthy"
                elif worker_state == "ready" and failures >= 2:
                    worker_state = "unhealthy"
                elif worker_state == "ready":
                    worker_state = "ready-checking"
                bridge_count = (
                    len(self._bridge_distribution.assignments[index])
                    if self._bridge_distribution is not None
                    and index < len(self._bridge_distribution.assignments)
                    else 0
                )
                settings = getattr(managers[index], "settings", None)
                endpoint = (
                    "127.0.0.1",
                    int(settings.socks_port),
                ) if settings is not None else None
                backend = backend_metrics.get(endpoint, {}) if endpoint is not None else {}
                cooldown_remaining = max(
                    0.0,
                    float(backend.get("cooldown_until", 0.0) or 0.0) - time.monotonic(),
                )
                monitor = event_monitors.get(index)
                circuit_metrics = (
                    vars(monitor.snapshot()) if monitor is not None else {}
                )
                manager = managers[index]
                identity_getter = getattr(manager, "process_identity_snapshot", None)
                identity_check_supported = callable(identity_getter)
                try:
                    identity = identity_getter() if identity_check_supported else {}
                except Exception:
                    identity = {"alive": True, "verified": False}
                identity_check_available = identity_check_supported and bool(identity)
                process = getattr(manager, "process", None)
                process_pid = identity.get("pid") if identity else None
                if process_pid is None and process is not None:
                    process_pid = getattr(process, "pid", None)
                process_alive = bool(identity.get("alive"))
                process_identity_verified = bool(identity.get("verified", False))
                if not identity and process is not None:
                    try:
                        process_alive = process.poll() is None
                    except Exception:
                        process_alive = True

                # A READY UI status or a successful earlier egress probe cannot
                # override a dead/unverified process identity. The systemd-run
                # wrapper is not the Tor daemon; trust its verified child record.
                if identity_check_available and worker_state in {
                    "ready", "healthy", "ready-checking", "unhealthy"
                }:
                    if process_alive and not process_identity_verified:
                        worker_state = "process-identity-unverified"
                        healthy = False
                    elif not process_alive:
                        worker_state = "failed"
                        healthy = False

                instances.append({
                    "index": index + 1,
                    "state": worker_state,
                    "pid": process_pid,
                    "process_alive": process_alive,
                    "process_identity_verified": process_identity_verified,
                    "healthy": healthy,
                    "verified_tor": bool(state.get("verified_tor", False)) and healthy,
                    "latency_ms": state.get("latency_ms"),
                    "latency_p50_ms": state.get("latency_p50_ms"),
                    "latency_p95_ms": state.get("latency_p95_ms"),
                    "jitter_ms": state.get("jitter_ms"),
                    "probe_failure_ratio": state.get("probe_failure_ratio"),
                    "quality_cost_ms": state.get("quality_cost_ms"),
                    "circuit_failure_ratio": state.get("circuit_failure_ratio"),
                    "or_connection_failure_ratio": state.get("or_connection_failure_ratio"),
                    "circuit_penalty_ms": state.get("circuit_penalty_ms"),
                    "stream_transport_failure_ratio": state.get("stream_transport_failure_ratio"),
                    "stream_failure_sample_count": state.get("stream_failure_sample_count", 0),
                    "stream_failure_penalty_ms": state.get("stream_failure_penalty_ms", 0.0),
                    "consecutive_failures": failures,
                    "bridge_count": bridge_count,
                    "bridges": self._bridge_status_cards(
                        distribution,
                        index,
                        active_by_instance.get(index, set()) if healthy else set(),
                    ),
                    "bootstrap_progress": max(
                        0, min(100, int(backend_progress.get(index, 0) or 0))
                    ),
                    "detail": str(
                        backend_errors.get(index)
                        or backend_messages.get(index, "")
                        or state.get("last_error", "")
                    ),
                    "active_connections": int(backend.get("active", 0) or 0),
                    "gateway_failures": int(backend.get("failures", 0) or 0),
                    "gateway_attempts": int(backend.get("connection_attempts", 0) or 0),
                    "gateway_connect_timeouts": int(backend.get("connect_timeouts", 0) or 0),
                    "gateway_handshake_failures": int(backend.get("socks_handshake_failures", 0) or 0),
                    "gateway_destination_rejections": int(backend.get("destination_rejections", 0) or 0),
                    "gateway_relay_upstream_errors": int(backend.get("relay_upstream_errors", 0) or 0),
                    "gateway_last_failure_kind": str(backend.get("last_failure_kind", "") or ""),
                    "cooldown_remaining_seconds": cooldown_remaining,
                    "circuit_metrics": circuit_metrics,
                })
            bridge_summary = (
                {
                    "unique_records": distribution.unique_records,
                    "unique_groups": distribution.unique_groups,
                    "shared_groups": distribution.shared_groups,
                    "instance_record_counts": distribution.instance_record_counts,
                }
                if distribution is not None else None
            )
        return {
            "ready_instances": sum(1 for item in instances if item["healthy"]),
            "total_instances": len(instances),
            "instances": instances,
            "bridge_distribution": bridge_summary,
            "gateway": gateway_sessions,
            "selection_mode": self._backend_selection_mode,
            "bridge_mode": self._current_bridge_mode(),
        }

    @staticmethod
    def _bridge_status_cards(
        distribution: BridgeDistribution | None,
        worker_index: int,
        active_fingerprints: set[str],
    ) -> list[dict[str, object]]:
        """Expose only safe bridge labels and endpoint hints for one worker."""
        if distribution is None or not 0 <= worker_index < len(distribution.assignments):
            return []
        cards = []
        for record in distribution.assignments[worker_index]:
            fields = str(record).split()
            if not fields:
                continue
            transport = (
                fields[0].casefold()
                if fields[0].casefold() in SUPPORTED_BRIDGE_TRANSPORTS
                else "bridge"
            )
            endpoint = fields[1] if transport != "bridge" and len(fields) > 1 else fields[0]
            try:
                fingerprint = bridge_identity_fingerprint(str(record))
            except (TypeError, ValueError):
                fingerprint = None
            cards.append({
                "transport": transport,
                "endpoint": endpoint,
                "fingerprint_hint": fingerprint[:8] if fingerprint else "",
                "active": bool(fingerprint and fingerprint in active_fingerprints),
            })
        return cards

    def _publish_bridge_usage(self, manager: TorManager | None = None):
        """Publish bridge identities from every healthy worker without exposing bridge records."""
        managers = self._healthy_managers()
        enabled = bool(self.bridge)
        ready = bool(managers)
        stopping = self._stopping.is_set()
        now = time.monotonic()
        with self._backend_lock:
            refresh_fingerprints = (
                enabled
                and not stopping
                and (
                    not self._bridge_fingerprints_initialized
                    or now - self._last_bridge_fingerprint_refresh >= 5.0
                )
            )
            active = set(self._cached_active_bridge_fingerprints)
            active_by_instance = {
                int(index): set(fingerprints)
                for index, fingerprints in self._cached_active_bridge_fingerprints_by_instance.items()
            }
        if refresh_fingerprints:
            refreshed: set[str] = set()
            refreshed_by_instance: dict[int, set[str]] = {}
            for current in managers:
                try:
                    fingerprints = set(current.get_active_bridge_fingerprints())
                    refreshed.update(fingerprints)
                    with self._backend_lock:
                        worker_index = next(
                            (
                                index for index, candidate in enumerate(self._backend_managers)
                                if candidate is current
                            ),
                            0,
                        )
                    refreshed_by_instance[worker_index] = fingerprints
                except Exception:
                    logger.debug("Could not resolve active bridge fingerprints for a Tor worker.", exc_info=True)
            with self._backend_lock:
                self._cached_active_bridge_fingerprints = refreshed
                self._cached_active_bridge_fingerprints_by_instance = refreshed_by_instance
                self._last_bridge_fingerprint_refresh = now
                self._bridge_fingerprints_initialized = True
                active = set(refreshed)
                active_by_instance = {
                    int(index): set(fingerprints)
                    for index, fingerprints in refreshed_by_instance.items()
                }
        elif not enabled:
            active.clear()
            active_by_instance.clear()
            with self._backend_lock:
                self._cached_active_bridge_fingerprints_by_instance = {}
        ready_count = len(managers)
        total_count = len(self._backend_managers) or (1 if self.manager is not None else 0)
        with self._backend_lock:
            distribution = self._bridge_distribution
            bridge_counts = (
                distribution.instance_record_counts if distribution is not None else ()
            )
            bridge_summary = (
                {
                    "unique_records": distribution.unique_records,
                    "unique_groups": distribution.unique_groups,
                    "shared_groups": distribution.shared_groups,
                    "instance_record_counts": distribution.instance_record_counts,
                }
                if distribution is not None else None
            )
            event_monitors = dict(self._backend_event_monitors)
            health_items_list = []
            instance_details = []
            for index, state in sorted(self._backend_health.items()):
                monitor = event_monitors.get(index)
                circuit_metrics = vars(monitor.snapshot()) if monitor is not None else {}
                circuit_signature = tuple(
                    sorted(
                        (key, value)
                        for key, value in circuit_metrics.items()
                        if key != "last_event_at"
                    )
                )
                quality_signature = tuple(
                    round(float(state[key]), 1) if state.get(key) is not None else None
                    for key in (
                        "latency_p50_ms", "latency_p95_ms", "jitter_ms",
                        "probe_failure_ratio", "quality_cost_ms",
                        "circuit_failure_ratio", "or_connection_failure_ratio",
                    )
                )
                health_items_list.append((
                    index,
                    str(self._backend_statuses.get(index, "stopped")).lower(),
                    bool(state.get("healthy", False)),
                    bool(state.get("verified_tor", False)),
                    int(state.get("consecutive_failures", 0) or 0),
                    bridge_counts[index] if index < len(bridge_counts) else 0,
                    quality_signature,
                    circuit_signature,
                ))
                instance_details.append({
                    "index": index + 1,
                    "state": (
                        "failed" if self._backend_statuses.get(index) == "FAILED" else
                        "healthy" if bool(state.get("healthy", False)) else
                        "unhealthy" if (
                            self._backend_statuses.get(index) == "READY"
                            and int(state.get("consecutive_failures", 0) or 0) >= 2
                        ) else
                        "ready-checking" if self._backend_statuses.get(index) == "READY" else
                        self._backend_statuses.get(index, "starting").lower()
                    ),
                    "healthy": bool(state.get("healthy", False))
                    and self._backend_statuses.get(index) == "READY",
                    "verified_tor": bool(state.get("verified_tor", False)),
                    "latency_ms": state.get("latency_ms"),
                    "latency_p50_ms": state.get("latency_p50_ms"),
                    "latency_p95_ms": state.get("latency_p95_ms"),
                    "jitter_ms": state.get("jitter_ms"),
                    "probe_failure_ratio": state.get("probe_failure_ratio"),
                    "quality_cost_ms": state.get("quality_cost_ms"),
                    "circuit_failure_ratio": state.get("circuit_failure_ratio"),
                    "or_connection_failure_ratio": state.get("or_connection_failure_ratio"),
                    "circuit_penalty_ms": state.get("circuit_penalty_ms"),
                    "consecutive_failures": int(state.get("consecutive_failures", 0) or 0),
                    "bridge_count": bridge_counts[index] if index < len(bridge_counts) else 0,
                    "circuit_metrics": circuit_metrics,
                })
            health_items = tuple(health_items_list)
        report = (
            enabled, ready, ready_count, total_count,
            tuple(sorted(active)), health_items,
            (
                bridge_summary["unique_records"],
                bridge_summary["unique_groups"],
                bridge_summary["shared_groups"],
                bridge_summary["instance_record_counts"],
            ) if bridge_summary is not None else None,
            self._backend_selection_mode,
        )
        if report == self._last_bridge_usage_report:
            return
        self._last_bridge_usage_report = report
        self.bridge_usage_changed.emit({
            "enabled": enabled,
            "ready": ready,
            "active_fingerprints": report[4],
            "ready_instances": ready_count,
            "total_instances": total_count,
            "instances": instance_details,
            "bridge_distribution": bridge_summary,
            "selection_mode": self._backend_selection_mode,
        })

    def _on_status(self, state, progress, message):
        state_text = getattr(state, "value", str(state))
        normalized_state = str(state_text).upper().split(".")[-1]
        self.state = normalized_state
        self._publish_bridge_usage(self.manager)
        if normalized_state != "FAILED":
            self.last_error = None
        elif message:
            self.last_error = str(message)
        detail = " ".join(str(message or "").split())
        report = (state_text, progress, detail)
        if report != self._last_report:
            self._last_report = report
            progress_text = f" ({progress}%)" if progress is not None else ""
            detail_text = f" — {detail}" if detail else ""
            self.log_message.emit(f"Tor state: {state_text}{progress_text}{detail_text}")
        if self.app_window is not None and progress is not None:
            if normalized_state == "READY" and progress >= 100:
                self.app_window.data.value = "100%"
            elif progress >= 100:
                # A log line can reach 100% before ControlPort identity and the
                # SOCKS listener are verified. Keep the UI in a verification
                # state until the READY event confirms both listeners.
                self.app_window.data.value = "Verifying Tor listeners…"
            else:
                self.app_window.data.value = f"{detail or 'Bootstrapping Tor…'} {progress}%"

    def _auto_prune_bridges_before_start(self, manager: TorManager) -> TorManager:
        """Verify a multi-bridge list without deleting anything on ambiguous outcomes."""
        if (
            not self.bridge
            or self._current_bridge_mode() != "custom"
            or not bool(CONFIG["auto_prune_bridges"])
            or self._stopping.is_set()
        ):
            return manager

        from torproxy.bridge_health import DEFAULT_MAX_WORKERS

        try:
            parsed = TorManager._parse_bridges(self.bridges)
        except Exception:
            # Keep ordinary Tor configuration validation as the authority.
            # Malformed records must not be rewritten by the health checker.
            self.log_message.emit("Automatic bridge checks skipped because the bridge list needs validation.")
            return manager
        if len({record for _kind, record in parsed}) < 2:
            return manager

        probe_workers = max(
            1,
            min(
                8,
                int(getattr(CONFIG, "bridge_probe_workers", DEFAULT_MAX_WORKERS) or DEFAULT_MAX_WORKERS),
            ),
        )
        self.log_message.emit(
            f"Checking {len(parsed)} unique bridge records concurrently "
            f"(up to {min(probe_workers, len(parsed))} workers). "
            "Each record is tested in an isolated temporary Tor process; bridge addresses are hidden from the event log."
        )
        if self.app_window is not None:
            self.app_window.data.value = "Checking bridges…"
        from torproxy.bridge_health import check_bridges

        reserved_ports = [self.socks_port, self.control_port, self.dns_port]
        reserved_ports.extend((manager.settings.socks_port, manager.settings.control_port, manager.settings.dns_port))
        proxy = getattr(self.app_window, "proxy", None)
        if proxy is not None:
            reserved_ports.append(getattr(proxy, "port", None))

        def report_progress(completed, total, _record, status):
            if status == "working":
                label = "completed bootstrap"
            elif status == "failed":
                label = "bridge-specific connection failure"
            elif status == "infrastructure":
                label = "local transport setup issue; keeping it"
            else:
                label = "not proven either way; keeping it"
            self.log_message.emit(f"Bridge probe finished {completed}/{total}: {label}.")
            if self.app_window is not None:
                # Keep the phase name visible while reporting the live count.
                # A bare "Bridge check N/M" replaced "Checking bridges…" after
                # the first completed probe and made the active task unclear.
                self.app_window.data.value = f"Checking bridges… ({completed}/{total})"

        try:
            result = check_bridges(
                manager.settings,
                timeout_seconds=30.0,
                max_workers=probe_workers,
                excluded_ports=(port for port in reserved_ports if port),
                cancel_event=self._stopping,
                on_result=report_progress,
            )
        except Exception as exc:
            logger.warning("Automatic bridge checks could not be completed (%s); keeping the original list.", type(exc).__name__)
            self.log_message.emit("Automatic bridge checks could not be completed; the original bridge list was preserved.")
            return manager

        if self._stopping.is_set():
            return manager
        # Resolve one launch snapshot before probing. If a valid custom list is
        # reduced below, update only this captured snapshot so the retry manager
        # cannot restore records that were just removed.
        if self._bridge_runtime_options is None:
            self._bridge_runtime_options = self._snapshot_bridge_options()
        self._verified_bridge_records = tuple(result.working)
        if result.issues:
            issue = result.issues[0]
            if issue == "transport_launch_failed":
                detail = (
                    "The isolated bridge checks could not launch Lyrebird. This is a local executable path/startup "
                    "problem, not evidence that the configured bridges are dead."
                )
            elif issue == "transport_runtime_incompatible":
                detail = (
                    "The isolated bridge checks found 'tls: CurvePreferences includes unsupported curve' in Lyrebird. "
                    "This is a transport/runtime compatibility error, not evidence that the bridges are dead."
                )
            elif issue == "transport_peer_handshake_inconclusive":
                detail = (
                    "The isolated bridge checks received a TLS handshake alert or an unrecognized peer reply. "
                    "This is inconclusive and is not enough to classify the bridge as offline."
                )
            elif issue.startswith("missing_transport:"):
                transport_name = issue.split(":", 1)[1]
                detail = (
                    f"The selected Tor bundle did not register the '{transport_name}' pluggable transport. "
                    "The result cannot be used to assess bridge availability."
                )
            else:
                detail = (
                    "The selected Tor bundle could not initialize its pluggable transport, so the bridge results "
                    "cannot be trusted."
                )
            if not result.working:
                self.log_message.emit(
                    detail + " Automatic cleanup was skipped; the entire original bridge list was preserved. "
                    "Continuing with Tor's normal startup, which will report any persistent bundle/runtime incompatibility."
                )
                if self.app_window is not None:
                    self.app_window.data.value = "Continuing Tor startup; bridge list preserved"
                # Do not let an isolated preflight error abort TorRunner before
                # the real Tor instance can try configured alternatives.
                return manager

            # At least one bridge completed bootstrap. Results for other records
            # that hit a local transport issue remain inconclusive and retained;
            # only separately confirmed dial failures may be removed below.
            self.log_message.emit(
                detail + " At least one bridge completed bootstrap, so only explicit failures from other records "
                "will be eligible for cleanup; inconclusive records remain saved."
            )
        if not result.working:
            self.log_message.emit(
                "No bridge completed bootstrap within the check timeout. This does not prove the bridges are dead; "
                "the original list was preserved. Check the selected Tor bundle, network access and Live Tor log."
            )
            return manager
        if not result.should_prune:
            self.log_message.emit("Bridge check complete. No confirmed-unusable bridges needed removal.")
            return manager

        retained = result.retained
        updated_bridges = "\n".join(retained)
        if not updated_bridges.strip():
            self.log_message.emit("Bridge cleanup was skipped because it produced an empty list.")
            return manager
        options = self._bridge_runtime_options or self._snapshot_bridge_options()
        expected_bridges = str(options.get("bridges") or self.bridges or "")
        selected_transport = str(
            options.get("bridge_transport")
            or CONFIG.get("bridge_transport", "direct")
            or "direct"
        )
        replace_custom = getattr(CONFIG, "replace_custom_bridges", None)
        try:
            if callable(replace_custom):
                saved = replace_custom(expected_bridges, selected_transport, updated_bridges)
                if not saved:
                    self.log_message.emit(
                        "Bridge cleanup was not saved because the active custom profile changed while checks were running. "
                        "The current saved bridge list was preserved."
                    )
                    return manager
            else:
                current_mode = CONFIG.get("bridge_mode", "custom")
                current_bridges = str(CONFIG.get("bridges", expected_bridges) or "")
                if current_mode != "custom" or current_bridges != expected_bridges:
                    self.log_message.emit(
                        "Bridge cleanup was not saved because the active custom profile changed while checks were running."
                    )
                    return manager
                CONFIG["bridges"] = updated_bridges
        except Exception as exc:
            logger.warning("Could not persist cleaned bridge list (%s); keeping it unchanged.", type(exc).__name__)
            self.log_message.emit("Bridge cleanup was not saved; the configured bridge list remains unchanged.")
            return manager

        removed_count = max(0, len(result.original) - len(retained))
        self.bridges = updated_bridges
        options["bridges"] = updated_bridges
        options["bridge_transport"] = selected_transport
        self._bridge_runtime_options = options
        self.bridges_updated.emit(updated_bridges)
        self.log_message.emit(
            f"Automatic bridge cleanup removed {removed_count} unresponsive bridge record(s); {len(retained)} were retained."
        )
        return self._make_manager()

    def _should_recheck_bridges_after_start_failure(self, manager: TorManager, error: Exception) -> bool:
        """Decide whether a failed real bootstrap warrants one fresh bridge check."""
        if (
            self._stopping.is_set()
            or not self.bridge
            or self._current_bridge_mode() != "custom"
            or not bool(CONFIG.get("auto_prune_bridges", False))
        ):
            return False

        error_text = str(error).lower()
        try:
            diagnostic = manager._recent_tor_log_detail(max_lines=30).lower()
        except Exception:
            diagnostic = ""
        combined = error_text + "\n" + diagnostic

        startup_timed_out = (
            "did not become ready within" in error_text
            or "startup timed out" in error_text
        )
        dial_failure_markers = (
            "connection refused",
            "actively refused",
            "timed out",
            "timeout",
            "i/o timeout",
            "no connection could be made",
            "failed to respond",
            "period of time",
            "wsarecv",
            "connection reset by peer",
            "forcibly closed by the remote host",
            "forcibly closed by remote host",
            "no such host",
            "server misbehaving",
            "name or service not known",
            "unexpected eof",
            "eof",
        )
        has_explicit_dial_failure = (
            "error dialing:" in combined
            and any(marker in combined for marker in dial_failure_markers)
        )
        # Recheck a failed endpoint even if Tor exited before the overall
        # bootstrap timeout. Do not run a probe wave for other early exits just
        # because an old log happens to contain unrelated diagnostic lines.
        if not startup_timed_out and not has_explicit_dial_failure and "error dialing:" not in error_text:
            return False
        if has_explicit_dial_failure:
            return True

        # A transport executable/registration/TLS-runtime problem is global.
        # Do not spend another full probe wave unless the same log also names
        # a separately identifiable dial failure.
        global_setup_errors = (
            "createprocessa() failed",
            "failed to start process",
            "failed at launch",
            "no configured transport called",
            "curvepreferences includes unsupported curve",
            "remote error: tls: illegal parameter",
            "tls: illegal parameter",
            "unrecognized reply",
            "transport_peer_handshake_inconclusive",
            "unknown pluggable transport",
            "clienttransportplugin",
        )
        if any(marker in combined for marker in global_setup_errors):
            return False

        # Tor may have tried every configured bridge yet failed to complete
        # bootstrap. A fresh isolated check can find a working alternative.
        return startup_timed_out

    def _start_with_bridge_recovery(self, manager: TorManager) -> TorManager:
        """Start Tor, then make one conservative cleanup/retry after a real bootstrap failure."""
        self.manager = manager
        try:
            manager.start(on_status=self._on_status)
            return manager
        except Exception as startup_error:
            if not self._should_recheck_bridges_after_start_failure(manager, startup_error):
                raise
            if self._stopping.is_set():
                raise

            # The first attempt has failed, but do not surface a terminal
            # Failed state while a guarded bridge-recovery attempt is running.
            self.state = "BOOTSTRAPPING"
            self.last_error = None
            self._publish_bridge_usage(manager)
            if self.app_window is not None:
                self.app_window.data.value = "Rechecking bridges…"
            self.log_message.emit(
                "Tor did not complete bootstrap. Rechecking configured bridges independently before deciding "
                "whether any record can safely be removed; the original list is preserved unless an alternative "
                "completes bootstrap."
            )
            replacement = self._auto_prune_bridges_before_start(manager)
            if replacement is manager:
                # Preserve the original startup failure when no alternative
                # passed verification and no reduced configuration was made.
                raise
            if self._stopping.is_set():
                raise TorManagerError("Tor startup was cancelled while checking bridge alternatives.")

            self.manager = replacement
            self.log_message.emit(
                "A working bridge alternative was verified and failed records were removed. Retrying Tor startup "
                "once with the reduced bridge list."
            )
            replacement.start(on_status=self._on_status)
            return replacement



    def _apply_bridge_assignment(
        self,
        manager: TorManager,
        worker_index: int,
        distribution: BridgeDistribution | None = None,
    ) -> None:
        """Apply the worker's stable custom-record shard before its Tor process starts."""
        if self._current_bridge_mode() != "custom":
            return
        assignment = distribution or self._bridge_distribution
        if assignment is None:
            return
        if not 0 <= worker_index < len(assignment.bridge_texts):
            raise TorManagerError("A Tor worker has no matching bridge assignment.")
        settings = getattr(manager, "settings", None)
        if settings is None or not hasattr(settings, "bridges"):
            raise TorManagerError(
                f"Primary Tor instance {worker_index + 1} does not expose bridge configuration."
            )
        bridge_text = assignment.bridge_texts[worker_index]
        if isinstance(settings, TorSettings):
            # TorSettings is frozen; the process has not started yet, so
            # replace only its bridge list while retaining its own ports
            # and isolated DataDirectory.
            manager.settings = replace(settings, bridges=bridge_text)
        else:
            # Keep the compatibility adapter friendly to lightweight test
            # managers without weakening the production TorSettings path.
            settings.bridges = bridge_text

    def _apply_bridge_distribution(self, managers: list[TorManager]) -> BridgeDistribution | None:
        """Partition the filtered bridge pool across isolated primary Tor workers.

        Records sharing an explicit bridge fingerprint stay in one group so
        alternate transport/configuration lines for the same bridge are not
        spread across separate Tor DataDirectories. When there are fewer
        distinct groups than workers, groups are intentionally shared rather
        than leaving a worker with no configured bridge.
        """
        if not self.bridge or self._current_bridge_mode() != "custom":
            # Official bundle presets are complete runtime configurations and
            # must not be split or passed through custom-list health pruning.
            self._bridge_distribution = None
            return None
        from torproxy.bridge_distribution import BridgeDistribution, distribute_bridge_records

        if not managers:
            raise TorManagerError("The primary Tor pool has no workers for bridge assignment.")

        distribution = distribute_bridge_records(
            self.bridges,
            len(managers),
            preferred_records=self._verified_bridge_records,
        )
        if distribution.unique_records == 0:
            raise TorManagerError(
                "Custom bridge mode is selected, but no valid manual Bridge records are saved. "
                "Choose Built-in Snowflake/Meek in Settings → Bridges, or paste at least one complete "
                "manual bridge record."
            )

        for index, manager in enumerate(managers):
            self._apply_bridge_assignment(manager, index, distribution)

        self._bridge_distribution = distribution
        counts = ", ".join(
            f"{index + 1}:{count}"
            for index, count in enumerate(distribution.instance_record_counts)
        )
        if distribution.shared_groups:
            self.log_message.emit(
                f"Bridge distribution: {distribution.unique_records} unique records across "
                f"{distribution.unique_groups} bridge groups and {len(managers)} Tor instances; "
                f"{distribution.shared_groups} bridge group(s) are shared because the pool is small or fewer verified "
                f"groups were available than instances. Per-instance record counts: {counts}."
            )
        else:
            self.log_message.emit(
                f"Bridge distribution: {distribution.unique_records} unique records across "
                f"{distribution.unique_groups} bridge groups and {len(managers)} Tor instances; "
                f"bridge groups are not shared between instances. Per-instance record counts: {counts}."
            )
        return distribution

    def _report_supervisor_failure(
        self,
        message: str,
        *,
        log_message: str | None = None,
    ) -> bool:
        """Publish a terminal pool failure only if it wins the Stop race."""
        # stop() sets _stopping while holding this same terminal lock. This
        # makes cancellation and failure publication mutually ordered: once
        # Stop wins, an in-flight supervisor iteration cannot emit service_failed.
        # Keep this lock separate from _lifecycle_lock because stop() holds the
        # latter while joining the supervisor and backend startup threads.
        with self._terminal_lock:
            if self._stopping.is_set():
                return False
            self.state = "FAILED"
            self.last_error = message
        self.log_message.emit(log_message or message)
        self.service_failed.emit(message)
        return True

    def _run(self):
        try:
            from torproxy.network_quality import NetworkQualityWindow

            manager = self.manager or self._make_manager(0)
            manager = self._auto_prune_bridges_before_start(manager)
            if self._stopping.is_set():
                return

            try:
                worker_count = max(1, min(4, int(CONFIG.get("primary_tor_instances", 1) or 1)))
            except (AttributeError, TypeError, ValueError):
                worker_count = 1
            managers = [manager]
            for worker_index in range(1, worker_count):
                managers.append(self._make_manager(worker_index))

            self._apply_bridge_distribution(managers)

            workers = [
                threading.Thread(
                    target=self._start_backend,
                    args=(index, current),
                    name=f"torproxy-primary-tor-{index + 1}",
                    daemon=True,
                )
                for index, current in enumerate(managers)
            ]
            with self._backend_lock:
                if self._stopping.is_set():
                    stop_before_start = True
                else:
                    stop_before_start = False
                    self.manager = manager
                    self._backend_managers = managers
                    self._backend_threads = workers
                    self._backend_start_locks = [threading.Lock() for _ in managers]
                    self._backend_statuses = {index: "STARTING" for index in range(len(managers))}
                    self._backend_errors = {}
                    self._backend_health = {
                        index: {
                            "healthy": False,
                            "verified_tor": False,
                            "latency_ms": None,
                            "quality_cost_ms": None,
                            "consecutive_failures": 0,
                            "last_error": "Waiting for multi-target Tor connectivity checks.",
                        }
                        for index in range(len(managers))
                    }
                    self._backend_quality_windows = {
                        index: NetworkQualityWindow() for index in range(len(managers))
                    }
                    self._backend_event_monitors = {}
                    self._pool_ever_healthy = False
                    self._backend_ever_ready = set()
                    self._backend_ever_healthy = set()
                    self._backend_restart_attempts = {index: 0 for index in range(len(managers))}
                    self._backend_restart_at = {}

            if stop_before_start:
                for current in managers:
                    try:
                        current.stop()
                    except Exception:
                        logger.debug("Primary Tor worker cleanup raced application shutdown.", exc_info=True)
                return

            # A concurrent stop may be issued after this snapshot; each worker
            # checks the shared cancellation event while holding its start lock.
            for worker in workers:
                if self._stopping.is_set():
                    break
                worker.start()

            next_health_probe = 0.0
            network_health_deadline: float | None = None
            while not self._stopping.wait(0.5):
                now = time.monotonic()
                if now >= next_health_probe:
                    if self._process_ready_managers():
                        self._probe_ready_backends()
                        ready_indexes = {
                            index for index, _manager in self._process_ready_managers()
                        }
                        with self._backend_lock:
                            first_failure_pending = any(
                                int(self._backend_health.get(index, {}).get("consecutive_failures", 0) or 0) == 1
                                for index in ready_indexes
                            )
                            unhealthy_present = any(
                                not bool(self._backend_health.get(index, {}).get("healthy", False))
                                for index in ready_indexes
                            )
                        interval = 5.0 if first_failure_pending else 10.0 if unhealthy_present else 20.0
                        next_health_probe = time.monotonic() + interval
                    else:
                        # Do not wait a full health interval while all Tor
                        # workers are still bootstrapping.
                        next_health_probe = now + 2.0
                # TorManager reports READY only after authenticated ControlPort
                # verification and a live SOCKS listener. Re-check the actual
                # Tor PID: systemd-run's Popen handle may exit while its scoped
                # Tor child is still alive and must remain eligible for routing.
                for index, current in enumerate(tuple(self._backend_managers)):
                    state_value = getattr(current, "state", None)
                    state_value = str(getattr(state_value, "value", state_value)).lower().split(".")[-1]
                    process_alive, process_verified = self._manager_process_liveness(current)
                    if state_value == "ready" and (not process_alive or not process_verified):
                        detail = (
                            "The managed Tor worker process exited unexpectedly."
                            if not process_alive else
                            "The Tor worker is alive but its process identity cannot be verified; it was removed from routing."
                        )
                        self._stop_backend_event_monitor(index)
                        try:
                            # Use the serialized public lifecycle API. It retains
                            # the DataDirectory lock and identity record if a live
                            # or unverifiable process cannot be safely stopped.
                            current.stop()
                        except Exception as cleanup_error:
                            detail += " Cleanup failed: " + str(cleanup_error)
                        current.state = TorState.FAILED
                        current.last_error = detail
                        with self._backend_lock:
                            self._backend_statuses[index] = "FAILED"
                            self._backend_errors[index] = detail
                            health = dict(self._backend_health.get(index, {}))
                            health.update({
                                "healthy": False,
                                "last_error": detail,
                                "consecutive_failures": max(
                                    2, int(health.get("consecutive_failures", 0) or 0)
                                ),
                            })
                            self._backend_health[index] = health
                        self._publish_bridge_usage()
                        self.log_message.emit(
                            f"Primary Tor instance {index + 1} was removed from the failover pool: {detail}"
                        )

                # A worker that was once healthy may be replaced after an
                # unexpected exit. Never endlessly retry initial failures:
                # shared bundle/transport problems can affect every instance.
                now = time.monotonic()
                restart_scheduled = False
                for index, current in enumerate(tuple(self._backend_managers)):
                    with self._backend_lock:
                        was_ready = index in self._backend_ever_ready
                        attempts = self._backend_restart_attempts.get(index, 0)
                        retry_at = self._backend_restart_at.get(index)
                        state_value = self._backend_statuses.get(index, "")
                    worker = self._backend_threads[index] if index < len(self._backend_threads) else None
                    if (
                        (was_ready or bool(self._healthy_managers()))
                        and state_value == "FAILED"
                        and worker is not None
                        and not worker.is_alive()
                        and attempts < 3
                    ):
                        if retry_at is None:
                            retry_at = now + min(5 * (2 ** attempts), 60)
                            with self._backend_lock:
                                self._backend_restart_at[index] = retry_at
                            self.log_message.emit(
                                f"Primary Tor instance {index + 1} will be restarted after an unexpected exit."
                            )
                        if now >= retry_at and not self._stopping.is_set():
                            # A failed startup may have left a Tor child or its
                            # DataDirectory lock alive. Reconcile that exact
                            # manager before reusing its state path.
                            self._stop_backend_event_monitor(index)
                            try:
                                current.stop()
                            except Exception as cleanup_error:
                                process_alive, process_verified = self._manager_process_liveness(current)
                                lock_handle = getattr(current, "_data_directory_lock_handle", None)
                                if process_alive or not process_verified or lock_handle is not None:
                                    with self._backend_lock:
                                        self._backend_restart_attempts[index] = 3
                                        self._backend_errors[index] = (
                                            f"Previous worker could not be stopped safely: {cleanup_error}"
                                        )
                                    self.log_message.emit(
                                        f"Primary Tor instance {index + 1} will not be replaced because "
                                        "its previous process or DataDirectory lock is still active."
                                    )
                                    continue
                            try:
                                replacement = self._make_manager(index)
                                # A supervised replacement must preserve its
                                # original shard instead of restoring the full
                                # master bridge list to every process.
                                self._apply_bridge_assignment(replacement, index)
                            except Exception as exc:
                                with self._backend_lock:
                                    self._backend_restart_attempts[index] = attempts + 1
                                    self._backend_restart_at[index] = now + min(5 * (2 ** (attempts + 1)), 60)
                                    self._backend_errors[index] = str(exc)
                                self.log_message.emit(
                                    f"Could not recreate primary Tor instance {index + 1}: {exc}"
                                )
                            else:
                                retry_thread = threading.Thread(
                                    target=self._start_backend,
                                    args=(index, replacement),
                                    name=f"torproxy-primary-tor-{index + 1}-restart-{attempts + 1}",
                                    daemon=True,
                                )
                                with self._backend_lock:
                                    if self._stopping.is_set():
                                        restart_scheduled = False
                                        continue
                                    self._backend_managers[index] = replacement
                                    self._backend_threads[index] = retry_thread
                                    self._backend_restart_attempts[index] = attempts + 1
                                    self._backend_restart_at.pop(index, None)
                                    self._backend_statuses[index] = "STARTING"
                                    self._backend_health[index] = {
                                        "healthy": False,
                                        "verified_tor": False,
                                        "latency_ms": None,
                                        "quality_cost_ms": None,
                                        "consecutive_failures": 0,
                                        "last_error": "Tor worker restarted; waiting for fresh multi-target probes.",
                                    }
                                    self._backend_quality_windows[index] = NetworkQualityWindow()
                                    retry_thread.start()
                                self.log_message.emit(
                                    f"Restarting primary Tor instance {index + 1} "
                                    f"(attempt {attempts + 1}/3)."
                                )
                                restart_scheduled = True
                        else:
                            restart_scheduled = True
                    elif was_ready and state_value in {"STARTING", "BOOTSTRAPPING"}:
                        restart_scheduled = True

                ready = self._healthy_managers()
                if ready:
                    if self.manager not in ready:
                        self.manager = ready[0]
                    self.proc = getattr(self.manager, "process", None)
                    self.state = "READY"
                    self.last_error = None
                    self._publish_bridge_usage()
                    if len(ready) != self._last_pool_ready_count:
                        self._last_pool_ready_count = len(ready)
                        self.log_message.emit(
                            f"Primary Tor failover pool: {len(ready)}/{len(managers)} instances ready. "
                            "New connections are routed only to healthy instances."
                        )
                    if self.app_window is not None:
                        self.app_window.data.value = "100%"
                else:
                    self.proc = None
                    startup_pending = (
                        any(worker.is_alive() for worker in self._backend_threads)
                        or restart_scheduled
                    )
                    process_ready = self._process_ready_managers()
                    if process_ready:
                        if startup_pending:
                            # Do not let a slow secondary bootstrap worker get
                            # overtaken by the network-verification deadline.
                            self.state = "BOOTSTRAPPING"
                            if self.app_window is not None:
                                self.app_window.data.value = "Connecting remaining Tor instances…"
                        elif self._pool_ever_healthy:
                            # A network outage is not a dead Tor process. Keep
                            # probing and leave the stable gateway in place so
                            # it can resume automatically when a worker recovers.
                            self.state = "BOOTSTRAPPING"
                            if self.app_window is not None:
                                self.app_window.data.value = "Rechecking Tor network access…"
                        else:
                            if network_health_deadline is None:
                                network_health_deadline = time.monotonic() + 90.0
                            if time.monotonic() < network_health_deadline:
                                self.state = "BOOTSTRAPPING"
                                if self.app_window is not None:
                                    self.app_window.data.value = "Verifying Tor network access…"
                            else:
                                details = []
                                with self._backend_lock:
                                    health = {
                                        index: dict(value)
                                        for index, value in self._backend_health.items()
                                    }
                                for index, _current in process_ready:
                                    detail = str(
                                        health.get(index, {}).get(
                                            "last_error",
                                            "Tor Check did not confirm network access.",
                                        )
                                    )
                                    details.append(f"instance {index + 1}: {detail}")
                                message = (
                                    "Tor bootstrapped, but none of the primary instances passed "
                                    "the multi-target SOCKS connectivity checks. The connection "
                                    "was not marked as connected. "
                                    + " | ".join(details)
                                )
                                self._report_supervisor_failure(message)
                                return
                    elif startup_pending:
                        self.state = "BOOTSTRAPPING"
                        if self.app_window is not None:
                            self.app_window.data.value = "Connecting Tor instances…"
                    else:
                        details = []
                        with self._backend_lock:
                            errors = dict(self._backend_errors)
                        for index in range(len(self._backend_managers)):
                            detail = errors.get(index, "No healthy Tor process remained.")
                            details.append(f"instance {index + 1}: {detail}")
                        message = (
                            "All primary Tor instances failed before a verified network connection "
                            "could be established. " + " | ".join(details)
                        )
                        self._report_supervisor_failure(message)
                        return
        except Exception as exc:
            message = str(exc)
            if self._report_supervisor_failure(
                message,
                log_message=f"Primary Tor pool failed: {message}",
            ):
                logger.exception("Failed to start or supervise the primary Tor pool.")
        finally:
            if self._stopping.is_set():
                self.proc = None

    def request_new_identity_report(self) -> dict[str, object]:
        """Request NEWNYM from every live, bootstrap-ready primary Tor instance.

        Do not use the traffic-routing health filter here: a worker can be READY
        and have a healthy authenticated ControlPort before it has passed its
        first external connectivity probe. Identity rotation is a control-plane
        operation and must reach every running instance, not only routing winners.
        """
        ready = self._process_ready_managers()
        if (
            not ready
            and not self._backend_managers
            and self.manager is not None
            and str(self.state).upper() == "READY"
        ):
            # Preserve the legacy single-instance adapter contract. Production
            # TorManager instances still validate READY state and ControlPort.
            process = getattr(self.manager, "process", None)
            if process is None or getattr(process, "poll", lambda: 0)() is None:
                ready = [(0, self.manager)]

        if not ready:
            raise TorManagerError("Tor is not ready; no live primary instance can accept NEWNYM.")

        def request_one(item: tuple[int, TorManager]) -> dict[str, object]:
            index, manager = item
            try:
                wait = max(0.0, float(manager.request_new_identity()))
                if wait > 0:
                    return {
                        "instance": index + 1,
                        "status": "rate_limited",
                        "retry_after": wait,
                        "error": "",
                    }
                return {
                    "instance": index + 1,
                    "status": "accepted",
                    "retry_after": 0.0,
                    "error": "",
                }
            except Exception as exc:
                return {
                    "instance": index + 1,
                    "status": "failed",
                    "retry_after": 0.0,
                    "error": f"{type(exc).__name__}: {exc}",
                }

        # Each ControlPort has its own cooldown and socket. Fan out concurrently
        # so a slow/unresponsive instance cannot delay requests to the others.
        with ThreadPoolExecutor(
            max_workers=min(4, len(ready)),
            thread_name_prefix="tor-newnym",
        ) as executor:
            results = list(executor.map(request_one, ready))

        accepted = sum(result["status"] == "accepted" for result in results)
        rate_limited = [result for result in results if result["status"] == "rate_limited"]
        failed = [result for result in results if result["status"] == "failed"]
        report: dict[str, object] = {
            "attempted": len(results),
            "accepted": accepted,
            "rate_limited": rate_limited,
            "failed": failed,
            "results": results,
        }
        logger.info(
            "NEWNYM fan-out completed: %d/%d accepted, %d rate-limited, %d failed.",
            accepted,
            len(results),
            len(rate_limited),
            len(failed),
        )
        for result in results:
            if result["status"] == "failed":
                logger.warning(
                    "NEWNYM failed for primary Tor instance %s: %s",
                    result["instance"],
                    result["error"],
                )
            elif result["status"] == "rate_limited":
                logger.info(
                    "Primary Tor instance %s rate-limited NEWNYM for %.1f more seconds.",
                    result["instance"],
                    result["retry_after"],
                )
        return report

    def request_new_identity(self) -> float:
        """Compatibility wrapper returning zero when at least one instance accepted NEWNYM."""
        report = self.request_new_identity_report()
        if int(report["accepted"]) > 0:
            return 0.0
        rate_limited = report["rate_limited"]
        if rate_limited:
            return max(float(result["retry_after"]) for result in rate_limited)
        failures = report["failed"]
        detail = "; ".join(
            f"instance {result['instance']}: {result['error']}" for result in failures
        )
        raise TorManagerError(
            "No live primary Tor instance accepted the identity request."
            + (f" {detail}" if detail else "")
        )

    def stop(self):
        with self._lifecycle_lock:
            return self._stop_locked()

    def _stop_locked(self, *, parallel: bool = True):
        self.state = "STOPPING"
        # Stop new supervisor work before publishing final state. In
        # particular, do not query ControlPort immediately before closing
        # the Stem controller sockets during manager.stop().
        with self._terminal_lock:
            self._stopping.set()
        self._publish_bridge_usage()

        gateway_error = None
        with self._gateway_reconfigure_lock:
            gateway = self._gateway
            if gateway is not None:
                try:
                    gateway.stop()
                except Exception as exc:
                    gateway_error = exc

        with self._backend_lock:
            managers = list(self._backend_managers)
            workers = tuple(self._backend_threads)
            start_locks = tuple(self._backend_start_locks)
            if not managers and self.manager is not None:
                managers = [self.manager]
        with self._backend_lock:
            event_monitors = tuple(self._backend_event_monitors.items())

        # Each ControlPort collector belongs to one isolated Tor instance.
        # Stop them together before closing those instances' controller sockets.
        _run_bounded_shutdown_tasks(
            event_monitors,
            lambda item: self._stop_backend_event_monitor(item[0]),
            thread_name_prefix="torproxy-primary-monitor-stop",
            parallel=parallel,
        )

        def request_manager_stop(item):
            index, manager = item
            try:
                # This first request signals cancellation to a concurrent start().
                manager.stop()
            except Exception:
                # The authoritative retry happens after the matching start lock
                # is acquired below; this first attempt exists to cancel startup.
                logger.debug(
                    "Initial stop raced primary Tor instance %s startup.",
                    index + 1,
                    exc_info=True,
                )

        _run_bounded_shutdown_tasks(
            enumerate(managers),
            request_manager_stop,
            thread_name_prefix="torproxy-primary-stop-request",
            parallel=parallel,
        )

        def join_start_worker(worker):
            if worker is threading.current_thread() or worker.ident is None:
                return
            try:
                worker.join(timeout=15)
            except Exception:
                logger.warning("Could not join a primary Tor startup worker cleanly.", exc_info=True)

        # A slow startup worker must not serialize the wait for every other
        # isolated Tor instance. Each wait remains independently time-bounded.
        _run_bounded_shutdown_tasks(
            workers,
            join_start_worker,
            thread_name_prefix="torproxy-primary-start-join",
            parallel=parallel,
        )

        def stop_manager_after_start(item):
            index, manager = item
            start_lock = start_locks[index] if index < len(start_locks) else None
            acquired = False
            try:
                acquired = start_lock.acquire(timeout=15) if start_lock is not None else True
                if not acquired:
                    return (
                        f"Tor worker start operation for instance {index + 1} "
                        "is still active after cancellation."
                    )
                manager.stop()
                return None
            except Exception as exc:
                try:
                    process_alive, process_verified = self._manager_process_liveness(manager)
                except Exception:
                    # An unreadable identity is not proof that the child exited.
                    process_alive, process_verified = True, False
                lock_handle = getattr(manager, "_data_directory_lock_handle", None)
                state_value = getattr(manager, "state", None)
                state_value = str(getattr(state_value, "value", state_value)).lower().split(".")[-1]
                if process_alive or not process_verified or lock_handle is not None or state_value in {
                    "starting", "bootstrapping", "ready", "stopping"
                }:
                    return f"Tor instance {index + 1}: {exc}"
                return None
            finally:
                if acquired and start_lock is not None:
                    start_lock.release()

        stop_errors = [
            error for error in _run_bounded_shutdown_tasks(
                enumerate(managers),
                stop_manager_after_start,
                thread_name_prefix="torproxy-primary-stop-final",
                parallel=parallel,
            )
            if error
        ]

        # Retry any collector that did not stop on the first attempt. Its
        # reference is retained on failure so shutdown can be safely retried.
        with self._backend_lock:
            remaining_monitors = tuple(self._backend_event_monitors.items())
        _run_bounded_shutdown_tasks(
            remaining_monitors,
            lambda item: self._stop_backend_event_monitor(item[0]),
            thread_name_prefix="torproxy-primary-monitor-retry",
            parallel=parallel,
        )

        thread = self.thread
        if (
            thread
            and thread is not threading.current_thread()
            and getattr(thread, "ident", None) is not None
        ):
            thread.join(timeout=10)
        thread_alive = bool(thread and thread.is_alive())
        worker_alive = any(worker.is_alive() for worker in workers)
        with self._backend_lock:
            monitors_alive = bool(self._backend_event_monitors)
        process_alive = any(
            self._manager_process_liveness(manager)[0]
            for manager in managers
        )
        locks_held = any(
            getattr(manager, "_data_directory_lock_handle", None) is not None
            for manager in managers
        )
        # Bridge preflight workers use their own isolated Tor DataDirectories.
        # Once our supervisor and worker threads are gone, retry cleanup of any
        # probe left by an earlier failed stop. Never break another process's
        # bridge-check lock: False means a different check currently owns it.
        if not thread_alive and not worker_alive:
            try:
                from torproxy.bridge_health import cleanup_bridge_probes

                probe_roots = set()
                for manager in managers:
                    settings = getattr(manager, "settings", None)
                    if settings is None:
                        continue
                    data_directory = Path(
                        settings.data_directory or (user_directories().data / "tor")
                    )
                    probe_root = os.path.normcase(
                        str(data_directory.expanduser().resolve(strict=False).parent)
                    )
                    if probe_root in probe_roots:
                        continue
                    probe_roots.add(probe_root)
                    cleaned = cleanup_bridge_probes(settings, timeout_seconds=1.0)
                    if not cleaned:
                        logger.info(
                            "Skipped bridge-probe cleanup because another TorProxy process owns the bridge-check lock."
                        )
            except Exception as exc:
                stop_errors.append(f"Isolated bridge-probe cleanup failed: {exc}")

        if thread_alive or worker_alive or monitors_alive or process_alive or locks_held:
            detail = (
                "Tor did not stop completely; its supervisor/process is still active or event monitors remain. "
                "The service remains registered and its data-directory locks must not be reused."
            )
            if stop_errors:
                detail += " Stop errors: " + " | ".join(stop_errors)
            if gateway_error is not None:
                detail += " SOCKS gateway shutdown error: " + str(gateway_error)
            self.state = "FAILED"
            self.last_error = detail
            raise TorManagerError(detail)
        if gateway_error is not None:
            self.state = "FAILED"
            self.last_error = f"SOCKS gateway shutdown reported an error: {gateway_error}"
            raise TorManagerError(self.last_error) from gateway_error
        if stop_errors:
            detail = "Tor shutdown reported an error: " + " | ".join(stop_errors)
            self.state = "FAILED"
            self.last_error = detail
            raise TorManagerError(detail)

        self.proc = None
        self.thread = None
        self._backend_threads = []
        self._backend_start_locks = []
        self._backend_managers = []
        self._backend_statuses = {}
        self._backend_errors = {}
        self._backend_progress = {}
        self._backend_messages = {}
        self._backend_health = {}
        self._backend_quality_windows = {}
        self._cached_active_bridge_fingerprints_by_instance = {}
        self._backend_event_monitors = {}
        self._backend_ever_ready = set()
        self._backend_ever_healthy = set()
        self._backend_restart_attempts = {}
        self._backend_restart_at = {}
        self._gateway = None
        self._gateway_access_config = None
        self.manager = None
        self.state = "STOPPED"
        self.last_error = None
        self._publish_bridge_usage()
        logger.info("Primary Tor pool stopped.")
