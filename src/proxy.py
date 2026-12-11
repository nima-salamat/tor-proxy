"""Threaded HTTP proxy with explicit opt-in LAN binding and bounded accounting."""
from __future__ import annotations

import errno
import ipaddress
import json
import os
import logging
import queue
import sqlite3
import select
import socket
import threading
import time
import tempfile
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import urlsplit

import socks

from config import CONFIG
from torproxy.host_rules import HostRuleError, HostRules, normalize_hostname
from torproxy.paths import user_directories
from torproxy.app_exclusions import (
    is_app_excluded,
    register_exclusion_change_listener,
    resolve_proxy_client_executable,
    unregister_exclusion_change_listener,
)
from torproxy.traffic_history import TrafficHistoryStore
from utils import resource_path

SRC_ROOT = Path(__file__).resolve().parent / "src"
if SRC_ROOT.is_dir() and str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

logger = logging.getLogger(__name__)
BLOCKED_FILE = "blocked_hosts.json"
EXCLUDE_FILE = "exclude_hosts.json"
MAX_REQUEST_BODY_BYTES = 32 * 1024 * 1024
SOCKET_TIMEOUT_SECONDS = 30.0
# The Main Tor SOCKS gateway permits one shared 125-second backend-connect
# window, matching Tor's default 120-second SocksTimeout with a small margin.
TOR_SOCKS_CONNECT_TIMEOUT_SECONDS = 135.0
REQUEST_READ_TIMEOUT_SECONDS = 30.0
RELAY_IDLE_TIMEOUT_SECONDS = 120.0
RELAY_SHUTDOWN_POLL_SECONDS = 0.25

_rule_lock = threading.RLock()
_blocked_rules = HostRules()
_excluded_rules = HostRules()
_local_onion_resolver_lock = threading.RLock()
_local_onion_target_resolver = None
queue_bytes: queue.Queue[tuple[float, int, str | None]] = queue.Queue(maxsize=65536)
_traffic_direction_lock = threading.Lock()
_traffic_direction_totals = {"upload": 0, "download": 0}
_accounting_drop_lock = threading.Lock()
_accounting_dropped_events = 0


def get_traffic_direction_snapshot() -> dict[str, int]:
    """Return thread-safe in-process upload/download byte totals."""
    with _traffic_direction_lock:
        return dict(_traffic_direction_totals)


def __getattr__(name: str):
    """Provide legacy optional module attributes without eager startup imports."""
    if name == "psutil":
        import psutil as psutil_module

        return psutil_module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _read_system_tun_io_counters() -> tuple[int, int] | None:
    """Read cumulative sent/received bytes from TorProxy's TUN adapter.

    This is sampled by the background accounting worker, never from a relay
    socket callback, so interface polling cannot add latency to user traffic.
    """
    try:
        import psutil
    except ImportError:
        logger.debug("psutil is unavailable; TUN interface counters are disabled.")
        return None

    try:
        counters = psutil.net_io_counters(pernic=True) or {}
    except (OSError, RuntimeError, AttributeError, TypeError, psutil.Error):
        logger.debug("Could not read per-interface traffic counters.", exc_info=True)
        return None
    for name, counter in counters.items():
        if str(name).casefold() in {"torproxy", "torproxy-tun"}:
            try:
                return max(0, int(counter.bytes_sent)), max(0, int(counter.bytes_recv))
            except (AttributeError, TypeError, ValueError, OverflowError):
                return None
    return None


def _rules_path(filename: str) -> Path:
    return user_directories().config / filename


def _atomic_json(path: Path, value: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + "-", suffix=".tmp", dir=path.parent)
    temp = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if temp.stat().st_size > 1024 * 1024:
            raise ValueError("Host rule file is too large.")
        if os.name != "nt":
            temp.chmod(0o600)
        os.replace(temp, path)
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _load_rules(filename: str) -> HostRules:
    path = _rules_path(filename)
    if not path.exists():
        # Import the old working-directory file once, but never write runtime data
        # back into the installation directory.
        legacy = Path(resource_path(filename))
        if legacy.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                raw = json.loads(legacy.read_text(encoding="utf-8"))
                if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
                    rules = HostRules.from_values(raw)
                    _atomic_json(path, rules.as_list())
                    return rules
            except (OSError, ValueError, json.JSONDecodeError):
                logger.warning("Could not migrate legacy host rules from %s.", legacy)
        return HostRules()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
            raise ValueError("expected a JSON list of strings")
        return HostRules.from_values(raw)
    except (OSError, ValueError, json.JSONDecodeError, HostRuleError):
        logger.exception("Could not load host rules from %s; using an empty rule set.", path)
        return HostRules()


def load_blocked() -> None:
    global _blocked_rules
    rules = _load_rules(BLOCKED_FILE)
    with _rule_lock:
        _blocked_rules = rules


def add_to_blocked_hosts(host: str) -> bool:
    global _blocked_rules
    rule = HostRules.from_values([host]).rules[0]
    with _rule_lock:
        if rule in _blocked_rules.rules:
            return False
        updated = _blocked_rules.add(host)
        _atomic_json(_rules_path(BLOCKED_FILE), updated.as_list())
        _blocked_rules = updated
    return True


def get_blocked() -> list[str]:
    with _rule_lock:
        return _blocked_rules.as_list()


def remove_blocked(host: str) -> None:
    global _blocked_rules
    with _rule_lock:
        updated = _blocked_rules.remove(host)
        # Persist first: a failed disk write must not silently disable a live block rule.
        _atomic_json(_rules_path(BLOCKED_FILE), updated.as_list())
        _blocked_rules = updated


def save_blocked() -> None:
    _atomic_json(_rules_path(BLOCKED_FILE), get_blocked())


def load_exclude() -> None:
    global _excluded_rules
    rules = _load_rules(EXCLUDE_FILE)
    with _rule_lock:
        _excluded_rules = rules


