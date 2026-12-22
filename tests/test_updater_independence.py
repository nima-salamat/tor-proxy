"""Regression tests for independent online and local Tor bundle operations."""

from types import SimpleNamespace


class _Control:
    def __init__(self, text=""):
        self.enabled = True
        self.visible = True
        self.value = text
        self.tooltip = ""

    def setEnabled(self, value):
        self.enabled = bool(value)

    def isEnabled(self):
        return self.enabled

    def setVisible(self, value):
        self.visible = bool(value)

    def hide(self):
        self.visible = False

    def setText(self, value):
        self.value = str(value)

    def text(self):
        return self.value

    def setToolTip(self, value):
        self.tooltip = str(value)

    def isChecked(self):
        return bool(getattr(self, "checked", False))

    def setChecked(self, value):
        self.checked = bool(value)

    def blockSignals(self, _blocked):
        return None


class _Signal:
    def __init__(self):
        self.callback = None

    def connect(self, callback):
        self.callback = callback


class _Worker:
    def __init__(self, target, *args, **kwargs):
        self.target = target
        self.args = args
        self.kwargs = kwargs
        self.signals = SimpleNamespace(finished=_Signal(), error=_Signal(), cancelled=_Signal())
        self.cancel_event = None
        self.detached = False

    def set_cancel_event(self, event):
        self.cancel_event = event

    def cancel(self):
        if self.cancel_event is not None:
            self.cancel_event.set()

    def detach_signals(self):
        self.detached = True


class _ThreadPool:
    def __init__(self):
        self.started = []

    def start(self, worker):
        self.started.append(worker)


class _Progress:
    def __init__(self):
        self.format = "Idle"
        self.minimum = 0
        self.maximum = 100
        self.value = 0

    def isHidden(self):
        return False

    def setRange(self, minimum, maximum):
        self.minimum, self.maximum = minimum, maximum

    def setValue(self, value):
        self.value = value

    def setFormat(self, value):
        self.format = str(value)


class _ReleaseItem:
    def __init__(self, text):
        self.value = text
        self.data_value = None
        self.tooltip = ""

    def setData(self, _role, value):
        self.data_value = value

    def setToolTip(self, value):
        self.tooltip = value


class _ReleaseList:
    def __init__(self):
        self.items = []

    def clear(self):
        self.items.clear()

    def addItem(self, item):
        self.items.append(item)


def _controls():
    return {
        "btn_get_versions": _Control("Refresh"),
        "chk_use_system_proxy": _Control("Use system proxy"),
        "btn_import_bundle": _Control("Import .tar.gz"),
        "btn_refresh_version": _Control("Rescan"),
        "list_tor_versions": _Control(),
        "btn_set_default_version": _Control("Use as default"),
        "btn_delete_version": _Control("Delete"),
        "updates_list": _Control(),
        "search_versions": _Control(),
        "chk_prereleases": _Control(),
        "btn_cancel": _Control("Cancel"),
        "btn_retry": _Control("Retry"),
        "btn_gpg_help": _Control("Get GnuPG"),
    }


def _host(**overrides):
    host = SimpleNamespace(
        _busy=False,
        _local_mutation_busy=False,
        _discovery_busy=False,
        _discovery_worker=None,
        _discovery_cancel_event=None,
        _artifact_check_worker=None,
        _artifact_check_cancel_event=None,
        _application_closing=False,
        _bundle_scan_in_progress=False,
        _bundle_scan_completed=False,
        _bundle_scan_worker=None,
        _operation_route=("keep-this-route", False),
        _available_versions=[],
        _verified_bundles_cache=[],
        thread_pool=_ThreadPool(),
        progress_bar=_Progress(),
        lbl_discovery=_Control("Previous release status"),
        lbl_status=_Control("Unrelated installation status"),
        lbl_progress_details=_Control("Unrelated transfer details"),
        lbl_install_state=_Control(),
        lbl_default=_Control(),
        updates_list=_ReleaseList(),
        _filter_versions=lambda *_args: None,
        _parse_result=lambda data, _expected: data,
        _notify_if_page_inactive=lambda *_args: False,
        _update_install_state=lambda: None,
        **_controls(),
    )
    host.__dict__.update(overrides)
    return host


def _wire_helpers(host, updater_type):
    host._sync_control_states = lambda **kwargs: updater_type._sync_control_states(host, **kwargs)
    host._set_discovery_busy = lambda busy: updater_type._set_discovery_busy(host, busy)


