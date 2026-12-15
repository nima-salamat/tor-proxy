"""Regression tests for non-disruptive empty-bundle feedback."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace


def _bundle_scan_host(visible: bool, notifications: list):
    from ui_.window.updater_window import UpdaterWindow

    class ListStub:
        def setEnabled(self, _enabled):
            pass

        def clear(self):
            pass

        def addItem(self, _item):
            pass

    class ButtonStub:
        def setEnabled(self, _enabled):
            pass

    host = SimpleNamespace(
        _verified_bundles_cache=[],
        _bundle_scan_in_progress=True,
        _bundle_scan_completed=False,
        _missing_bundle_notified=False,
        btn_refresh_version=ButtonStub(),
        list_tor_versions=ListStub(),
        updates_list=ListStub(),
        parent_=SimpleNamespace(
            notify_user=lambda *args: notifications.append(args)
        ),
        isVisible=lambda: visible,
        _update_install_state=lambda: None,
    )
    host._parse_result = lambda data, expected: UpdaterWindow._parse_result(
        host, data, expected
    )
    return host, UpdaterWindow


def test_empty_bundle_inventory_is_inline_while_updater_is_visible(monkeypatch):
    import ui_.window.updater_window as updater_module

    monkeypatch.setattr(
        updater_module, "CONFIG",
        {"tor_path": None, "verify_tor_signatures": True},
    )
    notifications = []
    host, updater_type = _bundle_scan_host(True, notifications)

    updater_type._on_bundle_scan_finished(host, "[]")

    assert host._verified_bundles_cache == []
    assert host._bundle_scan_completed is True
    assert notifications == []
    assert host._missing_bundle_notified is False


def test_empty_bundle_inventory_notifies_once_if_user_has_left_updater(monkeypatch):
    import ui_.window.updater_window as updater_module

    monkeypatch.setattr(
        updater_module, "CONFIG",
        {"tor_path": None, "verify_tor_signatures": False},
    )
    notifications = []
    host, updater_type = _bundle_scan_host(False, notifications)

    updater_type._on_bundle_scan_finished(host, "[]")
    updater_type._on_bundle_scan_finished(host, "[]")

    assert len(notifications) == 1
    assert notifications[0][0] == "Tor bundle required"
    assert notifications[0][2] == "warning"
    assert host._missing_bundle_notified is True
