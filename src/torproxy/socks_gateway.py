"""Main SOCKS5 gateway with optional authenticated LAN access and Tor failover."""
from __future__ import annotations

import hmac
import ipaddress
import logging
import math
import os
import select
import socket
import threading
import time
from collections.abc import Callable, Iterable

from torproxy.host_rules import HostRuleError, normalize_hostname
from torproxy.app_exclusions import (
    is_app_excluded,
    register_exclusion_change_listener,
    resolve_proxy_client_executable,
)
from torproxy.transport_recovery import AdaptiveRetryPolicy, classify_backend_failure

LOGGER = logging.getLogger(__name__)

_SOCKS_REPLY_REASONS = {
    0x00: "succeeded",
    0x01: "general SOCKS server failure",
    0x02: "connection not allowed by ruleset",
    0x03: "network unreachable",
    0x04: "host unreachable",
    0x05: "connection refused",
    0x06: "TTL expired",
    0x07: "command not supported",
    0x08: "address type not supported",
}


def _socks_reply_reason(code: int) -> str:
    """Return the RFC 1928 meaning for a SOCKS5 REP code."""
    return _SOCKS_REPLY_REASONS.get(int(code), "unassigned SOCKS5 reply code")



class SocksGatewayError(RuntimeError):
    """The local failover SOCKS gateway could not start or stop safely."""


