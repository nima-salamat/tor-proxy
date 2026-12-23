from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from torproxy.instance_lock import ApplicationInstanceLock


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def _try_lock_in_child(path: Path) -> str:
    script = """
import sys
sys.path.insert(0, sys.argv[1])
from torproxy.instance_lock import ApplicationInstanceLock, InstanceAlreadyRunningError
try:
    with ApplicationInstanceLock(sys.argv[2]):
        print("ACQUIRED")
except InstanceAlreadyRunningError:
    print("LOCKED")
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(SRC), str(path)],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    return result.stdout.strip()


def test_application_lock_is_released_when_context_exits(tmp_path):
    path = tmp_path / "state" / "application.lock"

    with ApplicationInstanceLock(path):
        assert path.is_file()

    with ApplicationInstanceLock(path):
        assert path.is_file()


def test_application_lock_excludes_another_process_and_allows_restart(tmp_path):
    path = tmp_path / "application.lock"

    with ApplicationInstanceLock(path):
        assert _try_lock_in_child(path) == "LOCKED"

    assert _try_lock_in_child(path) == "ACQUIRED"


def test_application_lock_reports_reentrant_context_use(tmp_path):
    lock = ApplicationInstanceLock(tmp_path / "application.lock")

    with lock:
        try:
            lock.__enter__()
        except RuntimeError as exc:
            assert "already acquired" in str(exc)
        else:
            raise AssertionError("Re-entering an acquired lock must be rejected.")