def add_to_exclude_hosts(host: str) -> bool:
    global _excluded_rules
    rule = HostRules.from_values([host]).rules[0]
    with _rule_lock:
        if rule in _excluded_rules.rules:
            return False
        updated = _excluded_rules.add(host)
        _atomic_json(_rules_path(EXCLUDE_FILE), updated.as_list())
        _excluded_rules = updated
    return True


def get_exclude() -> list[str]:
    with _rule_lock:
        return _excluded_rules.as_list()


def remove_exclude(host: str) -> None:
    global _excluded_rules
    with _rule_lock:
        updated = _excluded_rules.remove(host)
        # Keep runtime policy unchanged if the persisted update fails.
        _atomic_json(_rules_path(EXCLUDE_FILE), updated.as_list())
        _excluded_rules = updated


def save_exclude() -> None:
    _atomic_json(_rules_path(EXCLUDE_FILE), get_exclude())


def save_all() -> None:
    save_exclude()
    save_blocked()


def _record_bytes(amount: int, direction: str | None = None) -> None:
    """Enqueue a compact traffic event without waiting for disk or a worker lock."""
    global _accounting_dropped_events
    if amount <= 0:
        return
    normalized_direction = direction if direction in {"upload", "download"} else None
    event = (time.time(), int(amount), normalized_direction)
    try:
        queue_bytes.put_nowait(event)
    except queue.Full:
        # Do not let accounting pressure block socket relay threads. Log sparsely
        # so a burst cannot turn logging itself into a hot-path bottleneck.
        with _accounting_drop_lock:
            _accounting_dropped_events += 1
            dropped = _accounting_dropped_events
        if dropped == 1 or dropped & (dropped - 1) == 0:
            logger.warning(
                "Traffic accounting queue is full; %s byte events have been skipped.",
                dropped,
            )
        return
    if normalized_direction is not None:
        with _traffic_direction_lock:
            _traffic_direction_totals[normalized_direction] += int(amount)


def _safe_data_usage_total() -> int:
    try:
        return max(0, int(CONFIG["data_usage"] or 0))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, OverflowError):
        return 0


