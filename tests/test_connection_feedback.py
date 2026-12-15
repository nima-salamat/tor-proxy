"""Regression tests for persistent Home connection failure feedback."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import logging
from types import SimpleNamespace


def test_connection_failure_is_logged_after_the_modal_dialog_closes(caplog):
    from ui_.window.proxy_window import ProxyWindow

    class EventLogStub:
        def __init__(self):
            self.entries = []

        def update_log(self, message, level="info"):
            self.entries.append((message, level))

    event_log = EventLogStub()
    host = SimpleNamespace(logs_widget=event_log)
    detail = "127.0.0.1:9050 is already occupied"

    with caplog.at_level(logging.ERROR, logger="ui_.window.proxy_window"):
        ProxyWindow._record_connection_failure(
            host, "Connection preflight failed", detail
        )

    expected = "Connection preflight failed: " + detail
    assert event_log.entries == [(expected, "error")]
    assert expected in caplog.text


def test_connection_failure_feedback_survives_without_an_event_log_widget(caplog):
    from ui_.window.proxy_window import ProxyWindow

    host = SimpleNamespace()
    detail = "Tor executable failed integrity validation"

    with caplog.at_level(logging.ERROR, logger="ui_.window.proxy_window"):
        ProxyWindow._record_connection_failure(
            host, "Connection start failed", detail
        )

    assert "Connection start failed: " + detail in caplog.text
