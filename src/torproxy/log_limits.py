"""Shared size limits for Tor runtime log files.

The helper keeps the newest log data in place instead of renaming an active file:
Tor may hold the log file open for the entire process lifetime on every platform.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Any

DEFAULT_TOR_LOG_MAX_MB = 50
MIN_TOR_LOG_MAX_MB = 1
MAX_TOR_LOG_MAX_MB = 1024
MIB = 1024 * 1024


def normalize_tor_log_max_mb(value: Any) -> int:
    """Return a validated log-size preference in MiB."""
    if type(value) is not int or not MIN_TOR_LOG_MAX_MB <= value <= MAX_TOR_LOG_MAX_MB:
        raise ValueError(
            f"Tor log size must be an integer between {MIN_TOR_LOG_MAX_MB} and {MAX_TOR_LOG_MAX_MB} MB."
        )
    return value


def tor_log_max_bytes_from_config(config=None) -> int:
    """Read the global Tor log cap, safely falling back for early startup callers."""
    if config is None:
        try:
            from config import CONFIG
            config = CONFIG
        except Exception:
            return DEFAULT_TOR_LOG_MAX_MB * MIB
    try:
        value = config.get("tor_log_max_mb", DEFAULT_TOR_LOG_MAX_MB)
        value = normalize_tor_log_max_mb(value)
    except (AttributeError, KeyError, TypeError, ValueError):
        value = DEFAULT_TOR_LOG_MAX_MB
    return value * MIB


def _drop_partial_prefix(data: bytes, *, started_at_file_start: bool) -> bytes:
    """Avoid preserving a truncated first log line after compaction."""
    if started_at_file_start or not data:
        return data
    newline = data.find(b"\n")
    return data[newline + 1:] if newline >= 0 else data


def trim_log_handle(handle, max_bytes: int) -> bool:
    """Trim an open seekable binary handle in place, retaining its newest whole lines."""
    maximum = max(1, int(max_bytes))
    handle.flush()
    handle.seek(0, 2)
    size = handle.tell()
    if size <= maximum:
        handle.seek(0, 2)
        return False

    keep_bytes = max(1, maximum * 3 // 4)
    start = max(0, size - keep_bytes)
    handle.seek(start)
    tail = handle.read(keep_bytes)
    tail = _drop_partial_prefix(tail, started_at_file_start=(start == 0))
    if len(tail) > maximum:
        tail = tail[-maximum:]
        tail = _drop_partial_prefix(tail, started_at_file_start=False)

    handle.seek(0)
    handle.truncate(0)
    handle.write(tail)
    handle.flush()
    handle.seek(0, 2)
    return True


def append_bounded_log_chunk(handle, chunk: bytes, max_bytes: int) -> tuple[bool, int]:
    """Append one process-output chunk while keeping the on-disk file within its cap.

    Compaction is amortized: when the cap is reached, old data is reduced to about
    three quarters of the limit before the new chunk is appended. The returned
    offset is the new file offset at which this chunk begins.
    """
    maximum = max(1, int(max_bytes))
    payload = bytes(chunk)
    if not payload:
        handle.seek(0, 2)
        return False, handle.tell()

    handle.flush()
    handle.seek(0, 2)
    size = handle.tell()
    trimmed = False
    chunk_start = size

    if len(payload) >= maximum:
        payload = payload[-maximum:]
        payload = _drop_partial_prefix(payload, started_at_file_start=False)
        handle.seek(0)
        handle.truncate(0)
        handle.write(payload)
        handle.flush()
        return True, 0

    if size + len(payload) > maximum:
        keep_limit = max(0, min(maximum - len(payload), maximum * 3 // 4))
        start = max(0, size - keep_limit)
        handle.seek(start)
        tail = handle.read(keep_limit) if keep_limit else b""
        tail = _drop_partial_prefix(tail, started_at_file_start=(start == 0))
        if len(tail) > maximum - len(payload):
            tail = tail[-(maximum - len(payload)):]
            tail = _drop_partial_prefix(tail, started_at_file_start=False)
        handle.seek(0)
        handle.truncate(0)
        handle.write(tail)
        handle.flush()
        chunk_start = len(tail)
        trimmed = True

    handle.seek(0, 2)
    handle.write(payload)
    handle.flush()
    return trimmed, chunk_start


def trim_log_file(path: str | Path, max_bytes: int) -> bool:
    """Trim an inactive Tor log file. Missing files are not an error."""
    target = Path(path)
    try:
        if not target.is_file():
            return False
        with target.open("r+b", buffering=0) as handle:
            return trim_log_handle(handle, max_bytes)
    except FileNotFoundError:
        return False


def _known_tor_log_paths(log_root: Path) -> set[Path]:
    """Find standard Main, worker, Custom Tor, and Developer Tor log paths."""
    paths: set[Path] = set()
    candidates = (
        log_root / "tor.log",
        log_root / "developer-tor" / "tor.log",
    )
    paths.update(path for path in candidates if path.is_file())
    for directory in (
        log_root / "tor-workers",
        log_root / "tor-services",
        log_root / "developer-tor",
    ):
        if directory.is_dir():
            try:
                paths.update(path for path in directory.rglob("*.log") if path.is_file())
            except OSError:
                continue
    return paths


def apply_tor_log_limit(
    max_mb: int,
    managers: Iterable[Any] = (),
    *,
    directories=None,
) -> tuple[int, int]:
    """Apply one global Tor log cap to known files and currently managed runtimes.

    Returns (number of Tor log paths inspected, number of paths that were trimmed).
    Explicit manager paths are included even when a profile uses a custom location.
    """
    limit_mb = normalize_tor_log_max_mb(max_mb)
    max_bytes = limit_mb * MIB
    roots = directories
    if roots is None:
        from .paths import user_directories
        roots = user_directories()

    manager_by_path: dict[str, Any] = {}
    for manager in managers:
        path = getattr(manager, "log_path", None)
        if path is None:
            continue
        target = Path(path).expanduser()
        manager_by_path[str(target.resolve(strict=False))] = manager

    paths = _known_tor_log_paths(Path(roots.logs))
    paths.update(Path(key) for key in manager_by_path)
    trimmed = 0

    for path in sorted(paths, key=lambda item: str(item)):
        key = str(path.expanduser().resolve(strict=False))
        manager = manager_by_path.get(key)
        setter = getattr(manager, "set_log_max_bytes", None) if manager is not None else None
        if callable(setter):
            if setter(max_bytes):
                trimmed += 1
            continue
        if trim_log_file(path, max_bytes):
            trimmed += 1

    return len(paths), trimmed