class SocksFailoverGateway:
    """Expose one stable SOCKS5 endpoint and route each new CONNECT to a ready Tor.

    Existing TCP streams remain attached to the Tor process that accepted them;
    only new SOCKS CONNECT requests can fail over.
    """

    def __init__(
        self,
        port: int,
        backend_provider: Callable[[], Iterable[tuple[str, int] | tuple[str, int, float | None]]],
        *,
        host: str = "127.0.0.1",
        connect_timeout: float = 8.0,
        handshake_timeout: float = 12.0,
        backend_connect_timeout: float = 125.0,
        onion_connect_timeout: float = 45.0,
        idle_timeout: float = 120.0,
        max_sessions: int = 256,
        host_router: Callable[[str], str] | None = None,
        selection_mode: str = "balanced",
        username: str = "",
        password: str = "",
        traffic_recorder: Callable[[int, str], None] | None = None,
        retry_policy: AdaptiveRetryPolicy | None = None,
    ) -> None:
        if host not in {"127.0.0.1", "::1", "localhost", "0.0.0.0"}:
            raise ValueError("The Tor SOCKS gateway may bind only to loopback or 0.0.0.0.")
        if not isinstance(username, str) or not isinstance(password, str) or bool(username) != bool(password):
            raise ValueError("SOCKS gateway username and password must both be configured or both be empty.")
        if username and (len(username.encode("utf-8")) > 255 or len(password.encode("utf-8")) > 255):
            raise ValueError("SOCKS gateway credentials must each contain 1–255 UTF-8 bytes.")
        if host == "0.0.0.0" and not username:
            raise ValueError("Remote SOCKS access requires username/password authentication.")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("The Tor SOCKS gateway port must be in the range 1..65535.")
        self.host = host
        self.port = port
        self._backend_provider = backend_provider
        self._host_router = host_router
        self._username = username.encode("utf-8") if username else b""
        self._password = password.encode("utf-8") if password else b""
        self._traffic_recorder = traffic_recorder
        self._retry_policy = retry_policy or AdaptiveRetryPolicy()
        self._selection_mode = self._validate_selection_mode(selection_mode)
        self._connect_timeout = max(0.5, float(connect_timeout))
        self._handshake_timeout = max(1.0, float(handshake_timeout))
        # Ordinary Tor CONNECTs retain the longer budget needed for delayed
        # circuit attachment (for example, long-lived messaging connections).
        self._backend_connect_timeout = max(1.0, float(backend_connect_timeout))
        # Failed Onion Service lookups should not hold the browser for the full
        # ordinary-destination budget before returning an upstream failure.
        self._onion_connect_timeout = max(0.1, float(onion_connect_timeout))
        self._idle_timeout = max(5.0, float(idle_timeout))
        if type(max_sessions) is not int or not 1 <= max_sessions <= 4096:
            raise ValueError("The SOCKS gateway session limit must be between 1 and 4096.")
        self._max_sessions = max_sessions
        self._session_slots = threading.BoundedSemaphore(max_sessions)
        self._session_threads: set[threading.Thread] = set()
        self._rejected_sessions = 0
        self._listener: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._clients: set[socket.socket] = set()
        self._session_clients: set[socket.socket] = set()
        self._cursor = 0
        self._backend_stats: dict[tuple[str, int], dict[str, object]] = {}
        register_exclusion_change_listener(self)

    def app_exclusions_changed(self, changed_paths) -> None:
        """Reconnect only live SOCKS sessions for applications with changed routing."""
        paths = tuple(str(path) for path in changed_paths if str(path).strip())
        if not paths:
            return

        def disconnect_changed_clients() -> None:
            with self._lock:
                clients = tuple(self._session_clients)
            normalized_paths = {
                os.path.normcase(os.path.realpath(path))
                for path in paths
            }
            for client in clients:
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
                if normalized not in normalized_paths:
                    continue
                LOGGER.info(
                    "Closing an existing SOCKS proxy session for %s so its updated app exclusion takes effect.",
                    executable,
                )
                try:
                    client.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                try:
                    client.close()
                except OSError:
                    pass

        threading.Thread(
            target=disconnect_changed_clients,
            name="torproxy-socks-app-exclusion-refresh",
            daemon=True,
        ).start()

    @staticmethod
    def _validate_selection_mode(mode: str) -> str:
        normalized = str(mode or "balanced").strip().lower()
        if normalized not in {"balanced", "latency"}:
            raise ValueError("Backend selection mode must be 'balanced' or 'latency'.")
        return normalized

    @property
    def selection_mode(self) -> str:
        with self._lock:
            return self._selection_mode

    def set_selection_mode(self, mode: str) -> None:
        normalized = self._validate_selection_mode(mode)
        with self._lock:
            self._selection_mode = normalized

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            if self._thread is not None and self._thread.is_alive():
                raise SocksGatewayError(
                    "The previous SOCKS gateway listener is still shutting down; restart was refused."
                )
            stale_sessions = tuple(
                worker for worker in self._session_threads if worker.is_alive()
            )
            if stale_sessions:
                raise SocksGatewayError(
                    "The primary Tor SOCKS gateway cannot restart while previous client sessions are still active."
                )
            self._session_threads.clear()
            family = socket.AF_INET6 if self.host == "::1" else socket.AF_INET
            listener = socket.socket(family, socket.SOCK_STREAM)
            try:
                # Permit a clean local restart after old TCP tuples enter
                # TIME_WAIT, without allowing another process to hijack the
                # listening endpoint on Windows.
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                else:
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind((self.host, self.port))
                listener.listen(min(256, self._max_sessions))
                listener.settimeout(0.5)
            except OSError:
                listener.close()
                raise
            self._stop.clear()
            self._rejected_sessions = 0
            self._listener = listener
            self._thread = threading.Thread(
                target=self._accept_loop,
                name="torproxy-socks-failover",
                daemon=True,
            )
            try:
                self._thread.start()
            except Exception:
                self._stop.set()
                self._listener = None
                self._thread = None
                listener.close()
                raise
        LOGGER.info("Primary Tor SOCKS failover gateway listening on %s:%s.", self.host, self.port)

    def _track(self, sock: socket.socket, add: bool) -> bool:
        with self._lock:
            if add and self._stop.is_set():
                return False
            if add:
                self._clients.add(sock)
            else:
                self._clients.discard(sock)
            return True

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            listener = self._listener
            if listener is None:
                return
            try:
                client, _address = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                if not self._stop.is_set():
                    LOGGER.exception("SOCKS failover gateway accept failed.")
                return
            if not self._track(client, True):
                client.close()
                return
            with self._lock:
                self._session_clients.add(client)
            if not self._session_slots.acquire(blocking=False):
                with self._lock:
                    self._rejected_sessions += 1
                self._track(client, False)
                with self._lock:
                    self._session_clients.discard(client)
                client.close()
                continue

            worker = threading.Thread(
                target=self._run_client_session,
                args=(client,),
                name="torproxy-socks-session",
                daemon=True,
            )
            with self._lock:
                self._session_threads.add(worker)
            try:
                worker.start()
            except Exception:
                with self._lock:
                    self._session_threads.discard(worker)
                    self._rejected_sessions += 1
                self._session_slots.release()
                self._track(client, False)
                with self._lock:
                    self._session_clients.discard(client)
                try:
                    client.close()
                except OSError:
                    pass
                LOGGER.exception("Could not start a SOCKS client session thread.")

    def _run_client_session(self, client: socket.socket) -> None:
        """Run one client session and always return its bounded worker slot."""
        current = threading.current_thread()
        try:
            self._handle_client(client)
        finally:
            self._track(client, False)
            with self._lock:
                self._session_clients.discard(client)
                self._session_threads.discard(current)
            self._session_slots.release()

    @property
    def session_metrics(self) -> dict[str, int]:
        """Return bounded gateway session capacity and overload counters."""
        with self._lock:
            return {
                "active_sessions": len(self._session_threads),
                "max_sessions": self._max_sessions,
                "rejected_sessions": self._rejected_sessions,
            }

    @staticmethod
    def _recv_exact(sock: socket.socket, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            chunk = sock.recv(size - len(data))
            if not chunk:
                raise OSError("SOCKS peer closed during handshake.")
            data.extend(chunk)
        return bytes(data)

    @classmethod
    def _read_request(cls, client: socket.socket) -> bytes:
        header = cls._recv_exact(client, 4)
        if header[0] != 5:
            raise ValueError("Only SOCKS5 clients are supported.")
        if header[2] != 0:
            raise ValueError("SOCKS5 request reserved byte must be zero.")
        if header[1] != 1:
            raise ValueError("The Tor SOCKS gateway supports TCP CONNECT only.")
        atyp = header[3]
        if atyp == 1:
            address = cls._recv_exact(client, 4)
        elif atyp == 4:
            address = cls._recv_exact(client, 16)
        elif atyp == 3:
            length = cls._recv_exact(client, 1)
            if length[0] == 0:
                raise ValueError("SOCKS domain name is empty.")
            address = length + cls._recv_exact(client, length[0])
        else:
            raise ValueError("Unsupported SOCKS address type.")
        return header + address + cls._recv_exact(client, 2)

    @staticmethod
    def _request_destination(request: bytes) -> tuple[str, int]:
        """Decode and normalize the host and port carried by SOCKS5 CONNECT."""
        if len(request) < 7 or request[0] != 5:
            raise ValueError("The SOCKS5 destination request is incomplete.")
        atyp = request[3]
        if atyp == 1:
            packed = request[4:8]
            if len(packed) != 4:
                raise ValueError("The SOCKS5 IPv4 destination is incomplete.")
            hostname = socket.inet_ntop(socket.AF_INET, packed)
            port_offset = 8
        elif atyp == 4:
            packed = request[4:20]
            if len(packed) != 16:
                raise ValueError("The SOCKS5 IPv6 destination is incomplete.")
            hostname = socket.inet_ntop(socket.AF_INET6, packed)
            port_offset = 20
        elif atyp == 3:
            if len(request) < 5:
                raise ValueError("The SOCKS5 domain destination is incomplete.")
            size = request[4]
            encoded = request[5:5 + size]
            if size == 0 or len(encoded) != size:
                raise ValueError("The SOCKS5 domain destination is incomplete.")
            try:
                hostname = encoded.decode("ascii")
            except UnicodeDecodeError as exc:
                raise ValueError("SOCKS5 domain names must use ASCII/IDNA encoding.") from exc
            port_offset = 5 + size
        else:
            raise ValueError("Unsupported SOCKS5 address type.")

        if len(request) != port_offset + 2:
            raise ValueError("The SOCKS5 destination port is incomplete.")
        port = int.from_bytes(request[port_offset:port_offset + 2], "big")
        if not 1 <= port <= 65535:
            raise ValueError("The SOCKS5 destination port is invalid.")
        try:
            return normalize_hostname(hostname), port
        except HostRuleError as exc:
            raise ValueError("The SOCKS5 destination hostname is invalid.") from exc

    @staticmethod
    def _success_reply(upstream: socket.socket) -> bytes:
        """Build a SOCKS5 success reply using the direct socket's local endpoint."""
        try:
            local = upstream.getsockname()
            if upstream.family == socket.AF_INET6:
                address = socket.inet_pton(socket.AF_INET6, local[0])
                return b"\x05\x00\x00\x04" + address + int(local[1]).to_bytes(2, "big")
            address = socket.inet_pton(socket.AF_INET, local[0])
            return b"\x05\x00\x00\x01" + address + int(local[1]).to_bytes(2, "big")
        except (AttributeError, OSError, TypeError, ValueError, IndexError):
            return b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00"

    def _resolve_direct_addresses(self, hostname: str, port: int):
        """Resolve excluded hosts without pinning a gateway session during shutdown."""
        finished = threading.Event()
        results = []
        errors: list[Exception] = []

        def resolve() -> None:
            try:
                results.extend(socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM))
            except Exception as exc:
                errors.append(exc)
            finally:
                finished.set()

        worker = threading.Thread(
            target=resolve,
            name="torproxy-socks-direct-dns",
            daemon=True,
        )
        worker.start()
        while not finished.wait(0.1):
            if self._stop.is_set():
                raise OSError("SOCKS gateway is stopping.")
        if self._stop.is_set():
            raise OSError("SOCKS gateway is stopping.")
        if errors:
            raise errors[0]
        return results

    def _connect_direct(self, hostname: str, port: int) -> socket.socket:
        """Connect explicitly excluded hosts outside Tor, tracking sockets for shutdown."""
        addresses = self._resolve_direct_addresses(hostname, port)
        last_error: OSError | None = None
        for family, socktype, proto, _canonname, sockaddr in addresses:
            if self._stop.is_set():
                raise OSError("SOCKS gateway is stopping.")
            candidate = socket.socket(family, socktype, proto)
            candidate.settimeout(self._connect_timeout)
            if not self._track(candidate, True):
                candidate.close()
                raise OSError("SOCKS gateway is stopping.")
            try:
                candidate.connect(sockaddr)
                return candidate
            except OSError as exc:
                last_error = exc
                self._track(candidate, False)
                try:
                    candidate.close()
                except OSError:
                    pass
        if last_error is not None:
            raise last_error
        raise OSError("No usable network address was returned for the excluded destination.")

    @classmethod
    def _read_reply(cls, upstream: socket.socket) -> bytes:
        header = cls._recv_exact(upstream, 4)
        if header[0] != 5 or header[2] != 0:
            raise OSError("Tor returned an invalid SOCKS reply header.")
        atyp = header[3]
        if atyp == 1:
            tail = cls._recv_exact(upstream, 6)
        elif atyp == 4:
            tail = cls._recv_exact(upstream, 18)
        elif atyp == 3:
            size = cls._recv_exact(upstream, 1)
            tail = size + cls._recv_exact(upstream, size[0] + 2)
        else:
            raise OSError("Tor returned an invalid SOCKS address type.")
        return header + tail

    @staticmethod
    def _failure_reply(code: int = 1) -> bytes:
        return b"\x05" + bytes((code,)) + b"\x00\x01\x00\x00\x00\x00\x00\x00"

    @staticmethod
    def _new_backend_stats() -> dict[str, object]:
        return {
            "active": 0,
            "latency_ms": 750.0,
            "health_latency_ms": 750.0,
            "failures": 0,
            "failure_streak": 0,
            "cooldown_until": 0.0,
            "last_success": 0.0,
            "connection_attempts": 0,
            "successful_connects": 0,
            "tcp_connect_failures": 0,
            "socks_handshake_failures": 0,
            "connect_timeouts": 0,
            "connect_io_failures": 0,
            "destination_rejections": 0,
            "relay_upstream_errors": 0,
            "relay_client_errors": 0,
            "last_failure_kind": "",
            "last_failure_at": 0.0,
            "last_failure_latency_ms": None,
            "last_outcome": "",
            "connect_latency_samples_ms": [],
            "relay_error_times": [],
        }

    def _stats_for_endpoint(self, endpoint: tuple[str, int]) -> dict[str, object]:
        stats = self._backend_stats.get(endpoint)
        if stats is None:
            stats = self._new_backend_stats()
            self._backend_stats[endpoint] = stats
            return stats
        for key, value in self._new_backend_stats().items():
            if key not in stats:
                stats[key] = list(value) if isinstance(value, list) else value
        return stats

    def _backend_latency_samples(self, endpoint: tuple[str, int]) -> tuple[float, ...]:
        with self._lock:
            stats = self._stats_for_endpoint(endpoint)
            values = stats.get("connect_latency_samples_ms", ())
            return tuple(float(value) for value in values if isinstance(value, (int, float)))

    def _record_backend_attempt(self, endpoint: tuple[str, int]) -> None:
        with self._lock:
            stats = self._stats_for_endpoint(endpoint)
            stats["connection_attempts"] = int(stats["connection_attempts"]) + 1
            stats["last_outcome"] = "connecting"

    def _ordered_backends(self) -> list[tuple[str, int]]:
        candidates: list[tuple[str, int]] = []
        health_latencies: dict[tuple[str, int], float] = {}
        for item in self._backend_provider() or ():
            try:
                values = tuple(item)
                if len(values) not in {2, 3}:
                    continue
                host = str(values[0])
                port = int(values[1])
                if host in {"127.0.0.1", "::1", "localhost"} and 1 <= port <= 65535:
                    candidate = (host, port)
                    if candidate not in candidates:
                        candidates.append(candidate)
                    if len(values) == 3 and values[2] is not None:
                        latency = float(values[2])
                        if latency >= 0:
                            health_latencies[candidate] = latency
            except (TypeError, ValueError):
                continue
        if not candidates:
            return []

        now = time.monotonic()
        with self._lock:
            # Ports are dynamically allocated when Tor workers restart. Retain
            # statistics for old endpoints only while an existing stream still
            # holds a reservation; otherwise stale entries would grow forever.
            for endpoint in tuple(self._backend_stats):
                if endpoint not in candidates and int(self._backend_stats[endpoint]["active"]) == 0:
                    del self._backend_stats[endpoint]
            for endpoint in candidates:
                stats = self._stats_for_endpoint(endpoint)
                if endpoint in health_latencies:
                    stats["health_latency_ms"] = health_latencies[endpoint]
                relay_times = [
                    float(value)
                    for value in stats.get("relay_error_times", ())
                    if now - float(value) <= 60.0
                ]
                stats["relay_error_times"] = relay_times
            # Healthy backends are always preferred, but cooled-down peers
            # remain as fallbacks in case every preferred endpoint fails.
            available = list(candidates)
            offset = self._cursor % len(available)
            self._cursor = (self._cursor + 1) % max(1, len(available))
            tie_order = {
                endpoint: (position - offset) % len(available)
                for position, endpoint in enumerate(available)
            }
            def backend_score(endpoint: tuple[str, int]):
                stats = self._backend_stats[endpoint]
                cooldown_until = float(stats["cooldown_until"])
                active = int(stats["active"])
                relay_error_count = len(stats.get("relay_error_times", ()))
                # Established-stream socket errors are ambiguous (the exit or
                # destination may have closed). Bias future selection mildly,
                # but never quarantine a worker from this signal alone.
                relay_penalty = min(250.0, relay_error_count * 50.0)
                latency = (
                    float(stats["health_latency_ms"]) * 0.65
                    + float(stats["latency_ms"]) * 0.35
                    + relay_penalty
                )
                cooldown_score = (
                    1 if cooldown_until > now else 0,
                    cooldown_until if cooldown_until > now else 0.0,
                )
                if self._selection_mode == "latency":
                    # Prefer consistently fast backends, while retaining a
                    # small concurrency and failure penalty to avoid overload.
                    latency_cost = (
                        latency
                        + active * max(5.0, latency * 0.06)
                        + int(stats["failures"]) * 25.0
                    )
                    return (
                        *cooldown_score,
                        latency_cost,
                        active,
                        tie_order[endpoint],
                    )
                return (
                    *cooldown_score,
                    active * max(1.0, latency),
                    active,
                    # Balanced mode rotates evenly when load is equal.
                    tie_order[endpoint] if active == 0 else 0,
                    latency,
                    int(stats["failures"]),
                )

            available.sort(key=backend_score)
            return available

    def _reserve_backend(self, endpoint: tuple[str, int]) -> bool:
        with self._lock:
            if self._stop.is_set():
                return False
            stats = self._stats_for_endpoint(endpoint)
            stats["active"] = int(stats["active"]) + 1
            return True

    def _record_backend_success(self, endpoint: tuple[str, int], latency_ms: float) -> None:
        with self._lock:
            stats = self._stats_for_endpoint(endpoint)
            previous = float(stats["latency_ms"])
            sample = max(0.0, float(latency_ms))
            stats["latency_ms"] = sample if previous <= 0 else previous * 0.7 + sample * 0.3
            samples = list(stats.get("connect_latency_samples_ms", ()))
            samples.append(sample)
            stats["connect_latency_samples_ms"] = samples[-30:]
            stats["successful_connects"] = int(stats["successful_connects"]) + 1
            stats["failures"] = 0
            stats["failure_streak"] = 0
            stats["cooldown_until"] = 0.0
            stats["last_success"] = time.monotonic()
            stats["last_outcome"] = "connected"

    def _record_backend_failure(
        self,
        endpoint: tuple[str, int],
        failure_kind: str,
        *,
        latency_ms: float | None = None,
    ) -> None:
        with self._lock:
            stats = self._stats_for_endpoint(endpoint)
            streak = int(stats["failure_streak"]) + 1
            stats["failure_streak"] = streak
            stats["failures"] = streak
            stats["last_failure_kind"] = str(failure_kind)
            stats["last_failure_at"] = time.monotonic()
            stats["last_failure_latency_ms"] = (
                max(0.0, float(latency_ms))
                if latency_ms is not None and math.isfinite(float(latency_ms))
                else None
            )
            stats["last_outcome"] = str(failure_kind)
            if failure_kind.startswith("backend_tcp_connect"):
                stats["tcp_connect_failures"] = int(stats["tcp_connect_failures"]) + 1
            elif failure_kind.startswith("backend_socks_handshake"):
                stats["socks_handshake_failures"] = int(stats["socks_handshake_failures"]) + 1
            elif failure_kind == "backend_connect_timeout":
                stats["connect_timeouts"] = int(stats["connect_timeouts"]) + 1
            else:
                stats["connect_io_failures"] = int(stats["connect_io_failures"]) + 1
            # Censored attempts are excluded from successful-connect latency samples.
            stats["cooldown_until"] = time.monotonic() + min(
                30.0, float(2 ** min(streak, 5))
            )

    def _record_backend_destination_failure(
        self, endpoint: tuple[str, int], reply_code: int
    ) -> None:
        with self._lock:
            stats = self._stats_for_endpoint(endpoint)
            stats["destination_rejections"] = int(stats["destination_rejections"]) + 1
            # Tor answered the SOCKS request, so the backend is reachable even
            # though this exit/destination combination refused the connection.
            stats["failure_streak"] = 0
            stats["failures"] = 0
            stats["cooldown_until"] = 0.0
            stats["last_success"] = time.monotonic()
            stats["last_outcome"] = f"destination_reply_0x{int(reply_code):02x}"

    def _record_backend_relay_outcome(
        self, endpoint: tuple[str, int], outcome: str
    ) -> None:
        with self._lock:
            stats = self._stats_for_endpoint(endpoint)
            if outcome in {"upstream_read_error", "upstream_write_error"}:
                stats["relay_upstream_errors"] = int(stats["relay_upstream_errors"]) + 1
                recent = [
                    float(value)
                    for value in stats.get("relay_error_times", ())
                    if time.monotonic() - float(value) <= 60.0
                ]
                recent.append(time.monotonic())
                stats["relay_error_times"] = recent[-32:]
            elif outcome in {"client_read_error", "client_write_error"}:
                stats["relay_client_errors"] = int(stats["relay_client_errors"]) + 1
            stats["last_outcome"] = str(outcome)

    def _release_backend(self, endpoint: tuple[str, int]) -> None:
        with self._lock:
            stats = self._backend_stats.get(endpoint)
            if stats is not None:
                stats["active"] = max(0, int(stats["active"]) - 1)

    @property
    def backend_metrics(self) -> dict[tuple[str, int], dict[str, object]]:
        """Return a snapshot of per-backend load, retry outcomes and dial quality."""
        with self._lock:
            return {
                endpoint: {
                    key: list(value) if isinstance(value, list) else value
                    for key, value in stats.items()
                }
                for endpoint, stats in self._backend_stats.items()
            }

    def _client_is_loopback(self, client: socket.socket) -> bool:
        try:
            peer_host = str(client.getpeername()[0]).split("%", 1)[0]
            return ipaddress.ip_address(peer_host).is_loopback
        except (OSError, ValueError, TypeError, IndexError):
            return False

    def _authenticate_client(self, client: socket.socket, methods: bytes) -> bool:
        """Negotiate SOCKS5 auth; wildcard listeners require RFC 1929 for non-local peers."""
        local_client = self._client_is_loopback(client)
        has_credentials = bool(self._username and self._password)
        if local_client and 0 in methods:
            client.sendall(b"\x05\x00")
            return True
        if not has_credentials or 2 not in methods:
            client.sendall(b"\x05\xff")
            return False

        client.sendall(b"\x05\x02")
        auth_version = self._recv_exact(client, 1)[0]
        if auth_version != 1:
            client.sendall(b"\x01\x01")
            return False
        username_length = self._recv_exact(client, 1)[0]
        if username_length == 0:
            client.sendall(b"\x01\x01")
            return False
        supplied_username = self._recv_exact(client, username_length)
        password_length = self._recv_exact(client, 1)[0]
        if password_length == 0:
            client.sendall(b"\x01\x01")
            return False
        supplied_password = self._recv_exact(client, password_length)
        valid = hmac.compare_digest(supplied_username, self._username)
        valid = hmac.compare_digest(supplied_password, self._password) and valid
        client.sendall(b"\x01\x00" if valid else b"\x01\x01")
        return valid

    def _relay(self, left: socket.socket, right: socket.socket, idle_timeout: float) -> str:
        """Relay an established stream and identify which side raised an I/O error."""
        active = {left, right}
        peers = {left: right, right: left}
        while active:
            try:
                readable, _, _ = select.select(list(active), [], [], idle_timeout)
            except (OSError, ValueError):
                return "relay_select_error"
            if not readable:
                return "idle_timeout"
            for source in readable:
                try:
                    payload = source.recv(65536)
                except (OSError, TimeoutError):
                    if source is right:
                        return "upstream_read_error"
                    active.discard(source)
                    try:
                        right.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    continue
                destination = peers[source]
                if not payload:
                    active.discard(source)
                    try:
                        destination.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    continue
                try:
                    destination.sendall(payload)
                except (OSError, TimeoutError):
                    return "upstream_write_error" if destination is right else "client_write_error"
                if self._traffic_recorder is not None:
                    direction = "upload" if source is left else "download"
                    try:
                        self._traffic_recorder(len(payload), direction)
                    except Exception:
                        LOGGER.debug("Could not enqueue SOCKS gateway traffic accounting event.", exc_info=True)
        return "clean_close"

    def _handle_client(self, client: socket.socket) -> None:
        upstream: socket.socket | None = None
        leased_backend: tuple[str, int] | None = None
        try:
            client.settimeout(self._handshake_timeout)
            version_and_count = self._recv_exact(client, 2)
            if version_and_count[0] != 5 or version_and_count[1] == 0:
                return
            methods = self._recv_exact(client, version_and_count[1])
            if not self._authenticate_client(client, methods):
                return
            request = self._read_request(client)
            destination_host, destination_port = self._request_destination(request)
            try:
                destination_route = (
                    self._host_router(destination_host)
                    if self._host_router is not None else "tor"
                )
            except Exception:
                LOGGER.exception("Could not evaluate SOCKS destination host policy; rejecting the connection.")
                client.sendall(self._failure_reply(1))
                return

            # Per-app proxy exclusions also cover applications that explicitly
            # use TorProxy's SOCKS5 gateway. Host blocks remain authoritative,
            # and Onion Services must always continue through Tor.
            is_onion = destination_host.rstrip(".").casefold().endswith(".onion")
            if destination_route == "tor" and not is_onion:
                try:
                    executable = resolve_proxy_client_executable(
                        client.getpeername(),
                        client.getsockname(),
                    )
                except OSError:
                    executable = None
                if executable and is_app_excluded(executable, "proxy"):
                    destination_route = "direct"

            if destination_route == "blocked":
                LOGGER.debug("Rejected SOCKS CONNECT because the destination matches a blocked-host rule.")
                # RFC 1928 reply code 0x02: connection not allowed by ruleset.
                client.sendall(self._failure_reply(2))
                return
            if destination_route == "direct":
                try:
                    upstream = self._connect_direct(destination_host, destination_port)
                except (OSError, TimeoutError, ValueError):
                    LOGGER.debug("An explicitly excluded SOCKS destination could not be reached directly.", exc_info=True)
                    try:
                        client.sendall(self._failure_reply(5))
                    except OSError:
                        pass
                    return
                upstream.settimeout(None)
                client.sendall(self._success_reply(upstream))
                client.settimeout(None)
                self._relay(client, upstream, self._idle_timeout)
                return
            if destination_route != "tor":
                LOGGER.error("Unknown SOCKS destination route %r; rejecting connection.", destination_route)
                client.sendall(self._failure_reply(2))
                return

            last_reply: bytes | None = None
            attempted_backends = 0
            onion_destination = destination_host.rstrip(".").casefold().endswith(".onion")
            connect_budget = self._onion_connect_timeout if onion_destination else self._backend_connect_timeout
            connect_deadline = time.monotonic() + connect_budget

            backends = self._ordered_backends()
            for attempt_index, endpoint in enumerate(backends):
                if self._stop.is_set():
                    return
                remaining_budget = connect_deadline - time.monotonic()
                if remaining_budget <= 0:
                    break
                remaining_attempts = len(backends) - attempt_index
                attempt_timeout = self._retry_policy.attempt_timeout(
                    remaining_budget,
                    remaining_attempts,
                    self._backend_latency_samples(endpoint),
                )
                attempt_deadline = min(connect_deadline, time.monotonic() + attempt_timeout)
                if not self._reserve_backend(endpoint):
                    continue
                self._record_backend_attempt(endpoint)
                attempted_backends += 1
                candidate: socket.socket | None = None
                keep_reservation = False
                attempt_started = time.monotonic()
                attempt_stage = "tcp_connect"
                try:
                    candidate = socket.create_connection(
                        endpoint,
                        timeout=min(
                            self._connect_timeout,
                            max(0.05, attempt_deadline - time.monotonic()),
                        ),
                    )
                    if not self._track(candidate, True):
                        raise OSError("SOCKS gateway is stopping.")
                    # The local SOCKS greeting must fit inside this worker slice.
                    attempt_stage = "socks_greeting"
                    candidate.settimeout(min(
                        self._handshake_timeout,
                        max(0.05, attempt_deadline - time.monotonic()),
                    ))
                    candidate.sendall(b"\x05\x01\x00")
                    if self._recv_exact(candidate, 2) != b"\x05\x00":
                        raise OSError("Tor SOCKS backend rejected no-auth negotiation.")
                    candidate.sendall(request)
                    remaining_attempt_budget = attempt_deadline - time.monotonic()
                    if remaining_attempt_budget <= 0:
                        raise TimeoutError("Adaptive Tor backend attempt budget expired.")
                    attempt_stage = "destination_connect"
                    candidate.settimeout(remaining_attempt_budget)
                    reply = self._read_reply(candidate)
                    elapsed_ms = (time.monotonic() - attempt_started) * 1000.0
                    if reply[1] == 0:
                        self._record_backend_success(endpoint, elapsed_ms)
                        try:
                            client.sendall(reply)
                        except OSError:
                            # A local client disconnect is not a Tor worker fault.
                            return
                        client.settimeout(None)
                        candidate.settimeout(None)
                        upstream = candidate
                        candidate = None
                        leased_backend = endpoint
                        keep_reservation = True
                        relay_outcome = self._relay(client, upstream, self._idle_timeout)
                        self._record_backend_relay_outcome(endpoint, relay_outcome)
                        return
                    # A nonzero SOCKS reply describes this destination/exit attempt,
                    # not a failure of the local Tor SOCKS listener.
                    self._record_backend_destination_failure(endpoint, reply[1])
                    last_reply = reply
                    LOGGER.warning(
                        "Tor SOCKS backend could not connect to destination: destination=%s:%s "
                        "backend=%s:%s reply=0x%02x (%s). The backend completed SOCKS negotiation; "
                        "this is a destination-connect failure, not a local gateway listener failure.",
                        destination_host,
                        destination_port,
                        endpoint[0],
                        endpoint[1],
                        reply[1],
                        _socks_reply_reason(reply[1]),
                    )
                except (OSError, TimeoutError, ValueError) as exc:
                    if not self._stop.is_set():
                        failure_kind = classify_backend_failure(attempt_stage, exc)
                        elapsed_ms = (time.monotonic() - attempt_started) * 1000.0
                        self._record_backend_failure(
                            endpoint, failure_kind, latency_ms=elapsed_ms
                        )
                    if time.monotonic() >= connect_deadline:
                        LOGGER.warning(
                            "The shared Tor SOCKS CONNECT wait budget expired after %.1f seconds "
                            "while waiting for destination=%s:%s; no further backend will be tried.",
                            connect_budget,
                            destination_host,
                            destination_port,
                        )
                        break
                    LOGGER.debug(
                        "A Tor SOCKS backend attempt failed before CONNECT was established "
                        "(backend=%s:%s, stage=%s, kind=%s).",
                        endpoint[0],
                        endpoint[1],
                        attempt_stage,
                        classify_backend_failure(attempt_stage, exc),
                    )
                finally:
                    if candidate is not None:
                        self._track(candidate, False)
                        try:
                            candidate.close()
                        except OSError:
                            pass
                    if not keep_reservation:
                        self._release_backend(endpoint)

            if last_reply is not None:
                LOGGER.warning(
                    "After trying %d available Tor SOCKS backend(s), no connection was established for destination=%s:%s; "
                    "returning reply=0x%02x (%s) to the local client.",
                    attempted_backends,
                    destination_host,
                    destination_port,
                    last_reply[1],
                    _socks_reply_reason(last_reply[1]),
                )
            elif attempted_backends == 0:
                LOGGER.error(
                    "No healthy Tor SOCKS backend was available for destination=%s:%s.",
                    destination_host,
                    destination_port,
                )
            try:
                client.sendall(last_reply or self._failure_reply(1))
            except OSError:
                pass
        except (OSError, TimeoutError, ValueError):
            LOGGER.debug("Rejected or interrupted local SOCKS client.", exc_info=True)
        finally:
            if upstream is not None:
                self._track(upstream, False)
                try:
                    upstream.close()
                except OSError:
                    pass
            if leased_backend is not None:
                self._release_backend(leased_backend)
            self._track(client, False)
            try:
                client.close()
            except OSError:
                pass

    def stop(self, *, timeout: float = 5.0) -> None:
        self._stop.set()
        with self._lock:
            listener, self._listener = self._listener, None
            clients = tuple(self._clients)
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        for client in clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                client.close()
            except OSError:
                pass
        deadline = time.monotonic() + max(0.1, float(timeout))
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
        if thread is not None and thread.is_alive():
            raise SocksGatewayError("The primary Tor SOCKS failover listener is still active.")

        with self._lock:
            session_threads = tuple(self._session_threads)
        for worker in session_threads:
            if worker is not threading.current_thread():
                worker.join(timeout=max(0.0, deadline - time.monotonic()))
        with self._lock:
            active_sessions = sum(1 for worker in self._session_threads if worker.is_alive())
        if active_sessions:
            raise SocksGatewayError(
                "The primary Tor SOCKS gateway cannot stop while previous client sessions are "
                f"still active ({active_sessions})."
            )
        with self._lock:
            self._thread = None
            self._session_threads.clear()
            self._clients.clear()
        LOGGER.info("Primary Tor SOCKS failover gateway stopped.")
