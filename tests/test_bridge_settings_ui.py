from __future__ import annotations

from types import SimpleNamespace

import pytest

from ui_.window import setting_window


def test_bridge_transport_for_records_returns_detected_transport():
    helper = setting_window.SettingWindow._bridge_transport_for_records

    assert helper(["snowflake 192.0.2.3:80 fingerprint=" + "A" * 40]) == "snowflake"
    assert helper(["meek_lite 192.0.2.4:443 fingerprint=" + "B" * 40]) == "meek_lite"
    assert helper([]) == "direct"


def test_bridge_transport_for_records_detects_mixed_manual_records():
    helper = setting_window.SettingWindow._bridge_transport_for_records

    assert helper([
        "obfs4 192.0.2.3:443 " + "A" * 40,
        "webtunnel 192.0.2.4:443 " + "B" * 40 + " url=https://bridge.example/",
    ]) == "mixed"


def test_bridge_status_updates_discard_deleted_qt_wrappers(monkeypatch):
    class DeletedLabel:
        def setProperty(self, *_args):
            raise RuntimeError("Internal C++ object already deleted")

    monkeypatch.setattr(setting_window, "_is_valid_qobject", lambda _widget: True)
    monkeypatch.setattr(setting_window, "set_localized_text", lambda *_args: None)

    fake_window = SimpleNamespace(
        _bridge_status_labels={"stale": DeletedLabel()},
        _bridge_usage_enabled=False,
        _bridge_tor_ready=False,
        _active_bridge_fingerprints=set(),
    )

    setting_window.SettingWindow._update_bridge_card_statuses(fake_window)

    assert fake_window._bridge_status_labels == {}



def test_copy_bridge_record_copies_the_complete_record(monkeypatch):
    copied = []
    monkeypatch.setattr(
        setting_window.QApplication,
        "clipboard",
        lambda: SimpleNamespace(setText=copied.append),
    )

    setting_window.SettingWindow.copy_bridge_record(SimpleNamespace(), "snowflake bridge-record")

    assert copied == ["snowflake bridge-record"]
