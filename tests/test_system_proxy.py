from __future__ import annotations

import sys

import pytest

import set_proxy
from set_proxy import Handler


class FakeWinReg:
    HKEY_CURRENT_USER = 1
    KEY_READ = 0x20019
    KEY_SET_VALUE = 0x0002
    REG_SZ = 1
    REG_BINARY = 3
    REG_DWORD = 4

    def __init__(self, values):
        self.values = values

    class Key:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False

    def OpenKey(self, *_args):
        return self.Key()

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name]

    def SetValueEx(self, _key, name, _reserved, kind, value):
        self.values[name] = (value, kind)

    def DeleteValue(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


def _fake_windows(monkeypatch, tmp_path):
    values = {
        "ProxyEnable": (0, FakeWinReg.REG_DWORD),
        "ProxyServer": ("previous.example:3128", FakeWinReg.REG_SZ),
        "ProxyOverride": ("localhost;127.*", FakeWinReg.REG_SZ),
        "AutoConfigURL": ("https://proxy.example/pac", FakeWinReg.REG_SZ),
        "AutoDetect": (1, FakeWinReg.REG_DWORD),
        "DefaultConnectionSettings": (b"saved-binary-settings", FakeWinReg.REG_BINARY),
    }
    registry = FakeWinReg(values)
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: tmp_path / "snapshot.json")
    return values


def test_system_proxy_rejects_non_loopback_targets():
    with pytest.raises(ValueError, match="loopback"):
        Handler("0.0.0.0", 8888)
    with pytest.raises(ValueError, match="port"):
        Handler("127.0.0.1", 70000)


