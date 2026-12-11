from __future__ import annotations

import io
from types import SimpleNamespace

from torproxy.log_limits import (
    COPY_CHUNK_SIZE,
    MIB,
    append_bounded_log_chunk,
    apply_tor_log_limit,
    trim_log_handle,
)
from torproxy.tor_manager import TorManager, TorSettings


def test_trim_open_log_handle_keeps_recent_entries_within_cap(tmp_path):
    path = tmp_path / "tor.log"
    path.write_bytes(b"".join(f"entry-{index:03d}\n".encode() for index in range(30)))

    with path.open("r+b", buffering=0) as handle:
        changed = trim_log_handle(handle, 96)

    data = path.read_bytes()
    assert changed is True
    assert len(data) <= 96
    assert data.endswith(b"entry-029\n")
    assert b"entry-000" not in data


def test_large_log_compaction_never_requests_a_large_read():
    class TrackingBuffer(io.BytesIO):
        def read(self, size=-1):
            assert 0 < size <= COPY_CHUNK_SIZE
            return super().read(size)

        def readline(self, size=-1):
            assert 0 < size <= COPY_CHUNK_SIZE
            return super().readline(size)

    payload = (b"log-line-" + b"x" * 240 + b"\n") * 18000
    handle = TrackingBuffer(payload)

    changed = trim_log_handle(handle, 2 * MIB)

    result = handle.getvalue()
    assert changed is True
    assert len(result) <= 2 * MIB
    assert result.startswith(b"log-line-")
    assert result.endswith(b"x" * 240 + b"\n")


def test_unterminated_oversized_log_line_is_still_trimmed(tmp_path):
    path = tmp_path / "tor.log"
    payload = b"unfinished-line-" + b"x" * (3 * MIB)
    path.write_bytes(payload)

    with path.open("r+b", buffering=0) as handle:
        changed = trim_log_handle(handle, 1 * MIB)

    result = path.read_bytes()
    assert changed is True
    assert len(result) <= MIB
    assert result.endswith(payload[-64:])


def test_append_bounded_log_chunk_compacts_before_exceeding_limit(tmp_path):
    path = tmp_path / "tor.log"
    path.write_bytes(b"".join(f"old-{index}\n".encode() for index in range(8)))

    with path.open("a+b", buffering=0) as handle:
        trimmed, chunk_start = append_bounded_log_chunk(
            handle, b"new-one\nnew-two\nnew-three\n", 64
        )
        handle.seek(0, 2)
        size = handle.tell()

    data = path.read_bytes()
    assert trimmed is True
    assert 0 <= chunk_start <= size <= 64
    assert data.endswith(b"new-three\n")
    assert b"old-0" not in data


def test_tor_manager_log_pump_bounds_subprocess_output(tmp_path):
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "state",
        log_path=tmp_path / "tor.log",
    ))
    manager._log_max_bytes = 128
    manager._bootstrap_log_pending = b"stale previous-session fragment"
    manager._last_log_bootstrap_report = (100, "Done")
    manager.log_path.parent.mkdir(parents=True, exist_ok=True)
    manager._log_handle = manager.log_path.open("a+b", buffering=0)
    stream = io.BytesIO(b"".join(f"[notice] entry-{index:03d}\n".encode() for index in range(20)))

    try:
        manager._pump_log_stream(stream, stream.read)
        data = manager.log_path.read_bytes()
        assert len(data) <= 128
        assert data.endswith(b"[notice] entry-019\n")
        assert b"entry-000" not in data
        assert manager._log_start_offset == 0
        assert manager._bootstrap_log_offset == 0
        assert manager._bootstrap_log_pending == b""
        assert manager._last_log_bootstrap_report == (100, "Done")
    finally:
        if manager._log_handle is not None:
            manager._log_handle.close()
            manager._log_handle = None


def test_tor_log_pump_keeps_draining_when_a_file_write_fails(tmp_path):
    class FailingWriteOnce(io.BytesIO):
        def __init__(self):
            super().__init__()
            self.failed_once = False

        def write(self, data):
            if not self.failed_once:
                self.failed_once = True
                raise OSError("simulated full disk")
            return super().write(data)

    class ChunkStream:
        def __init__(self):
            self.chunks = [b"first chunk\n", b"second chunk\n"]
            self.closed = False

        def read1(self, _size):
            return self.chunks.pop(0) if self.chunks else b""

        def close(self):
            self.closed = True

    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "state",
        log_path=tmp_path / "tor.log",
    ))
    handle = FailingWriteOnce()
    manager._log_handle = handle
    stream = ChunkStream()

    try:
        manager._pump_log_stream(stream, stream.read1)
        assert stream.closed is True
        assert handle.getvalue() == b"second chunk\n"
    finally:
        handle.close()
        manager._log_handle = None


def test_global_cap_continues_after_one_runtime_rejects_the_new_limit(tmp_path):
    logs = tmp_path / "logs"
    main = logs / "tor.log"
    failing = tmp_path / "external-profile" / "custom.log"
    main.parent.mkdir(parents=True, exist_ok=True)
    failing.parent.mkdir(parents=True, exist_ok=True)
    payload = b"".join(f"entry-{index:06d}\n".encode() for index in range(70000))
    main.write_bytes(payload)
    failing.write_bytes(payload)

    class FailingManager:
        log_path = failing

        def set_log_max_bytes(self, _max_bytes):
            raise OSError("profile log is read-only")

    try:
        apply_tor_log_limit(
            1,
            [FailingManager()],
            directories=SimpleNamespace(logs=logs),
        )
    except RuntimeError as exc:
        assert "profile log is read-only" in str(exc)
    else:
        raise AssertionError("A failed manager update should be reported.")

    assert main.stat().st_size <= MIB


def test_global_cap_includes_main_workers_custom_developer_and_custom_manager_paths(tmp_path):
    logs = tmp_path / "logs"
    main = logs / "tor.log"
    worker = logs / "tor-workers" / "instance-2.log"
    custom = logs / "tor-services" / "work" / "tor.log"
    developer = logs / "developer-tor" / "tor.log"
    external_custom = tmp_path / "external-profile" / "custom.log"
    ignored_app_log = logs / "system-tunnel.log"
    paths = (main, worker, custom, developer, external_custom, ignored_app_log)
    large_payload = b"".join(f"[notice] entry-{index:06d}\n".encode() for index in range(70000))
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(large_payload)

    manager = SimpleNamespace(log_path=external_custom)
    inspected, trimmed = apply_tor_log_limit(
        1,
        [manager],
        directories=SimpleNamespace(logs=logs),
    )

    assert inspected == 5
    assert trimmed == 5
    for path in paths[:-1]:
        assert path.stat().st_size <= MIB
    assert ignored_app_log.stat().st_size == len(large_payload)
