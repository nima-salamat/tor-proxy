"""Per-application routing exclusions shared by HTTP/SOCKS proxies and System Tunnel.

The stored executable path is an identity hint only. It is never executed or
passed to a shell. Missing application binaries are retained so uninstalling an
application does not make TorProxy's tunnel configuration unusable.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
import weakref
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .paths import user_directories

LOGGER = logging.getLogger(__name__)
APP_EXCLUSIONS_FILE = "exclude_apps.json"
MAX_APP_EXCLUSIONS = 256
MAX_APP_EXCLUSIONS_BYTES = 1024 * 1024
_VALID_MODES = {"proxy", "tunnel"}

_lock = threading.RLock()
_cache: dict[str, tuple[tuple[int, int], list[dict[str, Any]]]] = {}

_proxy_scan_lock = threading.Lock()
_proxy_scan_expires_at = 0.0
_proxy_selected_paths: frozenset[str] = frozenset()
_proxy_selected_processes: list[tuple[Any, str, float]] = []
_PROXY_PROCESS_SCAN_TTL_SECONDS = 1.0

_listener_lock = threading.RLock()
_exclusion_change_listeners: weakref.WeakSet[Any] = weakref.WeakSet()


class ApplicationExclusionError(ValueError):
    """A saved or requested application exclusion is invalid."""


def register_exclusion_change_listener(listener: Any) -> None:
    """Register a live proxy server that can refresh changed application routes."""
    callback = getattr(listener, "app_exclusions_changed", None)
    if not callable(callback):
        raise TypeError("Exclusion listener must implement app_exclusions_changed().")
    with _listener_lock:
        _exclusion_change_listeners.add(listener)


def unregister_exclusion_change_listener(listener: Any) -> None:
    """Unregister a proxy server before its listener resources are closed."""
    with _listener_lock:
        _exclusion_change_listeners.discard(listener)


def _notify_exclusion_change(changed_paths: set[str]) -> None:
    if not changed_paths:
        return
    with _listener_lock:
        listeners = tuple(_exclusion_change_listeners)
    for listener in listeners:
        try:
            listener.app_exclusions_changed(tuple(sorted(changed_paths)))
        except Exception:
            LOGGER.exception("A live proxy listener could not apply updated application exclusions.")


def app_exclusions_path(config_dir: str | os.PathLike[str] | None = None) -> Path:
    root = Path(config_dir) if config_dir is not None else user_directories().config
    return root / APP_EXCLUSIONS_FILE


def normalize_executable_path(
    value: str | os.PathLike[str],
    *,
    require_existing: bool = True,
) -> str:
    """Return a normalized absolute executable path selected by the user."""
    raw = str(value or "").strip()
    if not raw:
        raise ApplicationExclusionError("Choose an application executable first.")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        raise ApplicationExclusionError("Application paths must be absolute.")
    try:
        resolved = path.resolve(strict=require_existing)
    except (OSError, RuntimeError) as exc:
        raise ApplicationExclusionError(
            f"The selected application could not be resolved: {path}"
        ) from exc
    if require_existing:
        if not resolved.is_file():
            raise ApplicationExclusionError(
                f"The selected application is not a file: {resolved}"
            )
        if os.name == "nt":
            if resolved.suffix.casefold() not in {".exe", ".com"}:
                raise ApplicationExclusionError(
                    "Select an executable application file (.exe or .com)."
                )
        elif not os.access(resolved, os.X_OK):
            raise ApplicationExclusionError(
                f"The selected file is not executable: {resolved}"
            )
    return str(resolved)


def _path_key(value: str) -> str:
    return os.path.normcase(str(Path(value).expanduser().resolve(strict=False)))


def _normalize_entries(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or len(raw) > MAX_APP_EXCLUSIONS:
        raise ApplicationExclusionError(
            f"Application exclusions must be a list of at most {MAX_APP_EXCLUSIONS} entries."
        )
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict) or set(item) != {
            "path", "bypass_proxy", "bypass_tunnel"
        }:
            raise ApplicationExclusionError(
                f"Application exclusion {index + 1} has an invalid structure."
            )
        if type(item["bypass_proxy"]) is not bool or type(item["bypass_tunnel"]) is not bool:
            raise ApplicationExclusionError(
                f"Application exclusion {index + 1} must use true/false routing options."
            )
        path = normalize_executable_path(item["path"], require_existing=False)
        key = _path_key(path)
        if key in seen:
            raise ApplicationExclusionError(
                f"The application is listed more than once: {path}"
            )
        seen.add(key)
        normalized.append({
            "path": path,
            "bypass_proxy": item["bypass_proxy"],
            "bypass_tunnel": item["bypass_tunnel"],
        })
    normalized.sort(key=lambda entry: _path_key(entry["path"]))
    return normalized


def load_app_exclusions(
    config_dir: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    """Load the validated per-user exclusion list with an mtime-backed cache."""
    path = app_exclusions_path(config_dir)
    cache_key = str(path.resolve(strict=False))
    try:
        stat_result = path.stat()
        signature = (int(stat_result.st_mtime_ns), int(stat_result.st_size))
        if stat_result.st_size > MAX_APP_EXCLUSIONS_BYTES:
            raise ApplicationExclusionError(
                "The application exclusion file exceeds the 1 MiB safety limit."
            )
    except FileNotFoundError:
        with _lock:
            _cache.pop(cache_key, None)
        return []
    except OSError as exc:
        raise ApplicationExclusionError(
            f"Could not inspect application exclusions: {exc}"
        ) from exc

    with _lock:
        cached = _cache.get(cache_key)
        if cached and cached[0] == signature:
            return [dict(entry) for entry in cached[1]]

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = _normalize_entries(raw)
    except (OSError, json.JSONDecodeError, ApplicationExclusionError) as exc:
        raise ApplicationExclusionError(
            f"Could not load {path.name}: {exc}"
        ) from exc

    with _lock:
        _cache[cache_key] = (signature, entries)
    return [dict(entry) for entry in entries]


def save_app_exclusions(
    entries: list[dict[str, Any]],
    config_dir: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    """Atomically persist the complete validated application-routing policy."""
    normalized = _normalize_entries(entries)
    previous_entries = load_app_exclusions(config_dir)
    previous_proxy = {
        _path_key(entry["path"]): entry["path"]
        for entry in previous_entries
    }
    previous_flags = {
        _path_key(entry["path"]): entry["bypass_proxy"]
        for entry in previous_entries
    }
    updated_proxy = {
        _path_key(entry["path"]): entry["path"]
        for entry in normalized
    }
    updated_flags = {
        _path_key(entry["path"]): entry["bypass_proxy"]
        for entry in normalized
    }
    changed_keys = {
        key
        for key in set(previous_proxy) | set(updated_proxy)
        if previous_flags.get(key, False) != updated_flags.get(key, False)
    }
    changed_paths = {
        previous_proxy.get(key) or updated_proxy[key]
        for key in changed_keys
    }
    path = app_exclusions_path(config_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}-", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(normalized, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if temporary.stat().st_size > MAX_APP_EXCLUSIONS_BYTES:
            raise ApplicationExclusionError(
                "The application exclusion file exceeds the 1 MiB safety limit."
            )
        if os.name != "nt":
            temporary.chmod(0o600)
        os.replace(temporary, path)
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    try:
        stat_result = path.stat()
        signature = (int(stat_result.st_mtime_ns), int(stat_result.st_size))
    except OSError:
        signature = (-1, -1)
    cache_key = str(path.resolve(strict=False))
    with _lock:
        _cache[cache_key] = (signature, normalized)
    _invalidate_proxy_process_cache()
    _notify_exclusion_change(changed_paths)
    return [dict(entry) for entry in normalized]


def upsert_app_exclusion(
    path: str | os.PathLike[str],
    *,
    bypass_proxy: bool = True,
    bypass_tunnel: bool = True,
    config_dir: str | os.PathLike[str] | None = None,
) -> tuple[bool, list[dict[str, Any]]]:
    """Add or update one executable exclusion."""
    executable = normalize_executable_path(path, require_existing=True)
    if type(bypass_proxy) is not bool or type(bypass_tunnel) is not bool:
        raise ApplicationExclusionError("Routing options must be true or false.")
    entries = load_app_exclusions(config_dir)
    key = _path_key(executable)
    updated = []
    found = False
    for entry in entries:
        if _path_key(entry["path"]) == key:
            updated.append({
                "path": executable,
                "bypass_proxy": bypass_proxy,
                "bypass_tunnel": bypass_tunnel,
            })
            found = True
        else:
            updated.append(entry)
    if not found:
        updated.append({
            "path": executable,
            "bypass_proxy": bypass_proxy,
            "bypass_tunnel": bypass_tunnel,
        })
    result = save_app_exclusions(updated, config_dir)
    return not found, result


def remove_app_exclusion(
    path: str | os.PathLike[str],
    config_dir: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    key = _path_key(str(path))
    entries = [
        entry for entry in load_app_exclusions(config_dir)
        if _path_key(entry["path"]) != key
    ]
    return save_app_exclusions(entries, config_dir)


def is_app_excluded(
    executable_path: str | os.PathLike[str] | None,
    mode: str,
    config_dir: str | os.PathLike[str] | None = None,
) -> bool:
    """Check whether one identified executable is excluded from a routing layer."""
    if mode not in _VALID_MODES or not executable_path:
        return False
    key = _path_key(str(executable_path))
    option = "bypass_proxy" if mode == "proxy" else "bypass_tunnel"
    try:
        return any(
            _path_key(entry["path"]) == key and entry[option]
            for entry in load_app_exclusions(config_dir)
        )
    except ApplicationExclusionError:
        # A broken policy must never silently send a flow outside Tor.
        LOGGER.warning("Application exclusion policy is invalid; retaining Tor routing.", exc_info=True)
        return False


def _endpoint_key(address: Any) -> tuple[str, int] | None:
    try:
        host = str(address.ip if hasattr(address, "ip") else address[0]).split("%", 1)[0]
        port = int(address.port if hasattr(address, "port") else address[1])
        import ipaddress
        parsed = ipaddress.ip_address(host)
        if getattr(parsed, "ipv4_mapped", None) is not None:
            parsed = parsed.ipv4_mapped
        return parsed.compressed, port
    except (AttributeError, IndexError, TypeError, ValueError, OverflowError):
        return None


def _invalidate_proxy_process_cache() -> None:
    global _proxy_scan_expires_at, _proxy_selected_paths, _proxy_selected_processes
    with _proxy_scan_lock:
        _proxy_scan_expires_at = 0.0
        _proxy_selected_paths = frozenset()
        _proxy_selected_processes = []


def _scan_selected_proxy_processes(
    wanted_paths: set[str],
) -> list[tuple[Any, str, float]]:
    """Cache process handles for selected executables, not all system sockets."""
    try:
        import psutil
    except ImportError:
        LOGGER.debug("psutil is unavailable; per-application HTTP proxy exclusions are inactive.")
        return []

    found: list[tuple[Any, str, float]] = []
    try:
        for process in psutil.process_iter(["exe", "create_time"]):
            try:
                executable = process.info.get("exe")
                if not executable or _path_key(executable) not in wanted_paths:
                    continue
                created = process.info.get("create_time")
                if created is None:
                    created = process.create_time()
                found.append((
                    process,
                    str(Path(executable).resolve(strict=False)),
                    float(created),
                ))
            except (psutil.Error, OSError, RuntimeError, TypeError, ValueError):
                # Unreadable or short-lived processes are not treated as bypasses.
                continue
    except (psutil.Error, OSError, RuntimeError, TypeError):
        LOGGER.debug("Could not enumerate selected application processes.")
    return found


def _selected_proxy_processes(
    wanted_paths: set[str],
) -> list[tuple[Any, str, float]]:
    global _proxy_scan_expires_at, _proxy_selected_paths, _proxy_selected_processes
    signature = frozenset(wanted_paths)
    now = time.monotonic()
    with _proxy_scan_lock:
        if (
            now >= _proxy_scan_expires_at
            or signature != _proxy_selected_paths
        ):
            _proxy_selected_processes = _scan_selected_proxy_processes(wanted_paths)
            _proxy_selected_paths = signature
            _proxy_scan_expires_at = now + _PROXY_PROCESS_SCAN_TTL_SECONDS
        return list(_proxy_selected_processes)


def resolve_proxy_client_executable(
    client_address: tuple,
    server_address: tuple,
    config_dir: str | os.PathLike[str] | None = None,
    *,
    executable_paths: Iterable[str | os.PathLike[str]] | None = None,
) -> str | None:
    """Resolve a loopback proxy client to one of the selected executables.

    Process enumeration is cached, but the selected processes' live TCP sockets
    are checked for every new proxy connection. This avoids caching stale socket
    snapshots that can miss connections opened just after a scan. If the OS does
    not expose a process identity, the caller keeps the normal Tor route.
    """
    try:
        import ipaddress
        client_ip = ipaddress.ip_address(str(client_address[0]).split("%", 1)[0])
        server_ip = ipaddress.ip_address(str(server_address[0]).split("%", 1)[0])
        if not client_ip.is_loopback or not server_ip.is_loopback:
            return None
        client_endpoint = _endpoint_key(client_address)
        server_endpoint = _endpoint_key(server_address)
        if client_endpoint is None or server_endpoint is None:
            return None
        key = (
            client_endpoint[0], client_endpoint[1],
            server_endpoint[0], server_endpoint[1],
        )
    except (IndexError, TypeError, ValueError):
        return None

    if executable_paths is None:
        try:
            # Resolve every application present in the panel, even if its Proxy
            # checkbox is currently off. That lets a later hot change identify
            # and reconnect an already-open proxy session safely.
            wanted = {
                _path_key(entry["path"])
                for entry in load_app_exclusions(config_dir)
            }
        except ApplicationExclusionError:
            LOGGER.warning("Could not read app proxy exclusions; retaining Tor routing.", exc_info=True)
            return None
    else:
        try:
            wanted = {_path_key(value) for value in executable_paths if str(value).strip()}
        except (OSError, RuntimeError, TypeError, ValueError):
            return None
    if not wanted:
        return None

    try:
        import psutil
    except ImportError:
        return None

    for process, executable, created in _selected_proxy_processes(wanted):
        try:
            # Prevent a reused PID from inheriting an old selected application's bypass.
            if abs(float(process.create_time()) - created) > 0.000001:
                continue
            for connection in process.net_connections(kind="tcp"):
                if str(connection.status).upper() != "ESTABLISHED":
                    continue
                local = _endpoint_key(connection.laddr)
                remote = _endpoint_key(connection.raddr)
                if local is None or remote is None:
                    continue
                if (
                    local[0] == key[0]
                    and local[1] == key[1]
                    and remote[0] == key[2]
                    and remote[1] == key[3]
                ):
                    return executable
        except (psutil.Error, OSError, RuntimeError, TypeError, ValueError):
            # Access-denied or short-lived processes fail closed to the Tor route.
            continue
    return None