def test_windows_proxy_restores_original_values_including_binary(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    original = dict(values)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True
    assert values["ProxyEnable"] == (1, FakeWinReg.REG_DWORD)
    assert values["ProxyServer"] == ("127.0.0.1:8888", FakeWinReg.REG_SZ)

    assert Handler("127.0.0.1", 8888).clear_windows_proxy() is True
    assert values == original
    assert not (tmp_path / "snapshot.json").exists()


def test_windows_proxy_does_not_overwrite_external_changes(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True
    values["ProxyServer"] = ("external.example:8080", FakeWinReg.REG_SZ)
    assert handler.clear_windows_proxy() is False
    assert values["ProxyServer"] == ("external.example:8080", FakeWinReg.REG_SZ)
    assert (tmp_path / "snapshot.json").exists()


def test_windows_apply_is_idempotent_when_snapshot_and_registry_match(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    handler = Handler("127.0.0.1", 8888)

    first = handler.set_windows_proxy_detailed()
    second = handler.set_windows_proxy_detailed()

    assert first["success"] is True
    assert first["reason"] == "applied"
    assert second["success"] is True
    assert second["reason"] == "already_applied"
    assert values["ProxyServer"] == ("127.0.0.1:8888", FakeWinReg.REG_SZ)


def test_windows_apply_recovers_old_torproxy_port_before_applying_new_port(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    original = dict(values)
    snapshot_path = tmp_path / "snapshot.json"

    assert Handler("127.0.0.1", 8888).set_windows_proxy() is True
    result = Handler("127.0.0.1", 9999).set_windows_proxy_detailed()

    assert result["success"] is True
    assert result["reason"] == "applied"
    assert values["ProxyEnable"] == (1, FakeWinReg.REG_DWORD)
    assert values["ProxyServer"] == ("127.0.0.1:9999", FakeWinReg.REG_SZ)
    saved = __import__("json").loads(snapshot_path.read_text(encoding="utf-8"))
    assert saved["applied"]["server"] == "127.0.0.1:9999"
    assert saved["original"]["ProxyEnable"] == {
        "exists": True, "value": original["ProxyEnable"][0], "kind": FakeWinReg.REG_DWORD
    }
    assert saved["original"]["ProxyServer"] == {
        "exists": True, "value": original["ProxyServer"][0], "kind": FakeWinReg.REG_SZ
    }


def test_windows_manual_apply_requests_confirmation_before_overwriting_active_proxy(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    values["ProxyEnable"] = (1, FakeWinReg.REG_DWORD)
    values["ProxyServer"] = ("external.example:8080", FakeWinReg.REG_SZ)
    before = dict(values)

    result = Handler("127.0.0.1", 8888).set_windows_proxy_detailed()

    assert result["success"] is False
    assert result["confirmation_required"] is True
    assert result["reason"] == "active_proxy_conflict"
    assert result["current_proxy"] == "Windows system proxy is enabled at external.example:8080"
    assert result["target_proxy"] == "127.0.0.1:8888"
    assert values == before
    assert not (tmp_path / "snapshot.json").exists()

    # Explicit approval (force=True) overwrites the active value but captures
    # that exact external proxy as the restoration target.
    accepted = Handler("127.0.0.1", 8888).set_windows_proxy_detailed(force=True)
    assert accepted["success"] is True
    assert accepted["managed"] is True
    assert values["ProxyServer"] == ("127.0.0.1:8888", FakeWinReg.REG_SZ)
    restored = Handler("127.0.0.1", 8888).clear_windows_proxy_detailed()
    assert restored["success"] is True
    assert values["ProxyEnable"] == (1, FakeWinReg.REG_DWORD)
    assert values["ProxyServer"] == ("external.example:8080", FakeWinReg.REG_SZ)


def test_windows_auto_force_replaces_active_proxy_without_confirmation(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    values["ProxyEnable"] = (1, FakeWinReg.REG_DWORD)
    values["ProxyServer"] = ("external.example:8080", FakeWinReg.REG_SZ)

    result = Handler("127.0.0.1", 8888).set_windows_proxy_detailed(force=True)

    assert result["success"] is True
    assert result["reason"] == "applied"
    assert result["managed"] is True
    assert values["ProxyServer"] == ("127.0.0.1:8888", FakeWinReg.REG_SZ)
    saved = __import__("json").loads((tmp_path / "snapshot.json").read_text(encoding="utf-8"))
    assert saved["original"]["ProxyServer"]["value"] == "external.example:8080"


def test_windows_manual_apply_with_stale_snapshot_prompts_before_external_overwrite(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    assert Handler("127.0.0.1", 8888).set_windows_proxy() is True
    values["ProxyServer"] = ("external.example:8080", FakeWinReg.REG_SZ)
    before = dict(values)

    result = Handler("127.0.0.1", 9999).set_windows_proxy_detailed()

    assert result["success"] is False
    assert result["confirmation_required"] is True
    assert values == before

    accepted = Handler("127.0.0.1", 9999).set_windows_proxy_detailed(force=True)
    assert accepted["success"] is True
    saved = __import__("json").loads((tmp_path / "snapshot.json").read_text(encoding="utf-8"))
    assert saved["original"]["ProxyServer"]["value"] == "external.example:8080"
    assert Handler("127.0.0.1", 9999).clear_windows_proxy_detailed()["success"] is True
    assert values["ProxyServer"] == ("external.example:8080", FakeWinReg.REG_SZ)




def test_gnome_apply_verifies_all_managed_keys_and_recovers_old_endpoint(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    path = tmp_path / "snapshot.json"
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)

    original = {
        "mode": "'none'",
        "use-same-proxy": "false",
        "http.host": "''",
        "http.port": "0",
        "https.host": "''",
        "https.port": "0",
    }
    current = dict(original)

    def set_value(key, value):
        if isinstance(value, str):
            current[key] = repr(value)
        elif isinstance(value, bool):
            current[key] = str(value).lower()
        else:
            current[key] = str(value)

    monkeypatch.setattr(Handler, "_gsettings_available_values", lambda self: dict(current))
    monkeypatch.setattr(Handler, "_set_gsettings_value", staticmethod(set_value))

    first = Handler("127.0.0.1", 8888).set_linux_proxy_detailed()
    assert first["success"] is True
    assert first["reason"] == "applied"

    second = Handler("127.0.0.1", 9999).set_linux_proxy_detailed()
    assert second["success"] is True
    assert second["reason"] == "applied"
    assert current["http.port"] == "9999"
    assert current["https.port"] == "9999"

    saved = __import__("json").loads(path.read_text(encoding="utf-8"))
    assert saved["applied"]["http.port"] == 9999
    assert saved["original"] == original


def test_gnome_manual_apply_requests_confirmation_before_overwriting_active_proxy(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    path = tmp_path / "snapshot.json"
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)
    original = {
        "mode": "'none'",
        "use-same-proxy": "false",
        "autoconfig-url": "''",
        "http.host": "''",
        "http.port": "0",
        "https.host": "''",
        "https.port": "0",
    }
    current = {
        **original,
        "mode": "'manual'",
        "use-same-proxy": "true",
        "http.host": "'external.example'",
        "http.port": "8080",
    }
    before = dict(current)

    def set_value(key, value):
        if isinstance(value, str):
            current[key] = repr(value)
        elif isinstance(value, bool):
            current[key] = str(value).lower()
        else:
            current[key] = str(value)

    monkeypatch.setattr(Handler, "_gsettings_available_values", lambda self: dict(current))
    monkeypatch.setattr(Handler, "_set_gsettings_value", staticmethod(set_value))

    result = Handler("127.0.0.1", 8888).set_linux_proxy_detailed()
    assert result["success"] is False
    assert result["confirmation_required"] is True
    assert result["reason"] == "active_proxy_conflict"
    assert result["current_proxy"] == "GNOME manual system proxy is active at external.example:8080"
    assert result["target_proxy"] == "127.0.0.1:8888"
    assert current == before
    assert not path.exists()

    accepted = Handler("127.0.0.1", 8888).set_linux_proxy_detailed(force=True)
    assert accepted["success"] is True
    assert accepted["managed"] is True
    assert current["http.host"] == "'127.0.0.1'"
    assert current["http.port"] == "8888"
    restored = Handler("127.0.0.1", 8888).clear_linux_proxy_detailed()
    assert restored["success"] is True
    assert current["mode"] == "'manual'"
    assert current["http.host"] == "'external.example'"
    assert current["http.port"] == "8080"


def test_gnome_auto_proxy_configuration_is_treated_as_active_conflict(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    path = tmp_path / "snapshot.json"
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)
    current = {
        "mode": "'auto'",
        "autoconfig-url": "'https://pac.example/proxy.pac'",
        "use-same-proxy": "false",
        "http.host": "''",
        "http.port": "0",
        "https.host": "''",
        "https.port": "0",
    }
    before = dict(current)
    monkeypatch.setattr(Handler, "_gsettings_available_values", lambda self: dict(current))
    def set_value(key, value):
        if isinstance(value, str):
            current[key] = repr(value)
        elif isinstance(value, bool):
            current[key] = str(value).lower()
        else:
            current[key] = str(value)

    # This is a unit test for GNOME policy decisions; never invoke the real
    # gsettings service or depend on a user's D-Bus desktop session.
    monkeypatch.setattr(Handler, "_set_gsettings_value", staticmethod(set_value))

    result = Handler("127.0.0.1", 8888).set_linux_proxy_detailed()
    assert result["success"] is False
    assert result["confirmation_required"] is True
    assert "automatic proxy configuration is active" in result["current_proxy"]
    assert current == before
    assert not path.exists()

    forced = Handler("127.0.0.1", 8888).set_linux_proxy_detailed(force=True)
    assert forced["success"] is True
    assert current["mode"] == "'manual'"
    saved = __import__("json").loads(path.read_text(encoding="utf-8"))
    assert saved["original"]["mode"] == "'auto'"
    assert saved["original"]["autoconfig-url"] == "'https://pac.example/proxy.pac'"

    restored = Handler("127.0.0.1", 8888).clear_linux_proxy_detailed()
    assert restored["success"] is True
    assert current["mode"] == "'auto'"
    assert current["autoconfig-url"] == "'https://pac.example/proxy.pac'"


def test_gnome_disabled_proxy_is_applied_without_confirmation_even_if_saved_values_differ(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    path = tmp_path / "snapshot.json"
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)
    current = {
        "mode": "'none'",
        "use-same-proxy": "false",
        "http.host": "'external.example'",
        "http.port": "8080",
        "https.host": "'different.example'",
        "https.port": "3128",
    }

    def set_value(key, value):
        if isinstance(value, str):
            current[key] = repr(value)
        elif isinstance(value, bool):
            current[key] = str(value).lower()
        else:
            current[key] = str(value)

    monkeypatch.setattr(Handler, "_gsettings_available_values", lambda self: dict(current))
    monkeypatch.setattr(Handler, "_set_gsettings_value", staticmethod(set_value))

    result = Handler("127.0.0.1", 8888).set_linux_proxy_detailed()
    assert result["success"] is True
    assert result["reason"] == "applied"
    assert current["mode"] == "'manual'"
    assert current["http.host"] == "'127.0.0.1'"
    saved = __import__("json").loads(path.read_text(encoding="utf-8"))
    assert saved["original"]["mode"] == "'none'"
    assert saved["original"]["http.host"] == "'external.example'"


def test_gnome_settings_reader_preserves_dbus_failure_detail(monkeypatch):
    def fail_gsettings(*_args):
        raise RuntimeError("Could not connect to D-Bus session bus")

    monkeypatch.setattr(set_proxy, "_run_gsettings", fail_gsettings)

    with pytest.raises(RuntimeError, match="Could not connect to D-Bus session bus"):
        Handler("127.0.0.1", 8888)._gsettings_available_values()


def test_gnome_apply_returns_actionable_diagnostic_when_settings_cannot_be_read(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    path = tmp_path / "snapshot.json"
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)

    def unavailable(_self):
        raise RuntimeError("GNOME system proxy schema is unavailable")

    monkeypatch.setattr(Handler, "_gsettings_available_values", unavailable)
    result = Handler("127.0.0.1", 8888).set_linux_proxy_detailed()

    assert result["success"] is False
    assert result["reason"] == "inspection_failed"
    assert "GNOME system proxy schema is unavailable" in result["detail"]
    assert not path.exists()


def test_detailed_set_api_returns_platform_diagnostic(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: "Windows")

    result = set_proxy.manage_proxy_detailed("127.0.0.1", 8888, "set")

    assert result["success"] is True
    assert result["reason"] == "applied"
    assert values["ProxyServer"] == ("127.0.0.1:8888", FakeWinReg.REG_SZ)


def test_unsupported_system_proxy_platform_fails_closed(monkeypatch):
    monkeypatch.setattr(set_proxy.platform, "system", lambda: "Darwin")
    assert set_proxy.manage_proxy("127.0.0.1", 8888, "set") is False


def test_windows_restore_preserves_unrelated_external_setting_changes(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True
    values["ProxyOverride"] = ("externally-added.example", FakeWinReg.REG_SZ)
    assert handler.clear_windows_proxy() is True
    assert values["ProxyOverride"] == ("externally-added.example", FakeWinReg.REG_SZ)
    assert values["ProxyEnable"] == (0, FakeWinReg.REG_DWORD)
    assert values["ProxyServer"] == ("previous.example:3128", FakeWinReg.REG_SZ)



def test_windows_restore_accepts_equivalent_per_protocol_proxy_encoding(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    original = dict(values)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True

    # Windows or another settings UI may expand the same endpoint per protocol.
    # This is still entirely TorProxy-owned, so restoring the prior snapshot is safe.
    values["ProxyServer"] = (
        "http=127.0.0.1:8888;https=127.0.0.1:8888",
        FakeWinReg.REG_SZ,
    )
    result = Handler("127.0.0.1", 8888).clear_windows_proxy_detailed()

    assert result["success"] is True
    assert result["reason"] == "restored"
    assert result["proxy_still_points_to_torproxy"] is False
    assert values == original
    assert not (tmp_path / "snapshot.json").exists()


def test_windows_restore_diagnostic_identifies_external_proxy_server_change(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True
    values["ProxyServer"] = ("external.example:8080", FakeWinReg.REG_SZ)

    result = Handler("127.0.0.1", 8888).clear_windows_proxy_detailed()

    assert result["success"] is False
    assert result["reason"] == "external_change"
    assert result["changed_fields"] == ["ProxyServer"]
    assert result["proxy_still_points_to_torproxy"] is False
    assert "ProxyServer" in result["detail"]
    assert values["ProxyServer"] == ("external.example:8080", FakeWinReg.REG_SZ)
    assert (tmp_path / "snapshot.json").exists()


def test_windows_restore_without_snapshot_detects_if_proxy_still_uses_torproxy(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    values["ProxyEnable"] = (1, FakeWinReg.REG_DWORD)
    values["ProxyServer"] = ("127.0.0.1:8888", FakeWinReg.REG_SZ)

    result = Handler("127.0.0.1", 8888).clear_windows_proxy_detailed()

    assert result["success"] is False
    assert result["reason"] == "snapshot_missing"
    assert result["proxy_still_points_to_torproxy"] is True



def test_startup_ownership_is_true_only_when_windows_still_matches_torproxy_snapshot(monkeypatch, tmp_path):
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: "Windows")
    values = _fake_windows(monkeypatch, tmp_path)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True

    owned = set_proxy.inspect_proxy_ownership()
    assert owned["owned"] is True
    assert owned["snapshot_exists"] is True
    assert owned["reason"] == "owned"

    values["ProxyServer"] = ("external.example:8080", FakeWinReg.REG_SZ)
    before = dict(values)
    external = set_proxy.inspect_proxy_ownership()

    assert external["owned"] is False
    assert external["snapshot_exists"] is True
    assert external["reason"] == "external_change"
    assert external["proxy_still_points_to_torproxy"] is False
    assert external["changed_fields"] == ["ProxyServer"]
    assert values == before
    assert (tmp_path / "snapshot.json").exists()


def test_startup_ownership_does_not_infer_proxy_ownership_from_snapshot_existence(monkeypatch, tmp_path):
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: "Windows")
    values = _fake_windows(monkeypatch, tmp_path)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True

    # A previous TorProxy process wrote the snapshot, but Windows is now using
    # a different proxy. Startup must not turn snapshot existence into proxy_set.
    values["ProxyEnable"] = (1, FakeWinReg.REG_DWORD)
    values["ProxyServer"] = ("127.0.0.1:9999", FakeWinReg.REG_SZ)
    before = dict(values)

    ownership = set_proxy.inspect_proxy_ownership()

    assert ownership["owned"] is False
    assert ownership["reason"] == "external_change"
    assert ownership["proxy_still_points_to_torproxy"] is False
    assert values == before


def test_startup_ownership_without_a_snapshot_never_claims_an_external_proxy(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    values["ProxyEnable"] = (1, FakeWinReg.REG_DWORD)
    values["ProxyServer"] = ("external.example:8080", FakeWinReg.REG_SZ)

    ownership = set_proxy.inspect_proxy_ownership()

    assert ownership == {
        "owned": False,
        "snapshot_exists": False,
        "reason": "no_snapshot",
        "detail": "",
        "proxy_still_points_to_torproxy": False,
        "changed_fields": [],
    }
    assert values["ProxyServer"] == ("external.example:8080", FakeWinReg.REG_SZ)


def test_startup_ownership_verifies_gnome_values_without_mutating_them(monkeypatch, tmp_path):
    original = {
        "mode": "'none'",
        "use-same-proxy": "false",
        "http.host": "''",
        "http.port": "0",
        "https.host": "''",
        "https.port": "0",
    }
    applied = {
        "mode": "manual",
        "use-same-proxy": True,
        "http.host": "127.0.0.1",
        "http.port": 8888,
        "https.host": "127.0.0.1",
        "https.port": 8888,
    }
    snapshot = {
        "platform": "Linux",
        "original": original,
        "applied": applied,
    }
    path = tmp_path / "snapshot.json"
    path.write_text(__import__("json").dumps(snapshot), encoding="utf-8")
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: "Linux")

    current = {
        "mode": "'manual'",
        "use-same-proxy": "true",
        "http.host": "'127.0.0.1'",
        "http.port": "8888",
        "https.host": "'127.0.0.1'",
        "https.port": "8888",
    }
    monkeypatch.setattr(
        Handler,
        "_gsettings_available_values",
        lambda self: dict(current),
    )

    ownership = set_proxy.inspect_proxy_ownership()
    assert ownership["owned"] is True
    assert ownership["reason"] == "owned"

    current["use-same-proxy"] = "false"
    current["http.host"] = "'external.example'"
    before = dict(current)
    external = set_proxy.inspect_proxy_ownership()

    assert external["owned"] is False
    assert external["reason"] == "external_change"
    assert set(external["changed_fields"]) == {"use-same-proxy", "http.host"}
    # HTTPS still references the TorProxy listener, so shutdown must keep
    # that fact visible even though ownership as a whole is no longer verified.
    assert external["proxy_still_points_to_torproxy"] is True
    assert current == before
    assert path.exists()



def test_gnome_cleanup_uses_snapshot_port_not_the_current_settings_port(monkeypatch, tmp_path):
    import json

    saved_endpoint = ("127.0.0.1", 8888)
    current_settings_port = 9999
    applied = {
        "mode": "manual",
        "use-same-proxy": True,
        "http.host": saved_endpoint[0],
        "http.port": saved_endpoint[1],
        "https.host": saved_endpoint[0],
        "https.port": saved_endpoint[1],
    }
    original = {
        "mode": "'none'",
        "use-same-proxy": "false",
        "http.host": "''",
        "http.port": "0",
        "https.host": "''",
        "https.port": "0",
    }
    path = tmp_path / "snapshot.json"
    path.write_text(
        json.dumps({"platform": "Linux", "original": original, "applied": applied}),
        encoding="utf-8",
    )
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: "Linux")

    current = {
        "mode": "'manual'",
        "use-same-proxy": "true",
        "http.host": "'127.0.0.1'",
        "http.port": "8888",
        "https.host": "'127.0.0.1'",
        "https.port": "8888",
    }
    monkeypatch.setattr(
        Handler,
        "_gsettings_available_values",
        lambda self: dict(current),
    )
    restored_values = {}

    def set_value(key, value):
        restored_values[key] = value
        current[key] = repr(value) if isinstance(value, str) else str(value).lower() if isinstance(value, bool) else str(value)

    monkeypatch.setattr(Handler, "_set_gsettings_value", staticmethod(set_value))

    # The app is now configured for 9999, but the OS still uses the saved 8888
    # endpoint. Cleanup must compare against 8888 from the snapshot and restore
    # the original values without probing the new application setting.
    result = set_proxy.manage_proxy_detailed(
        "127.0.0.1", current_settings_port, "clear"
    )

    assert result["success"] is True
    assert result["proxy_still_points_to_torproxy"] is False
    assert restored_values.keys() == original.keys()
    assert not path.exists()


def test_gnome_external_change_still_detects_saved_torproxy_endpoint_after_app_port_change(monkeypatch, tmp_path):
    import json

    applied = {
        "mode": "manual",
        "use-same-proxy": True,
        "http.host": "127.0.0.1",
        "http.port": 8888,
        "https.host": "127.0.0.1",
        "https.port": 8888,
    }
    original = {
        "mode": "'none'",
        "use-same-proxy": "false",
        "http.host": "''",
        "http.port": "0",
        "https.host": "''",
        "https.port": "0",
    }
    path = tmp_path / "snapshot.json"
    path.write_text(
        json.dumps({"platform": "Linux", "original": original, "applied": applied}),
        encoding="utf-8",
    )
    monkeypatch.setattr(set_proxy, "_snapshot_path", lambda: path)
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: "Linux")

    # The app's current configured port has changed to 9999. GNOME was partly
    # edited by the user: HTTP now uses an external host, while HTTPS still
    # points at TorProxy's old saved listener on 8888.
    current = {
        "mode": "'manual'",
        "use-same-proxy": "false",
        "http.host": "'external.example'",
        "http.port": "8888",
        "https.host": "'127.0.0.1'",
        "https.port": "8888",
    }
    monkeypatch.setattr(
        Handler,
        "_gsettings_available_values",
        lambda self: dict(current),
    )

    result = Handler("127.0.0.1", 9999).clear_linux_proxy_detailed()

    assert result["success"] is False
    assert result["reason"] == "external_change"
    assert result["proxy_still_points_to_torproxy"] is True
    assert set(result["changed_fields"]) == {"use-same-proxy", "http.host"}
    assert current["https.host"] == "'127.0.0.1'"
    assert current["https.port"] == "8888"
    assert path.exists()



def test_windows_cleanup_uses_snapshot_port_not_the_current_settings_port(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    original = dict(values)
    monkeypatch.setattr(set_proxy, "get_os_name", lambda: "Windows")
    assert Handler("127.0.0.1", 8888).set_windows_proxy() is True
    assert values["ProxyServer"] == ("127.0.0.1:8888", FakeWinReg.REG_SZ)

    # The current TorProxy listener configuration has moved to 9999. The
    # restoration operation must still identify and restore the saved 8888
    # endpoint that TorProxy actually applied to Windows.
    result = set_proxy.manage_proxy_detailed("127.0.0.1", 9999, "clear")

    assert result["success"] is True
    assert result["reason"] == "restored"
    assert values == original
    assert not (tmp_path / "snapshot.json").exists()


def test_gnome_socks_only_endpoint_is_not_mistaken_for_a_torproxy_route():
    handler = Handler("127.0.0.1", 8888)
    current = {
        "mode": "'manual'",
        "use-same-proxy": "false",
        "http.host": "'external.example'",
        "http.port": "8080",
        "https.host": "''",
        "https.port": "0",
        "socks.host": "'127.0.0.1'",
        "socks.port": "8888",
    }

    assert handler._linux_proxy_still_points_to_torproxy(current) is False



def test_windows_restore_ignores_empty_per_protocol_entries(monkeypatch, tmp_path):
    values = _fake_windows(monkeypatch, tmp_path)
    original = dict(values)
    handler = Handler("127.0.0.1", 8888)
    assert handler.set_windows_proxy() is True
    values["ProxyServer"] = (
        "http=127.0.0.1:8888;https=127.0.0.1:8888;ftp=",
        FakeWinReg.REG_SZ,
    )

    result = Handler("127.0.0.1", 9999).clear_windows_proxy_detailed()

    assert result["success"] is True
    assert values == original
