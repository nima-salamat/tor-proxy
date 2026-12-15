from __future__ import annotations

import logging
from threading import Lock

from PySide6.QtCore import QRunnable, Slot
from torproxy.errors import BackgroundTaskCancelled, BundleVerificationError, ProxyCheckError

from .utils import QRWorkerSignals

logger = logging.getLogger(__name__)

# Keep Python wrappers and QObject signals alive until each QRunnable exits.
_ACTIVE_WORKERS = set()
_ACTIVE_WORKERS_LOCK = Lock()


class Worker(QRunnable):
    """Run tasks with safe signal delivery and cooperative cancellation."""

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = QRWorkerSignals()
        self._cancel_event = None
        self._signals_enabled = True

    def set_cancel_event(self, event) -> None:
        self._cancel_event = event

    def cancel(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()

    def detach_signals(self) -> None:
        """Prevent callbacks into a page that is being destroyed."""
        self._signals_enabled = False

    def _is_cancelled(self) -> bool:
        return bool(self._cancel_event is not None and self._cancel_event.is_set())

    def _emit(self, name: str, *args) -> bool:
        if not self._signals_enabled:
            return False
        try:
            signal = getattr(self.signals, name, None)
            if signal is None:
                return False
            signal.emit(*args)
            return True
        except RuntimeError:
            # A deleted Qt endpoint is expected during owner/window teardown.
            logger.debug("Skipped %s signal because its Qt endpoint is no longer available.", name)
            return False

    def _emit_cancelled(self, task_name: str, detail: str) -> None:
        logger.info("Background task cancelled (%s): %s", task_name, detail)
        self._emit("cancelled", detail)

    @Slot()
    def run(self):
        with _ACTIVE_WORKERS_LOCK:
            _ACTIVE_WORKERS.add(self)
        task_name = getattr(self.fn, "__qualname__", type(self.fn).__name__)
        try:
            if self._is_cancelled():
                self._emit_cancelled(task_name, "Cancellation was requested before the task started.")
                return
            self._emit("started")
            result = self.fn(*self.args, **self.kwargs)
            if self._is_cancelled():
                self._emit_cancelled(task_name, "Cancellation was requested while the task was running.")
                return
            self._emit("finished", "" if result is None else str(result))
        except BackgroundTaskCancelled as exc:
            self._emit_cancelled(task_name, str(exc))
        except ProxyCheckError as exc:
            if self._is_cancelled() or getattr(exc, "expected_cancellation", False):
                self._emit_cancelled(task_name, str(exc))
                return
            logger.warning("Background proxy verification failed (%s): %s", task_name, exc)
            self._emit("error", f"{type(exc).__name__}: {exc}")
        except BundleVerificationError as exc:
            if self._is_cancelled() or getattr(exc, "expected_cancellation", False):
                self._emit_cancelled(task_name, str(exc))
                return
            logger.warning("Background task failed (%s): %s", task_name, exc)
            self._emit("error", f"{type(exc).__name__}: {exc}")
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            if self._is_cancelled() or getattr(exc, "expected_cancellation", False):
                self._emit_cancelled(task_name, detail)
                return
            logger.exception("Unexpected background task failure (%s).", task_name)
            self._emit("error", detail)
        finally:
            with _ACTIVE_WORKERS_LOCK:
                _ACTIVE_WORKERS.discard(self)