def test_shutdown_cancels_and_detaches_only_remote_bundle_lookups():
    from threading import Event
    from ui_.window.updater_window import UpdaterWindow

    host = _host(
        _discovery_busy=True,
        _bundle_scan_in_progress=True,
    )
    _wire_helpers(host, UpdaterWindow)
    host._discovery_cancel_event = Event()
    host._artifact_check_cancel_event = Event()
    host._discovery_worker = _Worker(lambda: None)
    host._artifact_check_worker = _Worker(lambda: None)
    host._discovery_worker.set_cancel_event(host._discovery_cancel_event)
    host._artifact_check_worker.set_cancel_event(host._artifact_check_cancel_event)
    host._set_busy = lambda busy: setattr(host, "_busy", bool(busy))

    discovery_event = host._discovery_cancel_event
    artifact_event = host._artifact_check_cancel_event
    discovery_worker = host._discovery_worker
    artifact_worker = host._artifact_check_worker

    UpdaterWindow.cancel_background_operations(host)

    assert host._application_closing is True
    assert discovery_event.is_set()
    assert artifact_event.is_set()
    assert discovery_worker.detached and artifact_worker.detached
    assert host._discovery_worker is None
    assert host._artifact_check_worker is None
    assert host._discovery_cancel_event is None
    assert host._artifact_check_cancel_event is None
    assert host._discovery_busy is False
    assert host._busy is False
    assert host._bundle_scan_in_progress is True


def test_shutdown_cancellation_can_be_rolled_back_without_restarting_old_requests():
    from ui_.window.updater_window import UpdaterWindow

    host = SimpleNamespace(_application_closing=True)
    UpdaterWindow.resume_background_operations(host)
    assert host._application_closing is False


def test_release_refresh_only_locks_the_refresh_button(monkeypatch):
    import ui_.window.updater_window as updater_module

    host = _host()
    from ui_.window.updater_window import UpdaterWindow
    _wire_helpers(host, UpdaterWindow)
    host._resolve_network_route = lambda purpose, *, remember=True: (
        ("socks5h://127.0.0.1:9050", False)
        if purpose == "Tor release discovery" and remember is False
        else None
    )
    monkeypatch.setattr(updater_module, "Worker", _Worker)
    monkeypatch.setattr(
        updater_module,
        "set_localized_text",
        lambda label, value: label.setText(value),
    )

    UpdaterWindow.get_available_versions(host)

    assert host._discovery_busy is True
    assert host._busy is False
    assert host._discovery_worker is host.thread_pool.started[0]
    assert host._discovery_worker.cancel_event is host._discovery_cancel_event
    assert host._operation_route == ("keep-this-route", False)
    assert host.btn_get_versions.enabled is False

    # Every installed-bundle action remains available while the online index loads.
    assert host.btn_import_bundle.enabled is True
    assert host.btn_refresh_version.enabled is True
    assert host.list_tor_versions.enabled is True
    assert host.btn_set_default_version.enabled is True
    assert host.btn_delete_version.enabled is True

    # The existing online list remains usable and the transfer progress is untouched.
    assert host.updates_list.enabled is True
    assert host.search_versions.enabled is True
    assert host.chk_prereleases.enabled is True
    assert host.lbl_status.text() == "Unrelated installation status"
    assert host.lbl_progress_details.text() == "Unrelated transfer details"
    assert host.progress_bar.format == "Idle"


def test_local_rescan_can_run_while_release_refresh_is_in_flight(monkeypatch):
    import ui_.window.updater_window as updater_module
    from ui_.window.updater_window import UpdaterWindow

    host = _host(_discovery_busy=True)
    _wire_helpers(host, UpdaterWindow)
    monkeypatch.setattr(updater_module, "Worker", _Worker)
    monkeypatch.setattr(
        updater_module,
        "set_localized_text",
        lambda label, value: label.setText(value),
    )

    UpdaterWindow.refresh_version(host)

    assert host._bundle_scan_in_progress is True
    assert host._bundle_scan_worker is host.thread_pool.started[0]
    assert host.btn_get_versions.enabled is False  # the independent online fetch is still running
    assert host.btn_refresh_version.enabled is False
    assert host.btn_import_bundle.enabled is False
    assert host.list_tor_versions.enabled is False
    assert host.btn_set_default_version.enabled is False
    assert host.btn_delete_version.enabled is False
    assert host.updates_list.enabled is True
    assert host._busy is False


