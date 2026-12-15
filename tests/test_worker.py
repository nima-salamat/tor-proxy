from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from torproxy.bundle import BundleVerificationError


def test_deleted_signal_endpoint_does_not_create_a_second_worker_error(caplog):
    pytest.importorskip("PySide6")
    from ui_.worker.worker import Worker

    class Signal:
        def __init__(self, *, deleted=False):
            self.value = None
            self.deleted = deleted

        def emit(self, value=None):
            if self.deleted:
                raise RuntimeError("Signal source has been deleted")
            self.value = value

    signals = SimpleNamespace(
        started=Signal(),
        finished=Signal(),
        cancelled=Signal(),
        error=Signal(deleted=True),
    )

    def fail():
        raise BundleVerificationError("The selected release endpoint refused the connection.")

    worker = Worker(fail)
    worker.signals = signals
    with caplog.at_level(logging.DEBUG, logger="ui_.worker.worker"):
        worker.run()

    records = [record for record in caplog.records if record.name == "ui_.worker.worker"]
    assert [record.levelno for record in records] == [logging.WARNING, logging.DEBUG]
    assert all(record.exc_info is None for record in records)
    assert "Signal source has been deleted" not in caplog.text


def test_worker_cancellation_suppresses_late_error_signal():
    pytest.importorskip("PySide6")
    from threading import Event
    from ui_.worker.worker import Worker

    class Signal:
        def __init__(self):
            self.values = []

        def emit(self, value=None):
            self.values.append(value)

    signals = SimpleNamespace(
        started=Signal(), finished=Signal(), cancelled=Signal(), error=Signal()
    )
    cancel_event = Event()

    def fail_after_cancel():
        cancel_event.set()
        raise BundleVerificationError("A network read failed after shutdown began.")

    worker = Worker(fail_after_cancel)
    worker.signals = signals
    worker.set_cancel_event(cancel_event)
    worker.run()

    assert signals.error.values == []
    assert signals.finished.values == []
    assert len(signals.cancelled.values) == 1


def test_expected_bundle_error_logs_without_traceback(caplog):
    pytest.importorskip("PySide6")
    from ui_.worker.worker import Worker

    class Signal:
        def __init__(self):
            self.value = None

        def emit(self, value=None):
            self.value = value

    signals = SimpleNamespace(started=Signal(), finished=Signal(), error=Signal())

    def fail():
        raise BundleVerificationError("Both official Tor distribution endpoints refused the connection.")

    worker = Worker(fail)
    worker.signals = signals
    with caplog.at_level(logging.WARNING, logger="ui_.worker.worker"):
        worker.run()

    records = [r for r in caplog.records if r.name == "ui_.worker.worker"]
    assert len(records) == 1
    assert records[0].levelno == logging.WARNING
    assert records[0].exc_info is None
    assert "Both official Tor distribution endpoints" in records[0].message
    assert signals.error.value.startswith("BundleVerificationError:")