def worker_data_usage_tracker(stop_event: threading.Event) -> None:
    """Persist byte-event batches and minute history on the proxy's writer thread."""
    pending_total = 0
    pending_upload = 0
    pending_download = 0
    pending_config_total = 0
    pending_minutes: dict[int, list[int]] = {}
    last_flush = time.monotonic()
    last_config_sync = last_flush
    config_sync_needed = False
    final_write_failures = 0
    history_store = None
    last_tun_counters = _read_system_tun_io_counters()
    last_tun_poll = time.monotonic()

    try:
        try:
            history_store = TrafficHistoryStore(initial_total_bytes=_safe_data_usage_total())
            persisted_total = history_store.get_totals()["total_bytes"]
            if _safe_data_usage_total() != persisted_total:
                try:
                    CONFIG["data_usage"] = persisted_total
                except (OSError, RuntimeError, TypeError, ValueError):
                    config_sync_needed = True
        except Exception:
            history_store = None
            logger.exception("Could not initialize persistent traffic history; retrying in the background.")

        while (
            not stop_event.is_set()
            or not queue_bytes.empty()
            or (pending_total > 0 and final_write_failures < 3)
        ):
            try:
                event = queue_bytes.get(timeout=0.1)
            except queue.Empty:
                event = None

            if event is not None:
                try:
                    if isinstance(event, tuple) and len(event) == 3:
                        event_timestamp, amount, direction = event
                        event_timestamp = float(event_timestamp)
                    else:
                        # Retain compatibility with any legacy integer events already in the queue.
                        event_timestamp, amount, direction = time.time(), event, None
                    amount = max(0, int(amount))
                except (TypeError, ValueError, OverflowError):
                    logger.warning("Ignoring a malformed traffic accounting event.")
                    amount = 0
                    event_timestamp = time.time()
                    direction = None
                if amount:
                    pending_total += amount
                    pending_config_total += amount
                    if direction == "upload":
                        pending_upload += amount
                    elif direction == "download":
                        pending_download += amount
                    bucket_start = max(0, int(event_timestamp // 60) * 60)
                    bucket = pending_minutes.setdefault(bucket_start, [0, 0, 0])
                    bucket[0] += amount
                    if direction == "upload":
                        bucket[1] += amount
                    elif direction == "download":
                        bucket[2] += amount

            now_monotonic = time.monotonic()
            if now_monotonic - last_tun_poll >= 1.0:
                current_tun_counters = _read_system_tun_io_counters()
                if current_tun_counters is None:
                    # Do not count bytes across an interval where the adapter was absent.
                    last_tun_counters = None
                elif last_tun_counters is not None:
                    sent_delta = max(0, current_tun_counters[0] - last_tun_counters[0])
                    received_delta = max(0, current_tun_counters[1] - last_tun_counters[1])
                    if sent_delta:
                        _record_bytes(sent_delta, "upload")
                    if received_delta:
                        _record_bytes(received_delta, "download")
                last_tun_counters = current_tun_counters
                last_tun_poll = now_monotonic

            if config_sync_needed and history_store is not None and now_monotonic - last_config_sync >= 2.0:
                try:
                    CONFIG["data_usage"] = history_store.get_totals()["total_bytes"]
                    config_sync_needed = False
                except (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error):
                    logger.debug("Legacy traffic counter synchronization will be retried.", exc_info=True)
                last_config_sync = now_monotonic

            should_flush = pending_total > 0 and (
                now_monotonic - last_flush >= 1.0
                or (stop_event.is_set() and queue_bytes.empty())
            )
            if not should_flush:
                continue

            try:
                if history_store is None:
                    history_store = TrafficHistoryStore(initial_total_bytes=_safe_data_usage_total())
                totals = history_store.record_batch(
                    total_delta=pending_config_total,
                    upload_delta=pending_upload,
                    download_delta=pending_download,
                    minute_deltas={key: tuple(value) for key, value in pending_minutes.items()},
                    total_floor=_safe_data_usage_total(),
                    now=int(time.time()),
                )
            except Exception:
                logger.exception(
                    "Could not persist proxy traffic history; retaining the pending batch for retry."
                )
                if pending_config_total:
                    try:
                        # Keep the legacy all-time total useful if SQLite is temporarily
                        # unavailable. The minute history and direction totals remain queued
                        # in memory and will be committed when the database can be opened.
                        CONFIG["data_usage"] = _safe_data_usage_total() + pending_config_total
                        pending_config_total = 0
                    except (OSError, RuntimeError, TypeError, ValueError):
                        logger.exception("Could not update the legacy traffic counter fallback.")
                last_flush = time.monotonic()
                if stop_event.is_set() and queue_bytes.empty():
                    final_write_failures += 1
                    if final_write_failures >= 3:
                        logger.error(
                            "Traffic history remained unavailable during shutdown; the legacy total was preserved where possible."
                        )
                    else:
                        time.sleep(0.1 * final_write_failures)
                continue

            pending_total = 0
            pending_upload = 0
            pending_download = 0
            pending_config_total = 0
            pending_minutes.clear()
            final_write_failures = 0
            last_flush = time.monotonic()
            try:
                persisted_total = totals["total_bytes"]
                if _safe_data_usage_total() != persisted_total:
                    CONFIG["data_usage"] = persisted_total
                config_sync_needed = False
            except (OSError, RuntimeError, TypeError, ValueError):
                config_sync_needed = True
                logger.exception("Traffic history was saved but the legacy JSON counter could not be synchronized.")
    finally:
        if history_store is not None:
            try:
                history_store.close()
            except Exception:
                logger.debug("Could not close the traffic history database cleanly.", exc_info=True)


def get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def is_port_free(host: str, port: int, timeout: float = 0.15) -> bool:
    del timeout  # Binding is the correct test; connect_ex can misclassify closed ports.
    try:
        address = ipaddress.ip_address(host)
        if not address.is_loopback:
            return False
        family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.bind((str(address), port))
        return True
    except (OSError, ValueError):
        return False


def _route_for_host(host: str) -> str:
    normalized = normalize_hostname(host)
    with _rule_lock:
        blocked = _blocked_rules
        excluded = _excluded_rules
    if blocked.matches(normalized):
        return "blocked"
    # Onion Services exist only inside Tor. Never let an Exclude rule send
    # their names to the system resolver/direct socket path.
    if normalized.endswith(".onion"):
        return "tor"
    if excluded.matches(normalized):
        return "direct"
    return "tor"


def route_host(host: str) -> str:
    """Return the shared block/direct/Tor route for a destination hostname."""
    return _route_for_host(host)


def set_local_onion_target_resolver(resolver) -> None:
    """Install the resolver for this process's own active public Onion Services."""
    if resolver is not None and not callable(resolver):
        raise TypeError("The local Onion Service resolver must be callable or None.")
    global _local_onion_target_resolver
    with _local_onion_resolver_lock:
        _local_onion_target_resolver = resolver


def _resolve_local_onion_target(host: str, port: int) -> tuple[str, int] | None:
    with _local_onion_resolver_lock:
        resolver = _local_onion_target_resolver
    if resolver is None:
        return None
    try:
        target = resolver(host, port)
    except Exception:
        logger.exception("The local public Onion Service resolver failed.")
        return None
    if target is None:
        return None
    try:
        target_host, target_port = target
        address = ipaddress.ip_address(str(target_host))
        if not address.is_loopback or type(target_port) is not int or not 1 <= target_port <= 65535:
            raise ValueError("The local Onion Service resolver returned a non-loopback endpoint.")
        return str(address), target_port
    except (TypeError, ValueError):
        logger.error("The local public Onion Service resolver returned an invalid endpoint.")
        return None


def _route_for_client(
    host: str,
    port: int,
    client_address: tuple,
    *,
    client_process_path: str | None = None,
) -> tuple[str, tuple[str, int] | None]:
    """Apply host rules first, then an explicitly selected app's direct bypass."""
    route = _route_for_host(host)
    # Blocked-host rules remain authoritative even for an excluded application.
    if route == "blocked":
        return route, None
    is_onion = str(host).rstrip(".").casefold().endswith(".onion")
    # Onion Services are reachable only through Tor. An app bypass must never
    # send their hostnames to the operating-system resolver/direct socket path.
    if (
        route == "tor"
        and not is_onion
        and client_process_path
        and is_app_excluded(client_process_path, "proxy")
    ):
        return "direct", None
    if route != "tor" or not is_onion:
        return route, None
    try:
        peer = ipaddress.ip_address(str(client_address[0]).split("%", 1)[0])
    except (IndexError, TypeError, ValueError):
        return route, None
    if not peer.is_loopback:
        return route, None
    target = _resolve_local_onion_target(host, port)
    if target is None:
        return route, None
    logger.debug("Using the local relay for this process's active public Onion Service.")
    return "local-onion", target


def is_host_blocked(host: str) -> bool:
    """Return whether a normalized destination matches the shared block policy."""
    normalized = normalize_hostname(host)
    with _rule_lock:
        blocked = _blocked_rules
    return blocked.matches(normalized)


def _parse_authority(authority: str, default_port: int | None = None) -> tuple[str, int]:
    if not authority or any(char in authority for char in ("/", "?", "#", "@", "\r", "\n")):
        raise ValueError("Malformed request authority.")

    # Some Python versions accept non-IP text inside square brackets as a
    # hostname. Brackets are reserved for IPv6 literals in an authority, so
    # validate the literal explicitly before urlsplit can normalize it.
    if authority.startswith("["):
        closing = authority.find("]")
        if closing < 0:
            raise ValueError("Malformed bracketed IPv6 authority.")
        literal = authority[1:closing]
        try:
            host = ipaddress.IPv6Address(literal).compressed.lower()
        except ValueError as exc:
            raise ValueError("Bracketed hosts must be valid IPv6 literals.") from exc
        suffix = authority[closing + 1:]
        if not suffix:
            port = default_port
        elif suffix.startswith(":") and suffix[1:].isdecimal():
            try:
                port = int(suffix[1:])
            except ValueError as exc:
                raise ValueError("Invalid destination port.") from exc
        else:
            raise ValueError("Malformed bracketed IPv6 authority.")
        if port is None or not 1 <= port <= 65535:
            raise ValueError("Invalid destination port.")
        return host, port

    parsed = urlsplit("//" + authority)
    if parsed.username or parsed.password or not parsed.hostname:
        raise ValueError("Malformed request authority.")
    try:
        port = parsed.port if parsed.port is not None else default_port
    except ValueError as exc:
        raise ValueError("Invalid destination port.") from exc
    if port is None or not 1 <= port <= 65535:
        raise ValueError("Invalid destination port.")
    return normalize_hostname(parsed.hostname), port


def _register_upstream(server, remote: socket.socket) -> None:
    register = getattr(server, "register_upstream", None)
    if callable(register) and not register(remote):
        try:
            remote.close()
        except OSError:
            pass
        raise OSError("The local HTTP proxy is shutting down.")


def _unregister_upstream(server, remote: socket.socket | None) -> None:
    if remote is None:
        return
    unregister = getattr(server, "unregister_upstream", None)
    if callable(unregister):
        unregister(remote)


def _run_interruptible_upstream_operation(
    operation, server=None, *, thread_name: str, operation_kind: str = "connect"
):
    """Run a blocking resolver/connect outside the HTTP handler's shutdown path.

    On Windows, closing a socket from another thread does not always interrupt
    an in-progress blocking connect immediately. The handler polls the shutdown
    event while a daemon worker owns the blocking operation, so application
    shutdown does not wait for the full network timeout.
    """
    stop_event = getattr(server, "shutdown_event", None)
    if stop_event is None:
        return operation()
    if stop_event.is_set():
        raise OSError("The local HTTP proxy is shutting down.")

    finished = threading.Event()
    results = []
    errors: list[Exception] = []

    def operation_worker() -> None:
        try:
            results.append(operation())
        except Exception as exc:
            errors.append(exc)
        finally:
            unregister = getattr(server, "unregister_operation_worker", None)
            if callable(unregister):
                unregister(threading.current_thread())
            finished.set()

    worker = threading.Thread(
        target=operation_worker,
        name=thread_name,
        daemon=True,
    )
    register = getattr(server, "register_operation_worker", None)
    registered = bool(callable(register))
    if registered:
        try:
            accepted = register(worker, operation_kind=operation_kind)
        except TypeError:
            # Retain compatibility with small downstream server adapters.
            accepted = register(worker)
        if not accepted:
            raise OSError("The local HTTP proxy is shutting down.")
    try:
        worker.start()
    except Exception:
        unregister = getattr(server, "unregister_operation_worker", None)
        if registered and callable(unregister):
            unregister(worker)
        raise
    while not finished.wait(RELAY_SHUTDOWN_POLL_SECONDS):
        if stop_event.is_set():
            raise OSError("The local HTTP proxy is shutting down.")
    if stop_event.is_set():
        raise OSError("The local HTTP proxy is shutting down.")
    if errors:
        raise errors[0]
    return results[0] if results else None


def _wait_socket_ready(
    remote: socket.socket,
    server,
    deadline: float,
    *,
    readable: bool = False,
    writable: bool = False,
) -> None:
    """Wait in short cancellable intervals instead of blocking inside connect()."""
    stop_event = getattr(server, "shutdown_event", None)
    while True:
        if stop_event is not None and stop_event.is_set():
            raise OSError("The local HTTP proxy is shutting down.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("The upstream connection timed out.")
        try:
            ready_read, ready_write, exceptional = select.select(
                [remote] if readable else [],
                [remote] if writable else [],
                [remote],
                min(remaining, RELAY_SHUTDOWN_POLL_SECONDS),
            )
        except (OSError, ValueError) as exc:
            if stop_event is not None and stop_event.is_set():
                raise OSError("The local HTTP proxy is shutting down.") from exc
            raise OSError("The upstream socket could not be monitored.") from exc
        if exceptional:
            raise OSError("The upstream socket reported a connection error.")
        if (readable and ready_read) or (writable and ready_write):
            return


def _connect_socket_interruptibly(
    remote: socket.socket,
    address,
    server=None,
    *,
    deadline: float,
) -> None:
    """Perform a non-blocking TCP connect that reacts promptly to proxy shutdown."""
    remote.setblocking(False)
    result = remote.connect_ex(address)
    pending = {
        errno.EINPROGRESS,
        errno.EWOULDBLOCK,
        errno.EALREADY,
        getattr(errno, "WSAEWOULDBLOCK", 10035),
        getattr(errno, "WSAEINPROGRESS", 10036),
        getattr(errno, "WSAEALREADY", 10037),
        10035,
        10036,
        10037,
    }
    if result not in {0, getattr(errno, "EISCONN", 0), 10056}:
        if result not in pending:
            raise OSError(result, "The upstream TCP connection could not be started.")
        _wait_socket_ready(remote, server, deadline, writable=True)
        socket_error = remote.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if socket_error:
            raise OSError(socket_error, "The upstream TCP connection failed.")


def _send_all_interruptibly(
    remote: socket.socket, payload: bytes, server, deadline: float
) -> None:
    view = memoryview(payload)
    while view:
        _wait_socket_ready(remote, server, deadline, writable=True)
        try:
            sent = remote.send(view)
        except (BlockingIOError, InterruptedError):
            continue
        if sent <= 0:
            raise OSError("The upstream socket closed during a write.")
        view = view[sent:]


def _recv_exact_interruptibly(
    remote: socket.socket, length: int, server, deadline: float
) -> bytes:
    result = bytearray()
    while len(result) < length:
        _wait_socket_ready(remote, server, deadline, readable=True)
        try:
            chunk = remote.recv(length - len(result))
        except (BlockingIOError, InterruptedError):
            continue
        if not chunk:
            raise OSError("The upstream socket closed during the SOCKS5 handshake.")
        result.extend(chunk)
    return bytes(result)


def _connect_with_shutdown(
    remote: socket.socket, address, server=None, *, timeout: float = SOCKET_TIMEOUT_SECONDS
) -> None:
    """Connect a direct/local upstream socket without an uncancellable blocking call."""
    deadline = time.monotonic() + max(0.1, float(timeout))
    _connect_socket_interruptibly(remote, address, server, deadline=deadline)
    remote.settimeout(SOCKET_TIMEOUT_SECONDS)


def _socks5_connect_with_shutdown(
    remote: socket.socket,
    socks_port: int,
    host: str,
    port: int,
    server=None,
    *,
    timeout: float = TOR_SOCKS_CONNECT_TIMEOUT_SECONDS,
) -> None:
    """Complete SOCKS5 CONNECT with remote DNS and a shutdown-aware handshake."""
    deadline = time.monotonic() + max(0.1, float(timeout))
    local_deadline = min(deadline, time.monotonic() + 5.0)
    _connect_socket_interruptibly(
        remote, ("127.0.0.1", int(socks_port)), server, deadline=local_deadline
    )
    _send_all_interruptibly(remote, b"\x05\x01\x00", server, deadline)
    greeting = _recv_exact_interruptibly(remote, 2, server, deadline)
    if greeting != b"\x05\x00":
        raise OSError("The local Tor SOCKS listener rejected no-auth negotiation.")

    destination = str(host or "").strip().strip("[]")
    try:
        address = ipaddress.ip_address(destination)
    except ValueError:
        try:
            encoded = destination.rstrip(".").encode("idna")
        except UnicodeError as exc:
            raise ValueError("The destination hostname is not valid IDNA.") from exc
        if not encoded or len(encoded) > 255:
            raise ValueError("The destination hostname is too long for SOCKS5.")
        encoded_address = b"\x03" + bytes((len(encoded),)) + encoded
    else:
        encoded_address = (
            b"\x01" + address.packed
            if address.version == 4
            else b"\x04" + address.packed
        )
    destination_port = int(port)
    if not 1 <= destination_port <= 65535:
        raise ValueError("The destination port is outside the valid range.")
    request = b"\x05\x01\x00" + encoded_address + destination_port.to_bytes(2, "big")
    _send_all_interruptibly(remote, request, server, deadline)

    version, reply, reserved, address_type = _recv_exact_interruptibly(
        remote, 4, server, deadline
    )
    if version != 5 or reserved != 0:
        raise OSError("The local Tor SOCKS listener returned an invalid SOCKS5 response.")
    if reply != 0:
        raise OSError(f"Tor SOCKS5 CONNECT failed with reply 0x{reply:02x}.")
    if address_type == 1:
        _recv_exact_interruptibly(remote, 6, server, deadline)
    elif address_type == 4:
        _recv_exact_interruptibly(remote, 18, server, deadline)
    elif address_type == 3:
        length = _recv_exact_interruptibly(remote, 1, server, deadline)[0]
        _recv_exact_interruptibly(remote, length + 2, server, deadline)
    else:
        raise OSError("The local Tor SOCKS listener returned an unknown address type.")

    remote.settimeout(SOCKET_TIMEOUT_SECONDS)


def _connect_via_tor_socks(
    host: str,
    port: int,
    tor_socks_port: int,
    *,
    server=None,
    timeout: float = TOR_SOCKS_CONNECT_TIMEOUT_SECONDS,
) -> socket.socket:
    """Create and track one cancellable local SOCKS5 session."""
    remote = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _register_upstream(server, remote)
        _socks5_connect_with_shutdown(
            remote, tor_socks_port, host, port, server, timeout=timeout
        )
        return remote
    except Exception:
        _unregister_upstream(server, remote)
        try:
            remote.close()
        except OSError:
            pass
        raise


def _log_upstream_failure(
    protocol: str,
    host: str,
    port: int | None,
    route: str,
    tor_socks_port: int,
    error: Exception,
) -> None:
    """Log the failed outbound hop without exposing request paths or query strings."""
    if route == "tor":
        upstream = f"Main Tor SOCKS gateway 127.0.0.1:{tor_socks_port}"
    elif route == "local-onion":
        upstream = "local public Onion Service relay (loopback)"
    elif route == "direct":
        upstream = "direct network socket (host exclusion)"
    else:
        upstream = "unknown upstream route"
    detail = " ".join(str(error).split())[:240] or "no exception detail"
    logger.warning(
        "%s upstream connection failed: destination=%s:%s route=%s upstream=%s cause=%s: %s",
        protocol,
        host or "<invalid>",
        port if port is not None else "<unknown>",
        route,
        upstream,
        type(error).__name__,
        detail,
    )


def _connect_upstream(
    host: str,
    port: int,
    route: str,
    tor_socks_port: int,
    *,
    server=None,
    local_target: tuple[str, int] | None = None,
) -> socket.socket:
    if route == "local-onion":
        if local_target is None:
            raise OSError("No active local public Onion Service relay matches this destination.")
        try:
            target_host, target_port = local_target
            target_address = ipaddress.ip_address(str(target_host))
            if not target_address.is_loopback or type(target_port) is not int or not 1 <= target_port <= 65535:
                raise ValueError("The local Onion Service target is not a valid loopback endpoint.")
        except (TypeError, ValueError) as exc:
            raise OSError("The local Onion Service resolver returned an invalid endpoint.") from exc
        family = socket.AF_INET6 if target_address.version == 6 else socket.AF_INET
        remote = socket.socket(family, socket.SOCK_STREAM)
        try:
            _register_upstream(server, remote)
            address = (str(target_address), target_port)
            _connect_with_shutdown(remote, address, server)
            return remote
        except Exception:
            _unregister_upstream(server, remote)
            try:
                remote.close()
            except OSError:
                pass
            raise

    if route == "direct":
        # DNS APIs are not cancellable on Windows. Run only the lookup in a
        # tracked resolver worker; the returned addresses are never used after
        # shutdown, and no socket is created until the handler resumes.
        last_error = None
        addresses = _run_interruptible_upstream_operation(
            lambda: socket.getaddrinfo(host, port, type=socket.SOCK_STREAM),
            server,
            thread_name="torproxy-http-dns-lookup",
            operation_kind="resolver",
        )
        for family, socktype, proto, _canonname, sockaddr in addresses:
            remote = socket.socket(family, socktype, proto)
            try:
                _register_upstream(server, remote)
                _connect_with_shutdown(remote, sockaddr, server)
                return remote
            except OSError as exc:
                last_error = exc
                _unregister_upstream(server, remote)
                remote.close()
        if last_error is not None:
            raise last_error
        raise OSError("No usable network address was returned for the destination.")

    return _connect_via_tor_socks(
        host,
        port,
        tor_socks_port,
        server=server,
        timeout=TOR_SOCKS_CONNECT_TIMEOUT_SECONDS,
    )

class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # CONNECT is a raw TCP tunnel after its headers. Disable read-ahead so early
    # tunnel bytes cannot be stranded in a buffered reader instead of the relay.
    rbufsize = 0

    def setup(self) -> None:
        # Close idle or incomplete client requests instead of pinning a worker thread.
        self.request.settimeout(REQUEST_READ_TIMEOUT_SECONDS)
        super().setup()

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except ConnectionError as exc:
            # Local clients may cancel requests or close their sockets abruptly.
            # This is not evidence that the Tor upstream or circuit has failed.
            self.close_connection = True
            logger.debug(
                "HTTP proxy client disconnected while handling a request "
                "(client=%s, error=%s).",
                self.client_address[0],
                type(exc).__name__,
            )

    def log_message(self, format_string: str, *args) -> None:
        # BaseHTTPRequestHandler passes request lines here; do not persist URLs,
        # query strings, credentials, or destination content in routine logs.
        del format_string, args
        logger.info("HTTP proxy activity from client=%s", self.client_address[0])

    def _client_process_path(self) -> str | None:
        """Identify a selected loopback client without changing unknown clients' route."""
        try:
            server_address = self.connection.getsockname()
            return resolve_proxy_client_executable(
                self.client_address,
                server_address,
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return None

    def do_CONNECT(self) -> None:
        remote = None
        # Once CONNECT succeeds, this socket is a byte stream, not HTTP keep-alive.
        self.close_connection = True
        try:
            host, port = _parse_authority(self.path)
            route, local_target = _route_for_client(
                host,
                port,
                self.client_address,
                client_process_path=self._client_process_path(),
            )
            if route == "blocked":
                self.send_error(403, "Destination blocked by host policy")
                return
            connect_options = {"server": self.server}
            if local_target is not None:
                connect_options["local_target"] = local_target
            remote = _connect_upstream(
                host, port, route, self.server.tor_socks_port, **connect_options
            )
            self.connection.settimeout(RELAY_IDLE_TIMEOUT_SECONDS)
            remote.settimeout(RELAY_IDLE_TIMEOUT_SECONDS)
            self.send_response(200, "Connection Established")
            self.end_headers()
            self.wfile.flush()
            self._relay(
                self.connection,
                remote,
                left_to_right_direction="upload",
                stop_event=self.server.shutdown_event,
                record_traffic=(route == "direct"),
            )
        except (ValueError, HostRuleError):
            self.send_error(400, "Malformed CONNECT authority")
        except (OSError, socks.ProxyError, socks.GeneralProxyError) as exc:
            _log_upstream_failure(
                "CONNECT",
                locals().get("host", "<invalid>"),
                locals().get("port"),
                locals().get("route", "unknown"),
                self.server.tor_socks_port,
                exc,
            )
            if not self.wfile.closed:
                self.send_error(502, "Upstream connection failed")
        finally:
            if remote is not None:
                _unregister_upstream(self.server, remote)
                try:
                    remote.close()
                except OSError:
                    pass

    def do_GET(self) -> None:
        self._handle_http()

    def do_HEAD(self) -> None:
        self._handle_http()

    def do_POST(self) -> None:
        self._handle_http()

    def do_PUT(self) -> None:
        self._handle_http()

    def do_DELETE(self) -> None:
        self._handle_http()

    def do_OPTIONS(self) -> None:
        self._handle_http()

    def do_PATCH(self) -> None:
        self._handle_http()

    def do_TRACE(self) -> None:
        self.send_error(405, "TRACE is not supported by this proxy")

    def _handle_http(self) -> None:
        remote = None
        try:
            parsed = urlsplit(self.path)
            if parsed.scheme.lower() != "http" or not parsed.hostname:
                self.send_error(400, "An absolute-form HTTP request target is required")
                return
            if parsed.username or parsed.password:
                self.send_error(400, "Credentials are not allowed in the request target")
                return
            try:
                port = parsed.port or 80
            except ValueError:
                self.send_error(400, "Invalid destination port")
                return
            if not 1 <= port <= 65535:
                self.send_error(400, "Invalid destination port")
                return
            host = normalize_hostname(parsed.hostname)
            route, local_target = _route_for_client(
                host,
                port,
                self.client_address,
                client_process_path=self._client_process_path(),
            )
            if route == "blocked":
                self.send_error(403, "Destination blocked by host policy")
                return
            if self.headers.get("Expect"):
                self.send_error(417, "Expect headers are not supported")
                return
            transfer_encoding = self.headers.get("Transfer-Encoding", "")
            if transfer_encoding and transfer_encoding.lower() != "identity":
                self.send_error(501, "Transfer-encoded request bodies are not supported")
                return
            length_text = self.headers.get("Content-Length", "0")
            if not length_text.isdecimal():
                self.send_error(400, "Invalid Content-Length")
                return
            body_length = int(length_text)
            if body_length < 0 or body_length > MAX_REQUEST_BODY_BYTES:
                self.send_error(413, "Request body exceeds the proxy limit")
                return

            connect_options = {"server": self.server}
            if local_target is not None:
                connect_options["local_target"] = local_target
            remote = _connect_upstream(
                host, port, route, self.server.tor_socks_port, **connect_options
            )
            remote.settimeout(RELAY_IDLE_TIMEOUT_SECONDS)
            request_path = parsed.path or "/"
            if parsed.query:
                request_path += "?" + parsed.query
            default_port = 80
            host_literal = f"[{host}]" if ":" in host else host
            host_header = host_literal if port == default_port else f"{host_literal}:{port}"
            headers = []
            connection_tokens = {
                token.strip().lower()
                for token in self.headers.get("Connection", "").split(",")
                if token.strip()
            }
            hop_by_hop = {"connection", "proxy-connection", "proxy-authorization",
                          "proxy-authenticate", "keep-alive", "te", "trailer", "upgrade"}
            for key, value in self.headers.items():
                lowered = key.lower()
                if lowered in hop_by_hop or lowered in connection_tokens or lowered in {"host", "content-length", "transfer-encoding"}:
                    continue
                headers.append(f"{key}: {value}\r\n")
            request_line = f"{self.command} {request_path} HTTP/1.1\r\n"
            wire_headers = request_line + f"Host: {host_header}\r\n" + "".join(headers)
            wire_headers += "Connection: close\r\n"
            if body_length:
                wire_headers += f"Content-Length: {body_length}\r\n"
            wire_headers += "\r\n"
            encoded_headers = wire_headers.encode("iso-8859-1", errors="strict")
            remote.sendall(encoded_headers)
            if route == "direct":
                _record_bytes(len(encoded_headers), "upload")
            remaining = body_length
            while remaining:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    raise OSError("Client disconnected during request body.")
                remote.sendall(chunk)
                if route == "direct":
                    _record_bytes(len(chunk), "upload")
                remaining -= len(chunk)
            self.connection.settimeout(RELAY_IDLE_TIMEOUT_SECONDS)
            self._relay(
                remote,
                self.connection,
                left_to_right_direction="download",
                stop_event=self.server.shutdown_event,
                record_traffic=(route == "direct"),
            )
        except (ValueError, HostRuleError):
            if not self.wfile.closed:
                self.send_error(400, "Malformed HTTP proxy request")
        except (OSError, socks.ProxyError, socks.GeneralProxyError) as exc:
            _log_upstream_failure(
                "HTTP",
                locals().get("host", "<invalid>"),
                locals().get("port"),
                locals().get("route", "unknown"),
                self.server.tor_socks_port,
                exc,
            )
            if not self.wfile.closed:
                self.send_error(502, "Upstream connection failed")
        finally:
            if remote is not None:
                _unregister_upstream(self.server, remote)
                try:
                    remote.close()
                except OSError:
                    pass

    @staticmethod
    def _relay(
        left: socket.socket,
        right: socket.socket,
        left_to_right_direction: str = "upload",
        stop_event: threading.Event | None = None,
        record_traffic: bool = True,
    ) -> None:
        active = {left, right}
        peers = {left: right, right: left}
        last_activity = time.monotonic()
        try:
            while active:
                if stop_event is not None and stop_event.is_set():
                    break
                idle_remaining = RELAY_IDLE_TIMEOUT_SECONDS - (time.monotonic() - last_activity)
                if idle_remaining <= 0:
                    logger.debug("Proxy relay ended after idle timeout.")
                    break
                poll_timeout = min(
                    idle_remaining,
                    RELAY_SHUTDOWN_POLL_SECONDS if stop_event is not None else idle_remaining,
                )
                try:
                    readable, _, _ = select.select(list(active), [], [], poll_timeout)
                except (OSError, ValueError):
                    break
                if not readable:
                    if stop_event is not None and stop_event.is_set():
                        break
                    continue
                for source in readable:
                    try:
                        data = source.recv(65536)
                    except (OSError, TimeoutError):
                        active.discard(source)
                        try:
                            peers[source].shutdown(socket.SHUT_WR)
                        except OSError:
                            pass
                        continue
                    destination = peers[source]
                    if not data:
                        active.discard(source)
                        try:
                            destination.shutdown(socket.SHUT_WR)
                        except OSError:
                            pass
                        continue
                    direction = (
                        left_to_right_direction
                        if source is left
                        else ("download" if left_to_right_direction == "upload" else "upload")
                    )
                    if record_traffic:
                        _record_bytes(len(data), direction)
                    last_activity = time.monotonic()
                    try:
                        destination.sendall(data)
                    except (OSError, TimeoutError):
                        active.discard(source)
                        active.discard(destination)
                        break
        finally:
            # The caller owns the sockets and closes the upstream endpoint.
            pass


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, addr, handler, tor_socks_port, max_clients=128, *, allow_remote=False):
        if type(max_clients) is not int or not 1 <= max_clients <= 4096:
            raise ValueError("The HTTP proxy client limit must be between 1 and 4096.")
        self._max_clients = max_clients
        self._client_slots = threading.BoundedSemaphore(max_clients)
        self._client_lock = threading.RLock()
        self._active_clients: set[socket.socket] = set()
        self._active_upstreams: set[socket.socket] = set()
        self._active_operations: set[threading.Thread] = set()
        self._active_resolvers: set[threading.Thread] = set()
        self.shutdown_event = threading.Event()
        self._rejected_clients = 0
        host = addr[0]
        try:
            is_loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            is_loopback = host.lower() == "localhost"
        if not is_loopback and not (bool(allow_remote) and host == "0.0.0.0"):
            raise ValueError("The HTTP proxy can bind remotely only to 0.0.0.0 when LAN access is explicitly enabled.")
        self.tor_socks_port = int(tor_socks_port)
        super().__init__(addr, handler)
        register_exclusion_change_listener(self)

    def app_exclusions_changed(self, changed_paths) -> None:
        """Reconnect only selected app sessions whose proxy route just changed.

        An established CONNECT tunnel cannot be moved from Tor to Direct (or
        back) without rebuilding its TCP stream. Close only sessions belonging
        to changed executables so clients transparently reconnect under the new
        policy; unrelated applications keep their existing sessions.
        """
        paths = tuple(str(path) for path in changed_paths if str(path).strip())
        if not paths:
            return

        def disconnect_changed_clients() -> None:
            sockets = []
            with self._client_lock:
                sockets = tuple(self._active_clients)
            for client in sockets:
                try:
                    executable = resolve_proxy_client_executable(
                        client.getpeername(),
                        client.getsockname(),
                        executable_paths=paths,
                    )
                except (OSError, RuntimeError, TypeError, ValueError):
                    continue
                if executable is None:
                    continue
                normalized = os.path.normcase(os.path.realpath(executable))
                changed = {
                    os.path.normcase(os.path.realpath(path))
                    for path in paths
                }
                if normalized not in changed:
                    continue
                logger.info(
                    "Closing an existing proxy session for %s so its updated app exclusion takes effect.",
                    Path(executable).name,
                )
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    client.close()
                except OSError:
                    pass

        worker = threading.Thread(
            target=disconnect_changed_clients,
            name="torproxy-app-exclusion-refresh",
            daemon=True,
        )
        worker.start()

    @property
    def client_metrics(self) -> dict[str, int]:
        with self._client_lock:
            return {
                "active_clients": len(self._active_clients),
                "active_operations": len(self._active_operations),
                "active_resolvers": len(self._active_resolvers),
                "active_connects": max(0, len(self._active_operations) - len(self._active_resolvers)),
                "max_clients": self._max_clients,
                "rejected_clients": self._rejected_clients,
            }

    def register_operation_worker(
        self, worker: threading.Thread, *, operation_kind: str = "connect"
    ) -> bool:
        """Track resolver jobs separately from workers that own live sockets."""
        with self._client_lock:
            if self.shutdown_event.is_set():
                return False
            self._active_operations.add(worker)
            if operation_kind == "resolver":
                self._active_resolvers.add(worker)
            return True

    def unregister_operation_worker(self, worker: threading.Thread) -> None:
        with self._client_lock:
            self._active_operations.discard(worker)
            self._active_resolvers.discard(worker)

    def register_upstream(self, remote: socket.socket) -> bool:
        """Track outbound sockets before connect so shutdown can cancel the dial."""
        with self._client_lock:
            if self.shutdown_event.is_set():
                return False
            self._active_upstreams.add(remote)
            return True

    def unregister_upstream(self, remote: socket.socket) -> None:
        with self._client_lock:
            self._active_upstreams.discard(remote)

    def close_app_connections(self, executable_paths) -> int:
        """Close active local proxy clients belonging to selected executables.

        Policy edits cannot move an already established HTTP CONNECT stream to
        another route. Closing only matching application sockets makes those
        clients reconnect and use the newly saved policy without restarting
        TorProxy's HTTP listener or disturbing unrelated applications.
        """
        from torproxy.app_exclusions import resolve_proxy_client_executable

        paths = tuple(str(path) for path in executable_paths if str(path).strip())
        if not paths:
            return 0
        with self._client_lock:
            clients = tuple(self._active_clients)

        closed = 0
        for client in clients:
            try:
                executable = resolve_proxy_client_executable(
                    client.getpeername(),
                    client.getsockname(),
                    executable_paths=paths,
                )
            except (OSError, RuntimeError, TypeError, ValueError):
                executable = None
            if not executable:
                continue
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                client.close()
                closed += 1
            except OSError:
                pass
        if closed:
            logger.info(
                "Closed %d active HTTP proxy connection(s) after an application routing policy change.",
                closed,
            )
        return closed

    def begin_shutdown(self) -> None:
        """Signal handlers and close both sides of every in-flight tunnel."""
        self.shutdown_event.set()
        with self._client_lock:
            sockets = tuple(self._active_clients | self._active_upstreams)
        for current in sockets:
            try:
                current.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                current.close()
            except OSError:
                pass

    def process_request(self, request, client_address):
        # Check shutdown and reserve the slot under one lock. This prevents a
        # just-accepted socket from slipping past the final shutdown snapshot.
        with self._client_lock:
            if self.shutdown_event.is_set():
                rejected = True
            elif not self._client_slots.acquire(blocking=False):
                self._rejected_clients += 1
                rejected = True
            else:
                self._active_clients.add(request)
                rejected = False
        if rejected:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            with self._client_lock:
                self._active_clients.discard(request)
                self._rejected_clients += 1
            self._client_slots.release()
            self.shutdown_request(request)
            logger.exception("Could not start an HTTP proxy client handler.")

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self._client_lock:
                self._active_clients.discard(request)
            self._client_slots.release()

    def server_close(self):
        unregister_exclusion_change_listener(self)
        self.begin_shutdown()
        super().server_close()
