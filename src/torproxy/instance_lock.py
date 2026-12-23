"""Small cross-platform lock for ensuring only one TorProxy process runs."""

from __future__ import annotations

import errno
import os
from pathlib import Path
from typing import BinaryIO


class InstanceAlreadyRunningError(RuntimeError):
    """Raised when another process already owns the application lock."""


class ApplicationInstanceLock:
    """Hold an exclusive OS file lock for the lifetime of a context manager.

    The Windows implementation locks the first byte with msvcrt; POSIX uses
    flock. The file is intentionally retained after release so that all
    processes always lock the same stable file.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)
        self._handle: BinaryIO | None = None

    def __enter__(self) -> "ApplicationInstanceLock":
        if self._handle is not None:
            raise RuntimeError("This application lock is already acquired.")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            self._acquire(handle)
        except BaseException:
            handle.close()
            raise

        self._handle = handle
        return self

    def _acquire(self, handle: BinaryIO) -> None:
        if os.name == "nt":
            import msvcrt

            # msvcrt.locking locks a byte range from the current file position.
            # Ensure byte zero exists before attempting the non-blocking lock.
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0, os.SEEK_SET)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise InstanceAlreadyRunningError(
                    f"Another TorProxy process already owns {self.path}."
                ) from exc
            return

        import fcntl

        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK}:
                raise InstanceAlreadyRunningError(
                    f"Another TorProxy process already owns {self.path}."
                ) from exc
            raise

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        handle = self._handle
        self._handle = None
        if handle is None:
            return False

        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0, os.SEEK_SET)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            # Closing the descriptor is the final release guarantee on both
            # platforms, including when an explicit unlock reports an error.
            handle.close()
        return False