def test_release_refresh_completion_does_not_unlock_an_active_local_scan(monkeypatch):
    import ui_.window.updater_window as updater_module
    from ui_.window.updater_window import UpdaterWindow

    host = _host(
        _discovery_busy=True,
        _bundle_scan_in_progress=True,
        _discovery_worker=object(),
    )
    _wire_helpers(host, UpdaterWindow)
    monkeypatch.setattr(updater_module, "QListWidgetItem", _ReleaseItem)
    monkeypatch.setattr(updater_module, "tor_version_channel", lambda _version: "Stable")
    monkeypatch.setattr(
        updater_module,
        "set_localized_text",
        lambda label, value: label.setText(value),
    )

    UpdaterWindow.set_tor_versions(host, ["16.0"])

    assert host._discovery_busy is False
    assert host._discovery_worker is None
    assert host.btn_get_versions.enabled is True
    assert host._bundle_scan_in_progress is True
    assert host.btn_refresh_version.enabled is False
    assert host.btn_import_bundle.enabled is False
    assert host.list_tor_versions.enabled is False
    assert host.btn_set_default_version.enabled is False
    assert host.btn_delete_version.enabled is False
    assert host.updates_list.items[0].data_value == "16.0"
    assert host.progress_bar.format == "Idle"


def test_release_refresh_failure_preserves_installed_controls_and_other_operation_state(monkeypatch):
    import ui_.window.updater_window as updater_module
    from ui_.window.updater_window import UpdaterWindow

    host = _host(
        _discovery_busy=True,
        _discovery_worker=object(),
        _busy=True,
        _local_mutation_busy=True,
    )
    _wire_helpers(host, UpdaterWindow)
    notifications = []
    host._notify_if_page_inactive = lambda *args: notifications.append(args) or True
    monkeypatch.setattr(
        updater_module,
        "set_localized_text",
        lambda label, value: label.setText(value),
    )

    UpdaterWindow._on_release_discovery_error(host, "network timeout")

    assert host._discovery_busy is False
    assert host._discovery_worker is None
    assert host._busy is True
    assert host._local_mutation_busy is True
    assert host.btn_import_bundle.enabled is False
    assert host.btn_refresh_version.enabled is False
    assert host.list_tor_versions.enabled is False
    assert host.btn_set_default_version.enabled is False
    assert host.btn_delete_version.enabled is False
    assert host.progress_bar.format == "Idle"
    assert host.lbl_status.text() == "Unrelated installation status"
    assert "last available list" in host.lbl_discovery.text().lower()
    assert notifications and notifications[0][0] == "Tor release discovery failed"



def test_release_refresh_passes_system_proxy_fallback(monkeypatch):
    import ui_.window.updater_window as updater_module
    from ui_.window.updater_window import UpdaterWindow

    host = _host()
    _wire_helpers(host, UpdaterWindow)
    host.chk_use_system_proxy.setChecked(True)
    host._resolve_network_route = lambda purpose, *, remember=True: (
        (None, False) if purpose == "Tor release discovery" and remember is False else None
    )
    monkeypatch.setattr(updater_module, "Worker", _Worker)
    monkeypatch.setattr(
        updater_module,
        "set_localized_text",
        lambda label, value: label.setText(value),
    )

    UpdaterWindow.get_available_versions(host)

    worker = host.thread_pool.started[0]
    assert worker.kwargs["proxy_url"] is None
    assert worker.kwargs["allow_direct"] is False
    assert worker.kwargs["use_system_proxy"] is True


def test_disconnected_main_tor_uses_system_proxy_fallback_when_enabled():
    from ui_.window.updater_window import UpdaterWindow

    host = _host()
    host.parent_ = SimpleNamespace(
        proxyWidget=SimpleNamespace(tor=SimpleNamespace(state="STOPPED"))
    )
    host.chk_use_system_proxy.setChecked(True)

    route = UpdaterWindow._resolve_network_route(host, "Tor release discovery", remember=False)

    assert route == (None, False)
    assert host._operation_route == ("keep-this-route", False)


def test_ready_main_tor_always_takes_priority_over_system_proxy_fallback():
    from ui_.window.updater_window import UpdaterWindow

    host = _host()
    host.parent_ = SimpleNamespace(
        proxyWidget=SimpleNamespace(tor=SimpleNamespace(state="READY", socks_port=9050))
    )
    host.chk_use_system_proxy.setChecked(True)

    route = UpdaterWindow._resolve_network_route(host, "Tor release discovery", remember=False)

    assert route == ("socks5h://127.0.0.1:9050", False)
