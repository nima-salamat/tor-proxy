"""Bounded, byte-offset based helpers for reading a live log file."""
from __future__ import annotations

from pathlib import Path

READ_CHUNK_SIZE = 16 * 1024
MAX_SCAN_BYTES = 4 * 1024 * 1024


def _line_records(
    data: bytes,
    absolute_start: int,
    *,
    drop_partial_first: bool,
) -> list[tuple[int, str]]:
    """Split UTF-8 log bytes into lines while retaining each line's file offset."""
    parts = data.split(b"\n")
    positions: list[int] = []
    position = absolute_start
    for part in parts:
        positions.append(position)
        position += len(part) + 1

    if data.endswith(b"\n") and parts:
        parts.pop()
        positions.pop()
    if drop_partial_first and parts:
        parts.pop(0)
        positions.pop(0)

    return [
        (line_offset, raw.rstrip(b"\r").decode("utf-8", errors="replace"))
        for line_offset, raw in zip(positions, parts)
        if raw
    ]


def _handle_starts_on_line_boundary(handle, offset: int) -> bool:
    """Return whether offset is at file start or immediately after a newline."""
    if offset <= 0:
        return True
    handle.seek(offset - 1)
    return handle.read(1) == b"\n"


def read_log_anchor(path: Path, offset: int, *, anchor_bytes: int = 64) -> bytes:
    """Return a short content marker immediately before a stream cursor."""
    target = Path(path)
    end = max(0, int(offset))
    start = max(0, end - max(1, int(anchor_bytes)))
    try:
        with target.open("rb") as handle:
            handle.seek(start)
            return handle.read(end - start)
    except FileNotFoundError:
        return b""


def read_log_snapshot(
    path: Path, line_count: int
) -> tuple[list[tuple[int, str]], int, int, bytes]:
    """Read the initial/latest tail and its cursor marker as one worker operation."""
    lines, older_offset, stream_offset = read_log_tail(path, line_count)
    return lines, older_offset, stream_offset, read_log_anchor(path, stream_offset)


def read_log_tail(path: Path, line_count: int) -> tuple[list[tuple[int, str]], int, int]:
    """Return at most line_count tail lines, their starting offset, and file size."""
    count = max(1, int(line_count))
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            cursor = size
            chunks: list[bytes] = []
            newline_count = 0
            scanned_bytes = 0
            while cursor > 0 and newline_count <= count and scanned_bytes < MAX_SCAN_BYTES:
                take = min(READ_CHUNK_SIZE, cursor, MAX_SCAN_BYTES - scanned_bytes)
                cursor -= take
                handle.seek(cursor)
                chunk = handle.read(take)
                chunks.append(chunk)
                scanned_bytes += take
                newline_count += chunk.count(b"\n")
            data = b"".join(reversed(chunks))
            boundary = _handle_starts_on_line_boundary(handle, cursor)
        lines = _line_records(
            data, cursor, drop_partial_first=cursor > 0 and not boundary
        )
        visible = lines[-count:]
        first_offset = visible[0][0] if visible else size
        return visible, first_offset, size
    except FileNotFoundError:
        return [], 0, 0


def read_log_page_before(
    path: Path,
    before_offset: int,
    line_count: int = 500,
) -> tuple[list[tuple[int, str]], int]:
    """Read a page of lines strictly older than before_offset, without overlap."""
    count = max(1, int(line_count))
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            boundary = min(max(0, int(before_offset)), size)
            cursor = boundary
            chunks: list[bytes] = []
            newline_count = 0
            scanned_bytes = 0
            while cursor > 0 and newline_count <= count and scanned_bytes < MAX_SCAN_BYTES:
                take = min(READ_CHUNK_SIZE, cursor, MAX_SCAN_BYTES - scanned_bytes)
                cursor -= take
                handle.seek(cursor)
                chunk = handle.read(take)
                chunks.append(chunk)
                scanned_bytes += take
                newline_count += chunk.count(b"\n")
            data = b"".join(reversed(chunks))
            line_boundary = _handle_starts_on_line_boundary(handle, cursor)
        lines = _line_records(
            data, cursor, drop_partial_first=cursor > 0 and not line_boundary
        )
        # The last line before the boundary may be a partial suffix if a page
        # boundary is not exactly at a line start. Exclude any line crossing it.
        lines = [(offset, text) for offset, text in lines if offset < boundary]
        page = lines[-count:]
        start_offset = page[0][0] if page else 0
        return page, start_offset
    except FileNotFoundError:
        return [], 0


def read_log_update(
    path: Path,
    stream_offset: int,
    pending_bytes: bytes = b"",
    pending_start_offset: int = 0,
    previous_file_size: int | None = None,
    previous_anchor: bytes = b"",
    *,
    chunk_size: int = READ_CHUNK_SIZE * 4,
) -> dict[str, object]:
    """Read and decode one bounded live-log chunk for a background worker.

    All filesystem access and UTF-8/line parsing happen before returning to the
    GUI thread. If the writer compacts or clears the file, the cursor is reset.
    """
    target = Path(path)
    try:
        file_size = target.stat().st_size
    except FileNotFoundError:
        return {
            "missing": True,
            "truncated": False,
            "file_size": 0,
            "new_lines": [],
            "stream_offset": 0,
            "pending_bytes": b"",
            "pending_start_offset": 0,
            "stream_anchor": b"",
        }

    offset = max(0, int(stream_offset))
    pending = bytes(pending_bytes or b"")
    pending_start = max(0, int(pending_start_offset))
    previous_size = None if previous_file_size is None else max(0, int(previous_file_size))
    anchor = bytes(previous_anchor or b"")
    anchor_changed = bool(anchor) and read_log_anchor(target, offset) != anchor
    truncated = (
        file_size < offset
        or (previous_size is not None and file_size < previous_size)
        or anchor_changed
    )
    if truncated:
        # A compacted/cleared log is a new visible history. Jump to its recent
        # tail instead of replaying tens or hundreds of MiB from byte zero.
        lines, older_offset, stream_offset = read_log_tail(target, 500)
        stream_anchor = read_log_anchor(target, stream_offset)
        return {
            "missing": False,
            "truncated": True,
            "file_size": stream_offset,
            "new_lines": lines,
            "older_offset": older_offset,
            "stream_offset": stream_offset,
            "pending_bytes": b"",
            "pending_start_offset": stream_offset,
            "stream_anchor": stream_anchor,
        }

    try:
        with target.open("rb") as handle:
            handle.seek(offset)
            chunk = handle.read(max(1, int(chunk_size)))
            new_offset = handle.tell()
    except FileNotFoundError:
        return {
            "missing": True,
            "truncated": truncated,
            "file_size": 0,
            "new_lines": [],
            "stream_offset": 0,
            "pending_bytes": b"",
            "pending_start_offset": 0,
            "stream_anchor": b"",
        }

    initial_offset = pending_start if pending else offset
    payload = pending + chunk
    parts = payload.split(b"\n")
    next_pending = parts.pop() if parts else b""
    position = initial_offset
    new_lines: list[tuple[int, str]] = []
    for raw_line in parts:
        new_lines.append(
            (position, raw_line.rstrip(b"\r").decode("utf-8", errors="replace"))
        )
        position += len(raw_line) + 1

    try:
        final_size = target.stat().st_size
    except OSError:
        final_size = 0
    return {
        "missing": False,
        "truncated": truncated,
        "file_size": final_size,
        "new_lines": new_lines,
        "stream_offset": new_offset,
        "pending_bytes": next_pending,
        "pending_start_offset": position,
        "stream_anchor": read_log_anchor(target, new_offset),
    }
