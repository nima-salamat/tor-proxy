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


def test_connection_failure_notifies_instead_of_showing_modal_after_navigation(monkeypatch):
    from ui_.window.proxy_window import ProxyWindow
    import ui_.window.proxy_window as proxy_module

    notifications = []

    class MessageBoxStub:
        @staticmethod
        def warning(*_args, **_kwargs):
            raise AssertionError("A background failure must not interrupt another page.")

        @staticmethod
        def critical(*_args, **_kwargs):
            raise AssertionError("A background failure must not interrupt another page.")

    owner = SimpleNamespace(
        notify_user=lambda *args, **kwargs: notifications.append((args, kwargs)),
        isHidden=lambda: False,
        isMinimized=lambda: False,
    )
    host = SimpleNamespace(_parent=owner, isVisible=lambda: False)
    monkeypatch.setattr(proxy_module, "QMessageBox", MessageBoxStub)

    ProxyWindow._present_connection_failure(
        host,
        "System proxy setting failed",
        "listener port is occupied",
        notification_message="Open Home to review the system proxy error.",
    )

    assert notifications == [
        (
            (
                "System proxy setting failed",
                "Open Home to review the system proxy error.",
            ),
            {"level": "warning"},
        )
    ]


def test_connection_failure_keeps_immediate_dialog_when_home_is_active(monkeypatch):
    from ui_.window.proxy_window import ProxyWindow
    import ui_.window.proxy_window as proxy_module

    shown = []

    class MessageBoxStub:
        @staticmethod
        def warning(*args, **kwargs):
            shown.append(("warning", args, kwargs))

        @staticmethod
        def critical(*args, **kwargs):
            shown.append(("critical", args, kwargs))

    owner = SimpleNamespace(
        notify_user=lambda *_args, **_kwargs: None,
        isHidden=lambda: False,
        isMinimized=lambda: False,
    )
    host = SimpleNamespace(_parent=owner, isVisible=lambda: True)
    monkeypatch.setattr(proxy_module, "QMessageBox", MessageBoxStub)

    ProxyWindow._present_connection_failure(
        host, "Connection preflight", "listener port is occupied"
    )

    assert len(shown) == 1
    assert shown[0][0] == "warning"
    assert shown[0][1][1:] == ("Connection preflight", "listener port is occupied")


def test_connection_failure_feedback_survives_without_an_event_log_widget(caplog):
    from ui_.window.proxy_window import ProxyWindow

    host = SimpleNamespace()
    detail = "Tor executable failed integrity validation"

    with caplog.at_level(logging.ERROR, logger="ui_.window.proxy_window"):
        ProxyWindow._record_connection_failure(
            host, "Connection start failed", detail
        )

    assert "Connection start failed: " + detail in caplog.text
