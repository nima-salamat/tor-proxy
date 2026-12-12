"""Supervised Tor subprocess lifecycle with explicit loopback ControlPort authentication."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import socket
import shutil
import subprocess
import uuid
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


from .paths import user_directories
from .log_limits import (
    append_bounded_log_chunk,
    trim_log_file,
    trim_log_handle,
    tor_log_max_bytes_from_config,
)
from .process import hidden_subprocess_kwargs
from .bridges import SUPPORTED_BRIDGE_TRANSPORTS, normalize_sni_hostname, parse_bridge_text
from .builtin_bridges import (
    BUILTIN_BRIDGE_TYPES,
    BuiltinBridge,
    BuiltinBridgeError,
    load_builtin_bridge,
)


_ACTIVE_DATA_DIRECTORIES: set[str] = set()
_ACTIVE_DATA_DIRECTORIES_LOCK = threading.Lock()

class _LazyPsutil:
    """Import psutil only when Tor process supervision actually needs it."""

    def __init__(self) -> None:
        self._module = None

    def __getattr__(self, name: str):
        module = self._module
        if module is None:
            import psutil as module

            self._module = module
        return getattr(module, name)


psutil = _LazyPsutil()
LOGGER = logging.getLogger(__name__)
BootstrapCallback = Callable[["TorState", int | None, str], None]


class TorManagerError(RuntimeError):
    """Tor could not be started, controlled, or shut down safely."""


class TorState(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    BOOTSTRAPPING = "bootstrapping"
    READY = "ready"
    STOPPING = "stopping"
    FAILED = "failed"


@dataclass(frozen=True)
class TorSettings:
    executable: Path
    socks_port: int | None = 9050
    control_port: int = 9051
    dns_port: int | None = None
    data_directory: Path | None = None
    geoip_path: Path | None = None
    geoip6_path: Path | None = None
    bridges_enabled: bool = False
    bridges: str = ""
    bridge_mode: str | None = None
    builtin_bridge: str = "snowflake"
    builtin_bridge_config: BuiltinBridge | None = field(default=None, repr=False, compare=False)
    max_circuit_dirtiness_seconds: int = 600
    new_circuit_period_seconds: int = 60
    startup_timeout_seconds: float = 180.0
    shutdown_timeout_seconds: float = 5.0
    log_path: Path | None = None
    webtunnel_sni_imitation: str = ""
    webtunnel_use_default_tls: bool = True
    bridge_source: str = "custom"
    client_use_ipv4: bool = True
    client_use_ipv6: bool = True
    upstream_proxy_type: str = "none"
    upstream_proxy_host: str = ""
    upstream_proxy_port: int = 1080
    upstream_proxy_username: str = field(default="", repr=False)
    upstream_proxy_password: str = field(default="", repr=False)
    isolate_in_cgroup: bool = False
    cgroup_callback: Callable[[int | None, int | None], None] | None = None

    def __post_init__(self) -> None:
        if self.socks_port is not None and type(self.socks_port) is not int:
            raise TorManagerError("SOCKS port must be 0 (disabled), null, or an integer between 1 and 65535.")
        if self.socks_port not in (None, 0) and not 1 <= self.socks_port <= 65535:
            raise TorManagerError("SOCKS port must be 0 (disabled), null, or an integer between 1 and 65535.")
        socks_disabled = self.socks_port in (None, 0)
        ports = [self.control_port]
        if not socks_disabled:
            ports.append(self.socks_port)
        if self.dns_port is not None:
            ports.append(self.dns_port)
        if any(type(port) is not int or not 1 <= port <= 65535 for port in ports):
            raise TorManagerError("Enabled listener ports must be valid integers in the range 1..65535.")
        if len(set(ports)) != len(ports):
            raise TorManagerError("Enabled SOCKS, ControlPort, and DNSPort listeners must use distinct ports.")
        if not 10 <= self.max_circuit_dirtiness_seconds <= 86400:
            raise TorManagerError("MaxCircuitDirtiness must be between 10 and 86400 seconds.")
        if not 10 <= self.new_circuit_period_seconds <= 86400:
            raise TorManagerError("NewCircuitPeriod must be between 10 and 86400 seconds.")
        try:
            normalize_sni_hostname(self.webtunnel_sni_imitation or "")
        except (TypeError, ValueError) as exc:
            raise TorManagerError(f"Invalid WebTunnel SNI imitation hostname: {exc}") from exc
        if type(self.webtunnel_use_default_tls) is not bool:
            raise TorManagerError("WebTunnel Go-native TLS preference must be true or false.")
        if type(self.client_use_ipv4) is not bool or type(self.client_use_ipv6) is not bool:
            raise TorManagerError("Client IPv4 and IPv6 preferences must be true or false.")
        if not self.client_use_ipv4 and not self.client_use_ipv6:
            raise TorManagerError("At least one of IPv4 or IPv6 must be enabled for Tor.")
        bridge_mode = self.bridge_mode
        if bridge_mode is None:
            bridge_mode = "custom" if self.bridges_enabled else "direct"
            object.__setattr__(self, "bridge_mode", bridge_mode)
        if bridge_mode not in {"direct", "custom", "builtin"}:
            raise TorManagerError("Bridge mode must be direct, custom, or builtin.")
        if bridge_mode == "direct" and self.bridges_enabled:
            raise TorManagerError("Direct bridge mode cannot enable Tor bridges.")
        if bridge_mode != "direct" and not self.bridges_enabled:
            raise TorManagerError("Custom and built-in bridge modes require bridges to be enabled.")
        if bridge_mode == "builtin":
            if self.builtin_bridge not in BUILTIN_BRIDGE_TYPES:
                raise TorManagerError("Unknown built-in bridge preset.")
            if str(self.bridges or "").strip():
                raise TorManagerError("Built-in bridge mode cannot also contain manual bridge records.")
            resolved = self.builtin_bridge_config
            if resolved is not None:
                expected_transport = "snowflake" if self.builtin_bridge == "snowflake" else "meek_lite"
                if (
                    not isinstance(resolved, BuiltinBridge)
                    or resolved.transport != expected_transport
                    or not resolved.records
                    or not resolved.protocols
                ):
                    raise TorManagerError(
                        "The resolved built-in bridge does not match the selected preset."
                    )
        elif self.builtin_bridge_config is not None:
            raise TorManagerError("A built-in bridge configuration was supplied outside built-in mode.")
        if self.bridge_source not in {"direct", "custom", "main"}:
            raise TorManagerError("Bridge source must be direct, custom, or main.")
        if self.upstream_proxy_type not in {"none", "socks5", "https"}:
            raise TorManagerError("Upstream proxy type must be none, socks5, or https.")
        if self.upstream_proxy_type != "none":
            host = str(self.upstream_proxy_host or "").strip()
            if (
                not host
                or len(host) > 253
                or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", host)
                or ".." in host
            ):
                raise TorManagerError("Upstream proxy host must be an IP address or DNS hostname.")
            if type(self.upstream_proxy_port) is not int or not 1 <= self.upstream_proxy_port <= 65535:
                raise TorManagerError("Upstream proxy port must be between 1 and 65535.")
            username = str(self.upstream_proxy_username or "")
            password = str(self.upstream_proxy_password or "")
            if bool(username) != bool(password):
                raise TorManagerError("Both upstream proxy username and password must be supplied together.")
            if username and (
                len(username) > 255 or len(password) > 255
                or any(ord(char) < 32 or ord(char) == 127 for char in username + password)
            ):
                raise TorManagerError("Upstream proxy credentials must be 1–255 printable characters.")
            if self.upstream_proxy_type == "https" and (":" in username or ":" in password):
                raise TorManagerError("HTTP CONNECT proxy credentials cannot contain a colon.")
        if self.startup_timeout_seconds <= 0 or self.shutdown_timeout_seconds <= 0:
            raise TorManagerError("Startup and shutdown timeouts must be positive.")
        if self.isolate_in_cgroup and (os.name == "nt" or self.cgroup_callback is None):
            raise TorManagerError("Linux cgroup isolation requires a callback and is unavailable on this platform.")


class TorManager:
    """Own exactly one child process and its data/control resources."""

    def __init__(self, settings: TorSettings, *, popen_factory=subprocess.Popen,
                 run_factory=subprocess.run, controller_factory=None):
        self.settings = settings
        self._builtin_bridge_config = settings.builtin_bridge_config
        self._popen_factory = popen_factory
        self._run_factory = run_factory
        self._controller_factory = controller_factory
        self._lock = threading.RLock()
        self._log_lock = threading.RLock()
        self._start_lock = threading.Lock()
        self._termination_lock = threading.Lock()
        self._stop_requests = 0
        self._stop_requested = threading.Event()
        self._start_cancel_event: threading.Event | None = None
        self.process: subprocess.Popen | None = None
        self._controller = None
        self._log_handle = None
        self._log_start_offset = 0
        self._bootstrap_log_offset = 0
        self._bootstrap_log_pending = b""
        self._last_log_bootstrap_report: tuple[int, str] | None = None
        self.state = TorState.STOPPED
        self.bootstrap_progress: int | None = None
        self.last_error: str | None = None
        dirs = user_directories()
        self.data_directory = Path(settings.data_directory or (dirs.data / "tor"))
        self.torrc_path = self.data_directory / "torrc"
        self.process_state_path = self.data_directory / ".torproxy-process.json"
        self.log_path = Path(settings.log_path) if settings.log_path is not None else dirs.logs / "tor.log"
        self._log_max_bytes = tor_log_max_bytes_from_config()
        self._log_pump_thread: threading.Thread | None = None
        self._data_directory_lock_path = self.data_directory / ".torproxy-data-directory.lock"
        self._data_directory_lock_handle = None
        self._locked_data_directory: str | None = None
        self._scope_unit: str | None = None
        self._tor_pid: int | None = None
        self._tor_cgroup_id: int | None = None
        self._tor_cgroup_level: int | None = None

    def _acquire_data_directory_lock(self) -> None:
        """Exclusively claim the configured data directory before touching Tor state."""
        self.data_directory.mkdir(parents=True, exist_ok=True)
        canonical = os.path.normcase(str(self.data_directory.resolve()))
        with _ACTIVE_DATA_DIRECTORIES_LOCK:
            if canonical in _ACTIVE_DATA_DIRECTORIES:
                raise TorManagerError(
                    f"Another managed Tor instance already owns data directory {self.data_directory}. "
                    "Stop the existing connection before starting another."
                )
            _ACTIVE_DATA_DIRECTORIES.add(canonical)

        handle = None
        try:
            handle = self._data_directory_lock_path.open("a+b")
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._data_directory_lock_handle = handle
            self._locked_data_directory = canonical
        except OSError as exc:
            if handle is not None:
                handle.close()
            with _ACTIVE_DATA_DIRECTORIES_LOCK:
                _ACTIVE_DATA_DIRECTORIES.discard(canonical)
            raise TorManagerError(
                f"Tor data directory is already locked by another process: {self.data_directory}. "
                "Close the existing Tor/TorProxy process, then retry. TorProxy will not terminate "
                "a process it does not own."
            ) from exc
        except Exception:
            if handle is not None:
                handle.close()
            with _ACTIVE_DATA_DIRECTORIES_LOCK:
                _ACTIVE_DATA_DIRECTORIES.discard(canonical)
            raise

    @staticmethod
    def _normalized_process_path(value: str | Path) -> str:
        return os.path.normcase(str(Path(value).expanduser().resolve(strict=False)))

    @classmethod
    def _command_uses_torrc(cls, command: list[str], torrc_path: str | Path) -> bool:
        """Require Tor's -f/--torrc option to point at the exact managed file."""
        expected = cls._normalized_process_path(torrc_path)
        for index, argument in enumerate(command):
            value = str(argument)
            if value in {"-f", "--torrc"} and index + 1 < len(command):
                candidate = str(command[index + 1]).strip('"')
            elif value.startswith("--torrc="):
                candidate = value.partition("=")[2].strip('"')
            else:
                continue
            try:
                if cls._normalized_process_path(candidate) == expected:
                    return True
            except (OSError, RuntimeError, ValueError):
                continue
        return False

    def _read_process_identity(self) -> dict | None:
        try:
            if not self.process_state_path.is_file() or self.process_state_path.stat().st_size > 16 * 1024:
                return None
            payload = json.loads(self.process_state_path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or payload.get("schema") != 1:
                return None
            pid = payload.get("pid")
            created = payload.get("create_time")
            if (
                type(pid) is not int or pid <= 0
                or type(created) not in (int, float)
                or not math.isfinite(float(created))
                or float(created) <= 0
            ):
                return None
            if not all(isinstance(payload.get(key), str) and payload[key] for key in ("executable", "torrc")):
                return None
            if self._normalized_process_path(payload["torrc"]) != self._normalized_process_path(self.torrc_path):
                return None
            scope_unit = payload.get("scope_unit", "")
            if not isinstance(scope_unit, str) or (
                scope_unit and not re.fullmatch(r"torproxy-tor-[0-9a-f]{12}\.scope", scope_unit)
            ):
                return None
            cgroup_id = payload.get("cgroup_id")
            cgroup_level = payload.get("cgroup_level")
            if (cgroup_id is None) != (cgroup_level is None):
                return None
            if cgroup_id is not None and (
                type(cgroup_id) is not int or cgroup_id <= 0
                or type(cgroup_level) is not int or cgroup_level <= 0
            ):
                return None
            return payload
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def _recorded_tor_process(self):
        """Return only the process whose PID, creation time, executable and torrc all match."""
        record = self._read_process_identity()
        if record is None:
            return None
        try:
            process = psutil.Process(int(record["pid"]))
            if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
                return None
            if abs(float(process.create_time()) - float(record["create_time"])) > 0.01:
                return None
            executable = self._normalized_process_path(process.exe())
            if executable != self._normalized_process_path(record["executable"]):
                return None
            if not self._command_uses_torrc(process.cmdline(), record["torrc"]):
                return None
            return process
        except (psutil.Error, OSError, RuntimeError, TypeError, ValueError):
            return None

    def _process_identity_unverifiable(self) -> bool:
        """Return true when a saved PID is live but its complete identity does not match."""
        record = self._read_process_identity()
        if record is None:
            # A present but unreadable/malformed record is an ownership conflict,
            # not a legacy session with permission to scan and signal by torrc.
            return self.process_state_path.exists()
        try:
            process = psutil.Process(int(record["pid"]))
            if not process.is_running():
                return False
            created = float(process.create_time())
        except psutil.NoSuchProcess:
            return False
        except (psutil.AccessDenied, psutil.Error, OSError):
            return True
        # A PID can be recycled quickly. A live process with a different start
        # time is a conflict, not an expired record that can be discarded.
        if abs(created - float(record["create_time"])) > 0.01:
            return True
        try:
            if process.status() == psutil.STATUS_ZOMBIE:
                return False
            if self._normalized_process_path(process.exe()) != self._normalized_process_path(record["executable"]):
                return True
            if not self._command_uses_torrc(process.cmdline(), record["torrc"]):
                return True
        except psutil.NoSuchProcess:
            return False
        except (psutil.AccessDenied, psutil.Error, OSError, RuntimeError, ValueError):
            return True
        return self._recorded_tor_process() is None

    def _persist_process_identity(self, pid: int) -> None:
        """Atomically persist an independently verified Tor child identity for crash recovery."""
        try:
            process = psutil.Process(int(pid))
            if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
                raise TorManagerError("The launched Tor process exited before its identity could be recorded.")
            executable = self._normalized_process_path(process.exe())
            expected_executable = self._normalized_process_path(self.settings.executable)
            if executable != expected_executable:
                raise TorManagerError(
                    "The launched process executable does not match the selected Tor binary; ownership was not recorded."
                )
            if not self._command_uses_torrc(process.cmdline(), self.torrc_path):
                raise TorManagerError(
                    "The launched process is not using this Tor instance's dedicated torrc; ownership was not recorded."
                )
            created = float(process.create_time())
        except TorManagerError:
            raise
        except (psutil.Error, OSError, RuntimeError, TypeError, ValueError) as exc:
            raise TorManagerError(
                f"Could not verify the launched Tor process identity ({type(exc).__name__})."
            ) from exc

        self.data_directory.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            self.data_directory.chmod(0o700)
        record = {
            "schema": 1,
            "pid": int(pid),
            "create_time": created,
            "executable": executable,
            "torrc": self._normalized_process_path(self.torrc_path),
            "data_directory": self._normalized_process_path(self.data_directory),
            "scope_unit": self._scope_unit or "",
            "cgroup_id": self._tor_cgroup_id,
            "cgroup_level": self._tor_cgroup_level,
        }
        fd, temporary = tempfile.mkstemp(prefix=".torproxy-process-", suffix=".tmp", dir=self.data_directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(record, handle, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            os.replace(temporary, self.process_state_path)
            if os.name != "nt":
                self.process_state_path.chmod(0o600)
        except OSError as exc:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise TorManagerError(f"Could not persist Tor process ownership: {exc}") from exc

    def process_identity_snapshot(self) -> dict[str, object]:
        """Expose the verified Tor PID, distinguishing an orphan from an unverified PID."""
        recorded = self._recorded_tor_process()
        if recorded is not None:
            return {
                "pid": int(recorded.pid),
                "alive": True,
                "verified": True,
                "identity_unverifiable": False,
                "create_time": float(recorded.create_time()),
                "scope_unit": str((self._read_process_identity() or {}).get("scope_unit") or ""),
            }
        if self._process_identity_unverifiable():
            record = self._read_process_identity() or {}
            return {
                "pid": record.get("pid"),
                "alive": True,
                "verified": False,
                "identity_unverifiable": True,
                "create_time": record.get("create_time"),
                "scope_unit": str(record.get("scope_unit") or ""),
            }
        process = self.process
        if process is not None:
            try:
                alive = process.poll() is None
            except Exception:
                alive = True
            if alive:
                return {
                    "pid": int(self._tor_pid or process.pid),
                    "alive": True,
                    "verified": False,
                    "identity_unverifiable": False,
                    "create_time": None,
                    "scope_unit": self._scope_unit or "",
                }
        return {
            "pid": None,
            "alive": False,
            "verified": False,
            "identity_unverifiable": False,
            "create_time": None,
            "scope_unit": self._scope_unit or "",
        }

    @staticmethod
    def _snapshot_owned_descendants(roots: list[psutil.Process]) -> list[psutil.Process]:
        """Capture the verified Tor process trees before stopping their root processes."""
        descendants: dict[int, psutil.Process] = {}
        for root in roots:
            if root is None:
                continue
            try:
                children = getattr(root, "children", None)
                if not callable(children):
                    continue
                for child in children(recursive=True):
                    descendants[int(child.pid)] = child
            except psutil.NoSuchProcess:
                continue
            except (psutil.AccessDenied, psutil.Error) as exc:
                raise TorManagerError(
                    "Could not inspect the managed Tor transport process tree; refusing to release ownership."
                ) from exc
        return list(descendants.values())

    @staticmethod
    def _stop_owned_descendants(
        descendants: list[psutil.Process],
        *,
        force: bool = False,
    ) -> None:
        """Stop Tor-owned transport children and verify they exit before state is released."""
        active: list[psutil.Process] = []
        for child in descendants:
            try:
                if child.is_running() and child.status() != psutil.STATUS_ZOMBIE:
                    active.append(child)
            except psutil.NoSuchProcess:
                continue
            except (psutil.AccessDenied, psutil.Error) as exc:
                raise TorManagerError(
                    "Could not verify a Tor transport child process; its ownership record was retained."
                ) from exc

        if not active:
            return

        for child in active:
            try:
                child.kill() if force else child.terminate()
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied as exc:
                raise TorManagerError(
                    f"Permission was denied while stopping a Tor-owned transport child (PID {child.pid})."
                ) from exc

        _, alive = psutil.wait_procs(active, timeout=0.5 if force else 1.5)
        if alive and not force:
            for child in alive:
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    continue
                except psutil.AccessDenied as exc:
                    raise TorManagerError(
                        f"Tor-owned transport child PID {child.pid} could not be force-stopped."
                    ) from exc
            _, alive = psutil.wait_procs(alive, timeout=2.0)
        elif alive:
            _, alive = psutil.wait_procs(alive, timeout=2.0)

        if alive:
            pids = ", ".join(str(child.pid) for child in alive)
            raise TorManagerError(
                "Tor stopped, but transport child process(es) are still active "
                f"({pids}); the DataDirectory ownership record was retained."
            )

    def _clear_process_identity(self) -> None:
        try:
            self.process_state_path.unlink(missing_ok=True)
        except OSError as exc:
            raise TorManagerError(f"Could not remove the stopped Tor process identity record: {exc}") from exc

    def _stop_recorded_process(self, *, force: bool = False) -> None:
        process = self._recorded_tor_process()
        if process is None:
            if self._process_identity_unverifiable():
                record = self._read_process_identity() or {}
                saved_pid = record.get("pid")
                detail = (
                    f"Saved Tor PID {saved_pid} is still alive but its process identity differs or cannot be verified."
                    if saved_pid else
                    "The saved Tor process identity record is malformed or unreadable."
                )
                raise TorManagerError(
                    detail + " Refusing to signal another process and retaining the ownership record."
                )
            self._clear_process_identity()
            return
        try:
            if force:
                process.kill()
                process.wait(timeout=2)
            else:
                process.terminate()
                try:
                    process.wait(timeout=max(2, int(self.settings.shutdown_timeout_seconds)))
                except psutil.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
        except psutil.NoSuchProcess:
            pass
        except psutil.TimeoutExpired as exc:
            message = (
                f"Verified Tor process {process.pid} did not exit after termination. "
                "Its ownership record and DataDirectory lock are retained."
            )
            self.last_error = message
            self.state = TorState.FAILED
            raise TorManagerError(message) from exc
        except psutil.AccessDenied as exc:
            raise TorManagerError(
                f"Permission was denied while stopping verified Tor process {process.pid}; ownership is retained."
            ) from exc
        remaining = self._recorded_tor_process()
        if remaining is not None:
            raise TorManagerError(
                f"Verified Tor process {remaining.pid} is still running; its ownership record is retained."
            )
        if self._process_identity_unverifiable():
            raise TorManagerError(
                "The saved Tor PID remains alive but its identity can no longer be verified; "
                "the process record and DataDirectory lock are retained."
            )
        self._clear_process_identity()

    def _stop_orphaned_process(self, *, force: bool = False) -> None:
        """Reconcile an earlier Tor child after claiming its persistent DataDirectory."""
        record = self._read_process_identity()
        if record is not None:
            # Restore only metadata that was validated against TorProxy's
            # private identity record. This also lets an older UI session's
            # systemd scope and cgroup firewall exception be cleaned up.
            self._scope_unit = str(record.get("scope_unit") or "") or None
            self._tor_cgroup_id = record.get("cgroup_id")
            self._tor_cgroup_level = record.get("cgroup_level")

        if self._data_directory_lock_handle is None:
            self._acquire_data_directory_lock()
        reconciled = False
        try:
            self._stop_stale_managed_tor_processes()
            if self._recorded_tor_process() is not None:
                raise TorManagerError(
                    "A verified Tor process is still active after orphan reconciliation; its state was retained."
                )
            if self._process_identity_unverifiable():
                raise TorManagerError(
                    "A saved Tor PID is live but its identity cannot be verified; cleanup is deferred and the state is retained."
                )
            # This stops a persisted systemd scope, clears any associated
            # cgroup exception, and performs the common final identity cleanup.
            self._terminate_process(force=force)
            reconciled = True
        finally:
            # Release a lock retained by a previous failed attempt as well as
            # a lock acquired by this recovery attempt, but only on success.
            if reconciled:
                self._release_data_directory_lock()

    def _stop_stale_managed_tor_processes(self) -> None:
        """Reap a verified saved child; use torrc matching only for legacy sessions."""
        saved_identity = self._read_process_identity()
        if saved_identity is None and self.process_state_path.exists():
            raise TorManagerError(
                "The saved Tor process identity record is malformed or unreadable. "
                "Refusing legacy torrc scanning; inspect or remove the record manually before retrying."
            )
        if saved_identity is not None:
            recorded = self._recorded_tor_process()
            if recorded is None:
                if self._process_identity_unverifiable():
                    raise TorManagerError(
                        f"Saved Tor PID {saved_identity.get('pid')} is still alive but its complete identity "
                        "does not match or cannot be inspected. Refusing to scan by torrc or terminate another process."
                    )
                # The saved PID exited. Another process using the same torrc is
                # not automatically ours and must never be killed by fallback.
                self._clear_process_identity()
                return
            matching = [recorded]
        else:
            # Older releases had no process identity record. Preserve their
            # recovery path, scoped to TorProxy's private exact torrc path.
            target_torrc = os.path.normcase(str(self.torrc_path.resolve()))
            matching = []
            for process in psutil.process_iter(["pid", "name", "cmdline"]):
                try:
                    info = process.info
                    if int(info.get("pid") or 0) == os.getpid():
                        continue
                    name = str(info.get("name") or "").casefold()
                    command = info.get("cmdline") or []
                    executable_name = Path(str(command[0])).name.casefold() if command else ""
                    if name not in {"tor", "tor.exe"} and executable_name not in {"tor", "tor.exe"}:
                        continue
                    uses_managed_torrc = self._command_uses_torrc(command, target_torrc)
                    if uses_managed_torrc:
                        matching.append(process)
                except (psutil.NoSuchProcess, psutil.ZombieProcess):
                    continue
                except psutil.Error:
                    LOGGER.debug("Could not inspect a running process while checking TorProxy's torrc.", exc_info=True)
                except (OSError, ValueError, TypeError):
                    LOGGER.debug("Could not normalize a process command line while checking TorProxy's torrc.", exc_info=True)

            matching = list({process.pid: process for process in matching}.values())
            if not matching:
                return

        descendants = self._snapshot_owned_descendants(matching)
        process_ids = [process.pid for process in matching]
        LOGGER.warning(
            "Found stale Tor process(es) %s still using TorProxy's dedicated torrc; stopping them "
            "before reusing the data directory.",
            process_ids,
        )
        for process in matching:
            try:
                process.terminate()
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied as exc:
                raise TorManagerError(
                    f"Could not stop stale Tor process {process.pid} using TorProxy's data directory. "
                    "Close that process manually, then retry."
                ) from exc
        _, alive = psutil.wait_procs(matching, timeout=3)
        if alive:
            for process in alive:
                try:
                    process.kill()
                except psutil.NoSuchProcess:
                    pass
                except psutil.AccessDenied as exc:
                    raise TorManagerError(
                        f"Stale Tor process {process.pid} could not be stopped. Close it manually, then retry."
                    ) from exc
            _, alive = psutil.wait_procs(alive, timeout=2)
        if alive:
            raise TorManagerError(
                "A stale Tor process is still using TorProxy's data directory (PID(s): {}). "
                "Close that process manually before retrying.".format(
                    ", ".join(str(process.pid) for process in alive)
                )
            )
        # A force-exited Tor process may leave a pluggable transport (for
        # example Lyrebird) running as an orphan. Stop its previously captured
        # descendants before deleting the saved identity or reusing this dir.
        self._stop_owned_descendants(descendants)
        self._clear_process_identity()

    def _release_data_directory_lock(self) -> None:
        handle, self._data_directory_lock_handle = self._data_directory_lock_handle, None
        canonical, self._locked_data_directory = self._locked_data_directory, None
        if handle is not None:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                LOGGER.debug("Could not explicitly release Tor data-directory lock.", exc_info=True)
            finally:
                handle.close()
        if canonical is not None:
            with _ACTIVE_DATA_DIRECTORIES_LOCK:
                _ACTIVE_DATA_DIRECTORIES.discard(canonical)

    @staticmethod
    def _torrc_quote(value: str | Path) -> str:
        text = str(value)
        if "\n" in text or "\r" in text or "\0" in text:
            raise TorManagerError("Tor configuration paths cannot contain control characters.")
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    @staticmethod
    def _transport_exec_path(path: Path) -> str:
        """Return the PT executable path without quotes that Tor passes to CreateProcess.

        Tor's ClientTransportPlugin parser forwards this token to its managed
        proxy launcher. Torrc quoting escapes used for DataDirectory/CookieAuthFile
        are therefore not valid here: on Windows they can reach CreateProcessA
        as literal quote characters, producing the doubled-quote launch failure.
        """
        value = str(path)
        if any(character.isspace() for character in value):
            if os.name == "nt":
                # Windows short paths avoid literal quotes in Tor's PT command.
                try:
                    import ctypes
                    from ctypes import wintypes

                    get_short_path = ctypes.windll.kernel32.GetShortPathNameW
                    get_short_path.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
                    get_short_path.restype = wintypes.DWORD
                    buffer = ctypes.create_unicode_buffer(32768)
                    length = get_short_path(value, buffer, len(buffer))
                    if length and length < len(buffer):
                        short_value = buffer.value
                        if not any(character.isspace() for character in short_value):
                            value = short_value
                        else:
                            raise OSError("Windows did not provide a space-free short path.")
                    else:
                        raise OSError("Windows could not resolve a short path.")
                except (AttributeError, OSError) as exc:
                    raise TorManagerError(
                        "The path to the Tor bridge transport contains spaces and Windows could not "
                        "resolve a short path. Move the Tor Expert Bundle to a directory without "
                        "spaces and select it again."
                    ) from exc
            else:
                raise TorManagerError(
                    "The path to the Tor bridge transport contains spaces. Move the Tor Expert Bundle "
                    "to a directory without spaces and select it again."
                )
        if '"' in value or "\n" in value or "\r" in value:
            raise TorManagerError("The Tor bridge transport path contains unsupported characters.")
        return value

    @staticmethod
    def _parse_bridges(text: str) -> list[tuple[str, str]]:
        """Use the same strict bridge parser as Settings and QR imports."""
        result = parse_bridge_text(text)
        if result.invalid_records:
            details = " ".join(result.errors[:3])
            if len(result.errors) > 3:
                details += f" Plus {len(result.errors) - 3} more invalid item(s)."
            raise TorManagerError(
                "One or more supported bridge records are malformed. "
                + details
                + " Each record must contain at most one address:port. IPv6 endpoints must be written as "
                "[address]:port; quotes around the endpoint are normalized automatically. "
                "A supported transport (obfs4, snowflake, webtunnel, or meek_lite) is optional. "
                "Separate bridges with newlines, or paste them together and TorProxy will split them."
            )
        parsed: list[tuple[str, str]] = []
        for record in result.records:
            first = record.split(maxsplit=1)[0].casefold()
            transport = first if first in SUPPORTED_BRIDGE_TRANSPORTS else ""
            parsed.append((transport, record))
        return parsed

    @staticmethod
    def _has_non_webtunnel_bridge_alternative(bridges: list[tuple[str, str]]) -> bool:
        """Return whether a configured bridge does not depend on WebTunnel TLS."""
        return any(transport != "webtunnel" for transport, _record in bridges)

    def _resolve_builtin_bridge(self) -> BuiltinBridge:
        """Resolve the selected preset from this manager's verified Expert Bundle."""
        if self.settings.bridge_mode != "builtin":
            raise TorManagerError("Built-in bridge resolution was requested outside built-in mode.")
        resolved = self._builtin_bridge_config
        if resolved is None:
            try:
                resolved = load_builtin_bridge(
                    self.settings.executable,
                    self.settings.builtin_bridge,
                )
            except BuiltinBridgeError as exc:
                raise TorManagerError(str(exc)) from exc
            self._builtin_bridge_config = resolved

        expected_transport = "snowflake" if self.settings.builtin_bridge == "snowflake" else "meek_lite"
        if resolved.transport != expected_transport or not resolved.records:
            raise TorManagerError("The selected built-in bridge preset does not match the Tor configuration.")
        return resolved

    def _effective_bridge_text(self) -> str:
        """Return the exact bridge records rendered into this manager's torrc."""
        if not self.settings.bridges_enabled:
            return ""
        if self.settings.bridge_mode == "builtin":
            return "\n".join(self._resolve_builtin_bridge().records)
        return str(self.settings.bridges or "")

    def _child_process_environment(self) -> dict[str, str]:
        """Build an isolated environment for Tor and its managed PT subprocesses.

        Go 1.26 enables two additional SecP/ML-KEM TLS groups by default. Some
        Lyrebird WebTunnel builds cannot handle the resulting negotiation and
        log an unsupported CurvePreferences error. Go documents
        GODEBUG=tlssecpmlkem=0 as the compatibility switch that restores the
        pre-Go-1.26 default groups. Tor itself is not a Go process, but it
        launches Lyrebird as a managed child which inherits this environment.

        Only add the setting when this Tor instance uses WebTunnel. Keep all
        unrelated GODEBUG entries and never mutate the parent application's
        environment.
        """
        environment = os.environ.copy()
        if not self.settings.bridges_enabled:
            return environment
        try:
            bridge_records = self._parse_bridges(self._effective_bridge_text())
        except TorManagerError:
            return environment
        if not any(transport == "webtunnel" for transport, _record in bridge_records):
            return environment

        existing = [
            entry.strip()
            for entry in environment.get("GODEBUG", "").split(",")
            if entry.strip()
            and entry.strip().split("=", 1)[0].strip() != "tlssecpmlkem"
        ]
        existing.append("tlssecpmlkem=0")
        environment["GODEBUG"] = ",".join(existing)
        LOGGER.info(
            "Applied Go TLS compatibility setting tlssecpmlkem=0 to this Tor process "
            "and its managed WebTunnel transport subprocesses."
        )
        return environment

    @staticmethod
    def _has_ambiguous_bridge_handshake_error(diagnostic: str) -> bool:
        """Detect bridge handshake errors that cannot prove the whole PT or bridge list is unusable."""
        lowered = str(diagnostic or "").casefold()
        return any(marker in lowered for marker in (
            "tls: curvepreferences includes unsupported curve",
            "remote error: tls: illegal parameter",
            "tls: illegal parameter",
            "unrecognized reply",
        ))

    @staticmethod
    def _bridge_input_shape_diagnostics(text: str, *, max_records: int = 8) -> str:
        """Summarize bridge token shapes without logging endpoints or fingerprints."""
        parsed = parse_bridge_text(text)
        parts: list[str] = []
        for index, record in enumerate(parsed.records[:max_records], start=1):
            fields = record.split()
            first = fields[0].casefold() if fields else ""
            has_transport = first in SUPPORTED_BRIDGE_TRANSPORTS
            transport = first if has_transport else "direct"
            endpoint_index = 1 if has_transport else 0
            remainder = fields[endpoint_index + 1:]
            bare = [token for token in remainder if "=" not in token]
            fingerprint_options = [
                token.split("=", 1)[1]
                for token in remainder
                if token.casefold().startswith("fingerprint=")
            ]
            if bare:
                digest_summary = ", ".join(
                    f"bare-token length={len(token)} hex={bool(re.fullmatch(r'[0-9a-fA-F]{40}', token))}"
                    for token in bare
                )
            else:
                digest_summary = "no bare identity fingerprint"
            for option in fingerprint_options:
                digest_summary += (
                    f"; fingerprint option length={len(option)} "
                    f"hex={bool(re.fullmatch(r'[0-9a-fA-F]{40}', option))}"
                )
            option_names = [
                token.split("=", 1)[0]
                for token in remainder
                if "=" in token
            ]
            options = ",".join(option_names[:12]) or "none"
            parts.append(f"item {index} ({transport}): {digest_summary}; options={options}")
        if len(parsed.records) > max_records:
            parts.append(f"{len(parsed.records) - max_records} more bridge item(s) omitted")
        if parsed.invalid_records:
            parts.append(f"{len(parsed.invalid_records)} item(s) were rejected by the bridge parser")
        return "Bridge input shape (secret values hidden): " + " | ".join(parts or ["no records parsed"])

    def render_torrc(self) -> str:
        settings = self.settings
        self.data_directory.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            self.data_directory.chmod(0o700)
        lines = [
            f"DataDirectory {self._torrc_quote(self.data_directory)}",
            ("SocksPort 0" if settings.socks_port in (None, 0) else f"SocksPort 127.0.0.1:{settings.socks_port}"),
            f"ControlPort 127.0.0.1:{settings.control_port}",
            "CookieAuthentication 1",
            "CookieAuthFile " + self._torrc_quote(self.data_directory / "control_auth_cookie"),
            "CookieAuthFileGroupReadable 0",
            "Log notice stdout",
            f"MaxCircuitDirtiness {settings.max_circuit_dirtiness_seconds}",
            f"NewCircuitPeriod {settings.new_circuit_period_seconds}",
            f"ClientUseIPv4 {int(settings.client_use_ipv4)}",
            f"ClientUseIPv6 {int(settings.client_use_ipv6)}",
        ]
        if settings.upstream_proxy_type == "socks5":
            proxy_address = f"{settings.upstream_proxy_host}:{settings.upstream_proxy_port}"
            lines.append("Socks5Proxy " + self._torrc_quote(proxy_address))
            if settings.upstream_proxy_username:
                lines.append("Socks5ProxyUsername " + self._torrc_quote(settings.upstream_proxy_username))
                lines.append("Socks5ProxyPassword " + self._torrc_quote(settings.upstream_proxy_password))
        elif settings.upstream_proxy_type == "https":
            proxy_address = f"{settings.upstream_proxy_host}:{settings.upstream_proxy_port}"
            lines.append("HTTPSProxy " + self._torrc_quote(proxy_address))
            if settings.upstream_proxy_username:
                authenticator = settings.upstream_proxy_username + ":" + settings.upstream_proxy_password
                lines.append("HTTPSProxyAuthenticator " + self._torrc_quote(authenticator))
        if settings.dns_port is not None:
            lines.insert(3, f"DNSPort 127.0.0.1:{settings.dns_port}")
        if settings.geoip_path and Path(settings.geoip_path).is_file():
            lines.append("GeoIPFile " + self._torrc_quote(settings.geoip_path))
        if settings.geoip6_path and Path(settings.geoip6_path).is_file():
            lines.append("GeoIPv6File " + self._torrc_quote(settings.geoip6_path))
        if settings.bridges_enabled:
            builtin_config = (
                self._resolve_builtin_bridge()
                if settings.bridge_mode == "builtin"
                else None
            )
            bridge_text = (
                "\n".join(builtin_config.records)
                if builtin_config is not None
                else settings.bridges
            )
            bridge_records = self._parse_bridges(bridge_text)
            if not bridge_records:
                raise TorManagerError("Bridge mode is enabled but no valid bridge records were provided.")

            lines.append("UseBridges 1")
            if builtin_config is not None:
                # The Expert Bundle manifest contains the authoritative
                # ClientTransportPlugin protocol list and PT executable name.
                # Rebase that filename to the installed bundle and put the
                # declaration in the exact torrc used by both verification
                # and the live Tor process.
                transport_exec = self._transport_exec_path(builtin_config.executable)
                plugin_line = (
                    f"ClientTransportPlugin {builtin_config.protocols} exec {transport_exec}"
                )
                if builtin_config.arguments:
                    plugin_line += " " + " ".join(builtin_config.arguments)
                lines.append(plugin_line)
            else:
                executable = Path(settings.executable)
                needs_transport = any(transport for transport, _record in bridge_records)
                if needs_transport:
                    transport_dir = executable.parent / "pluggable_transports"
                    transport_candidates = [
                        transport_dir / ("lyrebird.exe" if os.name == "nt" else "lyrebird"),
                        transport_dir / "lyrebird",
                        transport_dir / "lyrebird.exe",
                    ]
                    transport = next((candidate for candidate in transport_candidates if candidate.is_file()), None)
                    if transport is None:
                        raise TorManagerError(
                            "Bridge transport executable (lyrebird) was not found beside the selected Tor bundle."
                        )
                    # Preserve the existing custom-record behavior.
                    transport_exec = self._transport_exec_path(transport)
                    lines.append(
                        "ClientTransportPlugin meek_lite,obfs4,snowflake,webtunnel exec "
                        + transport_exec
                    )

            sni_imitation = normalize_sni_hostname(settings.webtunnel_sni_imitation or "")
            for bridge_transport, record in bridge_records:
                if bridge_transport.casefold() == "webtunnel" and settings.webtunnel_use_default_tls:
                    # The documented utls=none option selects Go crypto/tls
                    # instead of Lyrebird's uTLS ClientHello impersonation.
                    tokens = [
                        token for token in record.split()
                        if not token.casefold().startswith("utls=")
                    ]
                    tokens.append("utls=none")
                    record = " ".join(tokens)
                if bridge_transport.casefold() == "webtunnel" and sni_imitation:
                    has_explicit_sni = any(
                        token.casefold().startswith("sni-imitation=")
                        for token in record.split()[2:]
                    )
                    if not has_explicit_sni:
                        record += " sni-imitation=" + sni_imitation
                lines.append("Bridge " + record)
        elif settings.bridges.strip():
            LOGGER.warning("Bridge records are configured but bridge mode is disabled.")
        return "\n".join(lines) + "\n"

    def _connect_controller(self):
        factory = self._controller_factory
        if factory is None:
            try:
                from stem.control import Controller
            except ImportError as exc:
                raise TorManagerError("The Stem library is required for authenticated Tor control.") from exc
            def factory():
                return Controller.from_port(
                    address="127.0.0.1", port=self.settings.control_port
                )
        controller = factory()
        controller.authenticate()
        return controller

    def get_active_bridge_fingerprints(self) -> frozenset[str]:
        """Return bridge identities observed as the first hop of a built Tor circuit.

        A configured bridge is not reported as active merely because it was
        pasted or passed a reachability check. We require Tor's authenticated
        ControlPort to report a currently BUILT circuit and match its first hop
        to a fingerprint explicitly present in the bridge record.
        """
        if (
            not self.settings.bridges_enabled
            or self.state is not TorState.READY
            or self._controller is None
        ):
            return frozenset()

        try:
            with self._lock:
                circuits = self._controller.get_circuits()
        except Exception:
            LOGGER.debug("Could not read active Tor circuits for bridge status.", exc_info=True)
            return frozenset()

        active: set[str] = set()
        for circuit in circuits:
            status_value = getattr(circuit, "status", "")
            status = str(getattr(status_value, "value", status_value)).upper().split(".")[-1]
            if status != "BUILT":
                continue
            path = getattr(circuit, "path", ()) or ()
            if not path:
                continue
            try:
                first_hop = str(path[0][0]).upper()
            except (IndexError, TypeError):
                continue
            match = re.search(r"[0-9A-F]{40}", first_hop)
            if match:
                active.add(match.group(0))
        return frozenset(active)

    @staticmethod
    def _port_ready(port: int, timeout: float = 0.2) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=timeout):
                return True
        except OSError:
            return False

    def _emit(self, callback: BootstrapCallback | None, state: TorState, progress: int | None, message: str) -> None:
        self.state = state
        self.bootstrap_progress = progress
        if callback:
            try:
                callback(state, progress, message)
            except Exception:
                LOGGER.exception("Tor status callback failed.")

    def _recent_tor_log_detail(self, *, max_lines: int = 5) -> str:
        """Return bounded recent Tor diagnostics for early process-exit errors."""
        try:
            with self._log_lock:
                with self.log_path.open("rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
                    start = max(self._log_start_offset, size - 8192)
                    handle.seek(start)
                    if start > self._log_start_offset:
                        handle.readline()  # Skip a partial first line from the bounded tail.
                    recent_text = handle.read().decode("utf-8", errors="replace")
            lines = [line.strip() for line in recent_text.splitlines() if line.strip()]
        except OSError as exc:
            return f"Tor log unavailable at {self.log_path}: {exc}"
        if not lines:
            return f"Tor log is empty ({self.log_path})."
        # Keep the user-facing error actionable without flooding the notification UI.
        recent = " | ".join(line[-220:] for line in lines[-max_lines:])
        return f"Recent Tor log ({self.log_path}): {recent}"

    @staticmethod
    def _parse_bootstrap_log_line(line: str) -> tuple[int, str] | None:
        """Parse bootstrap progress emitted to Tor's configured notice log."""
        match = re.search(r"\bPROGRESS=(\d{1,3})\b", line, re.IGNORECASE)
        if match:
            progress = int(match.group(1))
            if not 0 <= progress <= 100:
                return None
            summary = re.search(r'\bSUMMARY=(?:"([^"]*)"|(.*?))(?:\s+\w+=|$)', line, re.IGNORECASE)
            tag = re.search(r"\bTAG=([A-Za-z0-9_-]+)", line, re.IGNORECASE)
            detail = (summary.group(1) or summary.group(2) or "").strip() if summary else ""
            if not detail:
                detail = tag.group(1).replace("_", " ") if tag else "Tor bootstrap in progress"
            return progress, detail

        match = re.search(
            r"\bBootstrapped\s+(\d{1,3})%\s*(?:\(([^)]*)\))?\s*:?[ \t]*(.*)$",
            line,
            re.IGNORECASE,
        )
        if match:
            progress = int(match.group(1))
            if not 0 <= progress <= 100:
                return None
            stage = (match.group(2) or "").replace("_", " ").strip()
            summary = match.group(3).strip()
            detail = summary or stage or "Tor bootstrap in progress"
            return progress, detail
        return None

    def _read_bootstrap_log_updates(self) -> list[tuple[int, str]]:
        """Read newly appended Tor log lines and extract real bootstrap progress."""
        with self._log_lock:
            try:
                with self.log_path.open("rb") as handle:
                    handle.seek(0, os.SEEK_END)
                    size = handle.tell()
                    if size < self._bootstrap_log_offset:
                        # The active log was cleared or compacted by another owner.
                        self._bootstrap_log_offset = size
                        self._bootstrap_log_pending = b""
                        return []
                    handle.seek(self._bootstrap_log_offset)
                    chunk = handle.read()
                    self._bootstrap_log_offset = handle.tell()
            except OSError:
                return []
            if not chunk:
                return []

            payload = self._bootstrap_log_pending + chunk
            lines = payload.split(b"\n")
            self._bootstrap_log_pending = lines.pop() if lines else b""
            updates: list[tuple[int, str]] = []
            for raw_line in lines:
                parsed = self._parse_bootstrap_log_line(raw_line.decode("utf-8", errors="replace").strip())
                if parsed is None or parsed == self._last_log_bootstrap_report:
                    continue
                self._last_log_bootstrap_report = parsed
                updates.append(parsed)
            return updates

    def _start_log_pump(self, process) -> None:
        """Drain Tor stdout on a dedicated thread and persist it with a size cap."""
        stream = getattr(process, "stdout", None)
        reader = getattr(stream, "read1", None) or getattr(stream, "read", None)
        if not callable(reader):
            return
        thread = threading.Thread(
            target=self._pump_log_stream,
            args=(stream, reader),
            name=f"tor-log-{getattr(process, 'pid', 'worker')}",
            daemon=True,
        )
        self._log_pump_thread = thread
        thread.start()

    def _pump_log_stream(self, stream, reader) -> None:
        """Drain Tor stdout even when a log write fails, so the child pipe cannot fill."""
        try:
            while True:
                try:
                    chunk = reader(64 * 1024)
                except (OSError, ValueError):
                    LOGGER.debug("Tor log pipe closed while its output pump was reading.", exc_info=True)
                    break
                if not chunk:
                    break

                try:
                    with self._log_lock:
                        handle = self._log_handle
                        if handle is None or handle.closed:
                            break
                        trimmed, chunk_start = append_bounded_log_chunk(
                            handle, chunk, self._log_max_bytes
                        )
                        if trimmed:
                            # File offsets changed during compaction. Start incremental
                            # bootstrap parsing at the beginning of this new output chunk,
                            # not at byte zero: retained history may contain a stale
                            # Bootstrapped 100% notice from a previous Tor session.
                            self._log_start_offset = chunk_start
                            self._bootstrap_log_offset = chunk_start
                            if chunk_start == 0:
                                self._bootstrap_log_pending = b""
                except (OSError, ValueError):
                    # Do not stop consuming stdout when storage is temporarily
                    # unavailable (for example, a full disk). Tor must not block
                    # because its diagnostic pipe stopped being drained.
                    LOGGER.error(
                        "Could not persist a Tor log chunk; continuing to drain stdout.",
                        exc_info=True,
                    )
                except Exception:
                    LOGGER.exception(
                        "Unexpected Tor log write error; continuing to drain stdout."
                    )
        finally:
            try:
                stream.close()
            except (OSError, ValueError):
                pass

    def set_log_max_bytes(self, max_bytes: int) -> bool:
        """Change this manager's live log cap and immediately trim its current file."""
        if type(max_bytes) is not int or max_bytes < 1024 * 1024:
            raise TorManagerError("Tor log size limit must be at least 1 MiB.")
        with self._log_lock:
            self._log_max_bytes = max_bytes
            try:
                handle = self._log_handle
                if handle is not None and not handle.closed:
                    trimmed = trim_log_handle(handle, max_bytes)
                else:
                    trimmed = trim_log_file(self.log_path, max_bytes)
                if trimmed:
                    self._log_start_offset = 0
                    self._bootstrap_log_offset = 0
                    self._bootstrap_log_pending = b""
                    self._last_log_bootstrap_report = None
                return trimmed
            except OSError as exc:
                raise TorManagerError(f"Could not enforce the Tor log size limit for {self.log_path}: {exc}") from exc

    def clear_log_file(self) -> None:
        """Clear the current Tor log while retaining the active output pump."""
        with self._log_lock:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            handle = self._log_handle
            try:
                if handle is not None and not handle.closed:
                    handle.flush()
                    os.ftruncate(handle.fileno(), 0)
                    handle.seek(0, os.SEEK_END)
                else:
                    with self.log_path.open("wb"):
                        pass
            except OSError as exc:
                raise TorManagerError(f"Could not clear Tor log file {self.log_path}: {exc}") from exc
            self._log_start_offset = 0
            self._bootstrap_log_offset = 0
            self._bootstrap_log_pending = b""
            self._last_log_bootstrap_report = None

    @staticmethod
    def _summarize_process_output(output: str | None, *, max_lines: int = 5) -> str:
        lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
        return " | ".join(line[-220:] for line in lines[-max_lines:])

    def _scope_identity(self) -> tuple[int, int, int] | None:
        """Return (Tor PID, cgroup ID, cgroup hierarchy level) for the managed scope."""
        if not self._scope_unit:
            return None
        try:
            result = self._run_factory(
                ["systemctl", "--user", "show", "--property=ControlGroup", "--value", self._scope_unit],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, timeout=5, check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        relative = (result.stdout or "").strip()
        if not relative.startswith("/") or ".." in Path(relative).parts:
            return None
        cgroup_path = Path("/sys/fs/cgroup") / relative.lstrip("/")
        try:
            cgroup_id = int(cgroup_path.stat().st_ino)
            cgroup_level = len([part for part in relative.split("/") if part])
            pids = [int(value) for value in (cgroup_path / "cgroup.procs").read_text().split() if value.isdecimal()]
        except (OSError, ValueError):
            return None
        expected_executable = Path(self.settings.executable).resolve()
        for pid in pids:
            try:
                process = psutil.Process(pid)
                executable = Path(process.exe()).resolve()
                command = process.cmdline()
            except (psutil.Error, OSError, RuntimeError):
                continue
            if executable == expected_executable and str(self.torrc_path) in command:
                return pid, cgroup_id, cgroup_level
        return None

    def _allow_managed_tor_cgroup(self) -> bool:
        if not self.settings.isolate_in_cgroup or self._tor_pid is not None:
            return self._tor_pid is not None
        identity = self._scope_identity()
        if identity is None:
            return False
        tor_pid, cgroup_id, cgroup_level = identity
        callback = self.settings.cgroup_callback
        if callback is None:
            raise TorManagerError("The Tor cgroup firewall callback is unavailable.")
        callback(cgroup_id, cgroup_level)
        self._tor_pid = tor_pid
        self._tor_cgroup_id = cgroup_id
        self._tor_cgroup_level = cgroup_level
        self._persist_process_identity(tor_pid)
        LOGGER.info("Tor network access restricted to cgroup id=%s level=%s.", cgroup_id, cgroup_level)
        return True

    def start(self, on_status: BootstrapCallback | None = None) -> None:
        cancel_event = self._start_cancel_event

        def cancellation_requested() -> bool:
            return self._stop_requested.is_set() or bool(
                cancel_event is not None and cancel_event.is_set()
            )

        with self._lock:
            if self._stop_requests:
                raise TorManagerError("A Tor stop operation is still in progress.")
            if not self._start_lock.acquire(blocking=False):
                raise TorManagerError("A Tor start operation is already in progress.")
        try:
            with self._lock:
                if self._stop_requests:
                    raise TorManagerError("Tor startup was cancelled because a stop operation is pending.")
                identity = self.process_identity_snapshot()
                if identity.get("alive"):
                    if self.state is TorState.READY and identity.get("verified"):
                        # In cgroup mode Popen owns the systemd-run client, not
                        # Tor itself. The wrapper may have exited while the
                        # verified Tor child is still serving this instance.
                        return
                    if not identity.get("verified"):
                        raise TorManagerError(
                            "A Tor PID is still alive but its process identity cannot be verified. "
                            "Stop/reconcile it before attempting another start."
                        )
                    raise TorManagerError("Tor is already starting or running.")

                # A stale Popen wrapper or process record must be reconciled
                # before this manager reuses its own DataDirectory lock.
                if (
                    self.process is not None
                    or self._data_directory_lock_handle is not None
                    or self.process_state_path.exists()
                ):
                    self._stop_orphaned_process()

                self._stop_requested.clear()
                if cancel_event is not None and cancel_event.is_set():
                    raise TorManagerError("Tor startup was cancelled before launch.")
                self.last_error = None
                self._emit(on_status, TorState.STARTING, 0, "Validating Tor configuration.")
            executable = Path(self.settings.executable).expanduser().resolve()
            if not executable.is_file():
                raise TorManagerError(f"Tor executable not found: {executable}")
            if os.name != "nt" and not os.access(executable, os.X_OK):
                raise TorManagerError(f"Tor executable is not executable: {executable}")

            self.data_directory.mkdir(parents=True, exist_ok=True)
            self._acquire_data_directory_lock()
            self._stop_stale_managed_tor_processes()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                self.data_directory.chmod(0o700)
                self.log_path.parent.chmod(0o700)
            torrc_text = self.render_torrc()
            fd, temp_name = tempfile.mkstemp(prefix=".torrc-", suffix=".tmp", dir=self.data_directory)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as config_file:
                    config_file.write(torrc_text)
                    config_file.flush()
                    os.fsync(config_file.fileno())
                if os.name != "nt":
                    os.chmod(temp_name, 0o600)
                os.replace(temp_name, self.torrc_path)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)

            try:
                check = self._run_factory(
                    [str(executable), "-f", str(self.torrc_path), "--verify-config"],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, timeout=10, check=False,
                    **hidden_subprocess_kwargs(),
                )
            except subprocess.TimeoutExpired as exc:
                raise TorManagerError("Tor configuration validation timed out.") from exc
            if check.returncode != 0:
                details = self._summarize_process_output(check.stdout)
                lowered_details = details.lower()
                # Read the preference from this manager instance; no local
                # variable named "settings" exists in start().
                bridges_enabled = bool(self.settings.bridges_enabled)
                if bridges_enabled and "key digest for bridge is wrong length" in lowered_details:
                    raise TorManagerError(
                        "Tor rejected a bridge identity fingerprint because its digest has the wrong length. "
                        "A supplied bridge fingerprint must be the complete 40-character hexadecimal value. "
                        "Copy the bridge line directly from the Tor Project bridge source; do not paste a nickname, "
                        "partial fingerprint, or hashed fingerprint. "
                        + self._bridge_input_shape_diagnostics(self._effective_bridge_text())
                        + " Tor diagnostics: "
                        + (details or "no further details")
                    )
                if bridges_enabled and (
                    "bridge line did not parse" in lowered_details
                    or "is not a k=v value" in lowered_details
                    or "is not a k=v item" in lowered_details
                ):
                    raise TorManagerError(
                        "Tor rejected one of the configured Bridge records. IPv6 endpoints must be written as "
                        "[address]:port without quotes, followed by the bridge fingerprint and transport parameters "
                        "(for example url=… and ver=0.0.1 for WebTunnel). TorProxy now removes quotes around IPv6 "
                        "endpoints automatically; if this error persists, check that the complete bridge line was "
                        "pasted and contains its fingerprint/required parameters. Tor diagnostics: "
                        + (details or "no further details")
                    )
                raise TorManagerError(
                    "Tor rejected its configuration: "
                    + (details or "unknown validation error")
                )

            self._log_handle = self.log_path.open("a+b", buffering=0)
            trim_log_handle(self._log_handle, self._log_max_bytes)
            self._log_handle.seek(0, os.SEEK_END)
            self._log_start_offset = self._log_handle.tell()
            self._bootstrap_log_offset = self._log_start_offset
            self._bootstrap_log_pending = b""
            self._last_log_bootstrap_report = None
            kwargs = {
                "stdin": subprocess.DEVNULL,
                # Drain the child pipe on a separate thread. A GUI/log reader never
                # competes with Tor for stdout and a full pipe cannot stall Tor.
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "bufsize": 0,
                "close_fds": True,
            }
            child_environment = self._child_process_environment()
            if child_environment != os.environ:
                kwargs["env"] = child_environment
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            else:
                kwargs["start_new_session"] = True
            launch_command = [str(executable), "-f", str(self.torrc_path)]
            if cancellation_requested():
                raise TorManagerError("Tor startup was cancelled before launch.")
            if self.settings.isolate_in_cgroup:
                systemd_run = shutil.which("systemd-run")
                if not systemd_run or not shutil.which("systemctl"):
                    raise TorManagerError("A systemd user manager is required for Linux Kill Switch isolation.")
                self._scope_unit = "torproxy-tor-" + uuid.uuid4().hex[:12] + ".scope"
                launch_command = [systemd_run, "--user", "--scope", "--unit", self._scope_unit, "--quiet", "--", *launch_command]
            with self._lock:
                # Stop may have been requested after the earlier preflight check
                # while Tor configuration was being verified. Recheck under the
                # same lock used by stop() to snapshot the child reference so a
                # cancelled start cannot launch after its DataDirectory lock is
                # released.
                if cancellation_requested():
                    raise TorManagerError("Tor startup was cancelled before the child process was launched.")
                self.process = self._popen_factory(launch_command, **kwargs)
                launched_process = self.process
            self._start_log_pump(launched_process)
            if not self.settings.isolate_in_cgroup:
                self._persist_process_identity(int(launched_process.pid))
            deadline = time.monotonic() + self.settings.startup_timeout_seconds
            last_detail = "Waiting for Tor ControlPort."
            handshake_warning_reported = False
            while time.monotonic() < deadline:
                if cancellation_requested():
                    raise TorManagerError("Tor startup was cancelled.")
                proc = self.process
                if proc is None or proc.poll() is not None:
                    code = None if proc is None else proc.returncode
                    detail = self._recent_tor_log_detail()
                    if "another Tor process is running with the same data directory" in detail.lower():
                        raise TorManagerError(
                            f"Another Tor process is already using data directory {self.data_directory}. "
                            "Stop that process before retrying; TorProxy will not terminate an unmanaged process. "
                            + detail
                        )
                    raise TorManagerError(
                        f"Tor exited unexpectedly during startup (exit code {code}). {detail}"
                    )
                for log_progress, log_detail in self._read_bootstrap_log_updates():
                    last_detail = log_detail
                    self._emit(on_status, TorState.BOOTSTRAPPING, log_progress, log_detail)
                if self.settings.isolate_in_cgroup and not self._allow_managed_tor_cgroup():
                    time.sleep(0.1)
                    continue
                if self.settings.bridges_enabled:
                    diagnostic = self._recent_tor_log_detail(max_lines=20)
                    lowered_diagnostic = diagnostic.lower()
                    if any(marker in lowered_diagnostic for marker in (
                        "createprocessa() failed",
                        "failed to start process",
                        "failed at launch",
                    )):
                        raise TorManagerError(
                            "Tor could not launch the bundled bridge transport executable. "
                            "Check the transport executable path and its file permissions. The bridge itself "
                            "has not been shown to be offline. Live Tor log details: " + diagnostic
                        )
                    if "tls: curvepreferences includes unsupported curve" in lowered_diagnostic:
                        # This specific message is emitted inside Go's crypto/tls
                        # when Lyrebird selects a CurveID unsupported by its TLS
                        # runtime. It is a local transport/runtime incompatibility,
                        # not a remote bridge refusal. If all configured bridges
                        # need WebTunnel, waiting or cycling the same endpoints
                        # cannot repair the local TLS configuration.
                        try:
                            configured_bridges = self._parse_bridges(self.settings.bridges)
                        except TorManagerError:
                            configured_bridges = []
                        if not self._has_non_webtunnel_bridge_alternative(configured_bridges):
                            bundle_hint = ""
                            try:
                                bundle_root = self.settings.executable.resolve().parents[1].name
                                bundle_version = bundle_root.rsplit("-", 1)[-1]
                                from updater import tor_version_channel

                                if tor_version_channel(bundle_version).startswith("Alpha"):
                                    bundle_hint = (
                                        f" The selected Expert Bundle {bundle_version} is an alpha prerelease. "
                                        "Install a current stable Expert Bundle from Home → Bundles, then select "
                                        "Use as default; alpha builds are intentionally opt-in."
                                    )
                            except (AttributeError, IndexError, OSError, ValueError, RuntimeError):
                                pass
                            raise TorManagerError(
                                "The bundled Lyrebird WebTunnel transport cannot negotiate TLS with its "
                                "selected Go/TLS runtime ('CurvePreferences includes unsupported curve'). "
                                "This is a local transport-bundle compatibility error, not evidence that the "
                                "configured WebTunnel bridges are dead. TorProxy preserved all Bridge records "
                                "and will not remove them. " +
                                (
                                    "TorProxy configured utls=none to use Go's native TLS stack; if this error "
                                    "persists, verify that the selected Lyrebird build supports the documented "
                                    "WebTunnel utls=none bridge option and inspect the generated torrc. "
                                    if self.settings.webtunnel_use_default_tls else
                                    "Enable the WebTunnel Go-native TLS compatibility option (utls=none) in "
                                    "Settings → Bridges and restart Tor. "
                                ) + bundle_hint + " Live Tor log details: " + diagnostic
                            )
                        if not handshake_warning_reported:
                            LOGGER.warning(
                                "Lyrebird's WebTunnel TLS runtime reported an unsupported curve, but a "
                                "non-WebTunnel bridge transport is configured. Continuing bootstrap so Tor "
                                "can try that independent transport; no bridge records will be pruned."
                            )
                            handshake_warning_reported = True
                    elif self._has_ambiguous_bridge_handshake_error(diagnostic):
                        # A peer TLS alert or malformed reply is an endpoint/
                        # handshake outcome, not proof that the configured
                        # transport implementation itself is unusable.
                        if not handshake_warning_reported:
                            LOGGER.warning(
                                "Lyrebird reported an inconclusive remote TLS handshake failure. "
                                "Continuing Tor bootstrap; this is not proof that bridge records are dead."
                            )
                            handshake_warning_reported = True
                    if "no configured transport called" in lowered_diagnostic:
                        transport_match = re.search(
                            r'no configured transport called\s+["\']([^"\']+)["\']',
                            diagnostic,
                            re.IGNORECASE,
                        )
                        transport_name = transport_match.group(1) if transport_match else "a configured bridge transport"
                        raise TorManagerError(
                            f"Tor cannot use the configured {transport_name} bridge because the selected "
                            "Lyrebird executable did not register that transport. Update the Tor Expert Bundle "
                            "from the updater, select a bundle that supports this transport, and open Live Tor log "
                            f"for details. {diagnostic}"
                        )

                try:
                    if self._controller is None:
                        if not self._port_ready(self.settings.control_port):
                            time.sleep(0.25)
                            continue
                        self._controller = self._connect_controller()
                        reported_pid = self._controller.get_info("process/pid", None)
                        if (reported_pid is None or not str(reported_pid).isdecimal()
                                or int(reported_pid) != int(self._tor_pid if self.settings.isolate_in_cgroup else proc.pid)):
                            try:
                                self._controller.close()
                            except Exception:
                                pass
                            self._controller = None
                            raise TorManagerError(
                                "The authenticated ControlPort did not identify the Tor process started by this application."
                            )
                    phase = self._controller.get_info("status/bootstrap-phase", "")
                    match = re.search(r"PROGRESS=(\d+)", phase)
                    progress = int(match.group(1)) if match else None
                    last_detail = phase[:240] if phase else "Tor is responding on the authenticated ControlPort."
                    socks_ready = (
                        self.settings.socks_port in (None, 0)
                        or self._port_ready(self.settings.socks_port)
                    )
                    if progress is not None and progress >= 100 and socks_ready:
                        detail = (
                            "Tor bootstrap completed; no SOCKS listener is configured."
                            if self.settings.socks_port in (None, 0)
                            else "Tor bootstrap completed; SOCKS listener is accepting connections."
                        )
                        self._emit(on_status, TorState.READY, 100, detail)
                        return
                    self._emit(on_status, TorState.BOOTSTRAPPING, progress, last_detail)
                except TorManagerError:
                    raise
                except Exception as exc:
                    last_detail = f"Tor control/bootstrap check failed: {type(exc).__name__}"
                    if self._controller is not None:
                        try:
                            self._controller.close()
                        except Exception:
                            pass
                        self._controller = None
                    LOGGER.debug("%s", last_detail)
                time.sleep(0.5)
            if self.settings.bridges_enabled:
                diagnostic = self._recent_tor_log_detail(max_lines=30)
                if "tls: curvepreferences includes unsupported curve" in diagnostic.lower():
                    raise TorManagerError(
                        f"Tor did not reach verified readiness within {self.settings.startup_timeout_seconds:.0f}s. "
                        "Lyrebird reported an unsupported TLS curve, but a non-WebTunnel alternative was present "
                        "and Tor was allowed to try it. No usable Tor connection was verified. This is not proof "
                        "that all configured bridges are offline. TorProxy preserved the entire Bridge list and "
                        "did not prune any record. Select a verified stable Expert Bundle if the selected alpha "
                        "transport bundle continues to report this runtime incompatibility. Live Tor log details: "
                        + diagnostic
                    )
                if self._has_ambiguous_bridge_handshake_error(diagnostic):
                    raise TorManagerError(
                        f"Tor did not reach verified readiness within {self.settings.startup_timeout_seconds:.0f}s. "
                        "Lyrebird recorded one or more remote TLS alerts or unrecognized handshake replies. Tor "
                        "was allowed to continue trying the configured bridges for the full startup window, but "
                        "no working Tor connection was verified. These peer errors do not prove that the whole "
                        "transport bundle is incompatible or that every bridge is offline. TorProxy preserved "
                        "the complete Bridge list and did not prune records based on these ambiguous outcomes. "
                        "Inspect the live log or try a different WebTunnel url=/servername/utls configuration. "
                        "Live Tor log details: " + diagnostic
                    )
            raise TorManagerError(f"Tor did not become ready within {self.settings.startup_timeout_seconds:.0f}s. Last status: {last_detail}")
        except Exception as exc:
            self.last_error = str(exc)
            was_stopped = cancellation_requested()
            try:
                self._terminate_process()
            except Exception as cleanup_exc:
                # Never release the DataDirectory lock or forget a child process
                # that survived forced termination. The cleanup failure is the
                # actionable terminal state, with the startup error retained.
                message = f"{exc} Tor cleanup also failed: {cleanup_exc}"
                self.last_error = message
                self._emit(on_status, TorState.FAILED, None, message)
                raise TorManagerError(message) from cleanup_exc
            self._release_data_directory_lock()
            self._emit(on_status, TorState.STOPPED if was_stopped else TorState.FAILED, None, self.last_error)
            if isinstance(exc, TorManagerError):
                if was_stopped:
                    # Worker.run() treats this marker as a normal cancellation,
                    # not an unexpected background task failure. It is only
                    # set after the child and DataDirectory lock were cleaned.
                    exc.expected_cancellation = True
                raise
            error = TorManagerError(str(exc))
            if was_stopped:
                error.expected_cancellation = True
            raise error from exc
        finally:
            self._start_lock.release()

    def send_control_command(self, command: str):
        """Send one control-protocol command through the authenticated private controller.

        Callers must never log the command: ADD_ONION may contain private keys.
        """
        if not isinstance(command, str) or not command.strip() or any(ch in command for ch in "\r\n\0"):
            raise TorManagerError("A single valid Tor ControlPort command is required.")
        with self._lock:
            if self.state is not TorState.READY:
                raise TorManagerError("Tor is not ready; ControlPort commands are unavailable.")
            controller = self._controller
            if controller is not None:
                alive = getattr(controller, "is_alive", None)
                if callable(alive):
                    try:
                        if not alive():
                            controller.close()
                            controller = None
                            self._controller = None
                    except Exception:
                        try:
                            controller.close()
                        except Exception:
                            pass
                        controller = None
            if controller is None:
                if not self._port_ready(self.settings.control_port):
                    raise TorManagerError("The authenticated Tor ControlPort is not accepting connections.")
                try:
                    controller = self._connect_controller()
                    process = self.process
                    expected_pid = self._tor_pid if self.settings.isolate_in_cgroup else (
                        process.pid if process is not None else None
                    )
                    reported_pid = controller.get_info("process/pid", None)
                    if (
                        expected_pid is None
                        or reported_pid is None
                        or not str(reported_pid).isdecimal()
                        or int(reported_pid) != int(expected_pid)
                    ):
                        controller.close()
                        raise TorManagerError(
                            "The reconnected ControlPort did not identify the Tor process owned by this runtime."
                        )
                    self._controller = controller
                except TorManagerError:
                    raise
                except Exception as exc:
                    raise TorManagerError(
                        f"Could not re-authenticate to the Developer Tor ControlPort ({type(exc).__name__})."
                    ) from exc
            try:
                return controller.msg(command)
            except Exception as exc:
                # Do not retry commands after a transmission failure: the daemon may
                # have processed an ADD_ONION before the reply was lost. Callers can
                # reconnect on their next explicit action without creating duplicates.
                if not bool(getattr(controller, "is_alive", lambda: True)()):
                    try:
                        controller.close()
                    except Exception:
                        pass
                    self._controller = None
                raise TorManagerError(
                    f"Tor ControlPort command failed ({type(exc).__name__})."
                ) from exc

    def request_new_identity(self) -> float:
        with self._lock:
            if self.state is not TorState.READY or self._controller is None:
                raise TorManagerError("Tor is not ready; identity changes are unavailable.")
            wait = float(self._controller.get_newnym_wait())
            if wait > 0:
                return wait
            try:
                from stem import Signal
            except ImportError as exc:
                raise TorManagerError("The Stem library is required to request a new identity.") from exc
            self._controller.signal(Signal.NEWNYM)
            return 0.0

    def _terminate_process(self, *, force: bool = False) -> None:
        """Serialize every controller/process termination attempt for this instance."""
        with self._termination_lock:
            self._terminate_process_locked(force=force)

    def _terminate_process_locked(self, *, force: bool = False) -> None:
        # Capture children while the authenticated Tor process still exists.
        # Popen.kill() only kills the root process on Windows and POSIX; managed
        # bridge transports must not be left behind when Tor is force-stopped.
        tor_process = self._recorded_tor_process()
        owned_descendants = self._snapshot_owned_descendants(
            [tor_process] if tor_process is not None else []
        )
        with self._lock:
            controller, self._controller = self._controller, None
            process = self.process
        if controller is not None:
            try:
                controller.close()
            except Exception:
                pass
        if self._scope_unit:
            try:
                command = (
                    ["systemctl", "--user", "kill", "--kill-whom=all", "--signal=SIGKILL", self._scope_unit]
                    if force else ["systemctl", "--user", "stop", self._scope_unit]
                )
                self._run_factory(
                    command,
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, timeout=5 if force else max(10, int(self.settings.shutdown_timeout_seconds) + 5),
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                LOGGER.exception("Could not stop the dedicated Tor systemd scope.")
        if process is not None and process.poll() is None:
            try:
                if force:
                    process.kill()
                    process.wait(timeout=2)
                else:
                    process.terminate()
                    process.wait(timeout=self.settings.shutdown_timeout_seconds)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired as exc:
                    message = (
                        "Tor did not exit after graceful termination and forced kill. "
                        "Its process ownership and DataDirectory lock are being retained."
                    )
                    self.last_error = message
                    self.state = TorState.FAILED
                    raise TorManagerError(message) from exc
            except OSError as exc:
                if process.poll() is None:
                    message = f"Could not terminate the managed Tor process: {exc}"
                    self.last_error = message
                    self.state = TorState.FAILED
                    raise TorManagerError(message) from exc
            if process.poll() is None:
                message = (
                    "Tor still appears to be running after the shutdown request. "
                    "Its process ownership and DataDirectory lock are being retained."
                )
                self.last_error = message
                self.state = TorState.FAILED
                raise TorManagerError(message)
        # systemd scopes normally kill all descendants together, but verify the
        # captured process tree on every platform before discarding ownership.
        self._stop_owned_descendants(owned_descendants, force=force)
        if self.settings.cgroup_callback is not None and (
            self._scope_unit is not None or self._tor_cgroup_id is not None
        ):
            try:
                self.settings.cgroup_callback(None, None)
            except Exception:
                LOGGER.exception("Could not remove the stale Tor cgroup firewall exception; the default-drop policy remains active.")
        self._stop_recorded_process(force=force)
        pump = self._log_pump_thread
        if pump is not None and pump is not threading.current_thread():
            pump.join(timeout=3.0)
            if pump.is_alive():
                stream = getattr(process, "stdout", None) if process is not None else None
                try:
                    if stream is not None:
                        stream.close()
                except (OSError, ValueError):
                    pass
                pump.join(timeout=1.0)
            if not pump.is_alive():
                self._log_pump_thread = None
            else:
                LOGGER.warning("Tor log output pump is still unwinding after process shutdown.")
                raise TorManagerError(
                    "Tor's output pipe is still being drained. Process ownership and the DataDirectory lock are retained; retry Stop after the log reader exits."
                )
        self._tor_pid = None
        self._tor_cgroup_id = None
        self._tor_cgroup_level = None
        self._scope_unit = None
        with self._lock:
            if process is not None and self.process is process:
                self.process = None
        if self._log_pump_thread is None:
            with self._log_lock:
                if self._log_handle is not None:
                    try:
                        self._log_handle.close()
                    except OSError:
                        pass
                    self._log_handle = None

    def _stop_serialized(self, *, force: bool) -> None:
        """Cancel startup, wait for its owner to unwind, then reconcile the child once."""
        # Signal cancellation before taking the manager lock. The start thread
        # may currently be inside a slow Popen/CreateProcess call while holding
        # that lock; Stop must still publish the cancellation immediately.
        self._stop_requested.set()
        cancel_event = self._start_cancel_event
        if cancel_event is not None:
            cancel_event.set()
        with self._lock:
            self._stop_requests += 1
            # Reapply under the lock in case a racing start cleared the shared
            # event between the early signal and acquiring this lock.
            self._stop_requested.set()
            if self._start_cancel_event is not None:
                self._start_cancel_event.set()

        # start() owns this lock from before DataDirectory acquisition through
        # its failure cleanup. Waiting here prevents Stop from releasing a
        # directory lock while the startup thread is still writing torrc or
        # creating a child. The timeout fails closed and retains ownership.
        wait_seconds = max(
            10.0,
            float(self.settings.startup_timeout_seconds) + 10.0,
            float(self.settings.shutdown_timeout_seconds) + 5.0,
        )
        acquired = self._start_lock.acquire(timeout=wait_seconds)
        try:
            if not acquired:
                message = (
                    "Tor startup did not unwind after cancellation within the bounded shutdown window. "
                    "Its DataDirectory lock and process ownership were retained; retry Stop after inspecting the worker."
                )
                self.last_error = message
                self.state = TorState.FAILED
                self._emit(None, TorState.FAILED, None, message)
                raise TorManagerError(message)

            detail = "Force-stopping the managed Tor process." if force else "Stopping the managed Tor process."
            self._emit(None, TorState.STOPPING, None, detail)
            if self.process is None and (self.process_state_path.exists() or self.torrc_path.exists()):
                self._stop_orphaned_process(force=force)
                self._emit(None, TorState.STOPPED, None, "Previous Tor process reconciled; no managed child remains.")
                return

            self._terminate_process(force=force)
            self._release_data_directory_lock()
            self._emit(
                None,
                TorState.STOPPED,
                None,
                "Tor process was force-stopped." if force else "Tor stopped.",
            )
        except Exception as exc:
            self.last_error = str(exc)
            self._emit(None, TorState.FAILED, None, self.last_error)
            raise
        finally:
            if acquired:
                self._start_lock.release()
            with self._lock:
                self._stop_requests = max(0, self._stop_requests - 1)

    def stop(self) -> None:
        self._stop_serialized(force=False)

    def force_stop(self) -> None:
        """Immediately kill the owned Tor process after any startup attempt unwinds."""
        self._stop_serialized(force=True)
