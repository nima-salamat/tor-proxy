from __future__ import annotations

import hashlib
import json
import os
import re
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from torproxy import system_tunnel
from torproxy.system_tunnel import SystemTunnelError, SystemTunnelManager


class FakeDirectories:
    def __init__(self, root: Path):
        self.data = root / "data"
        self.state = root / "state"
        self.cache = root / "cache"
        self.logs = root / "logs"
        self.config = root / "config"


def _manager(tmp_path: Path) -> SystemTunnelManager:
    return SystemTunnelManager(FakeDirectories(tmp_path))


def test_system_tunnel_config_uses_tcp_tor_socks_and_hijacks_dns(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Linux")
    manager = _manager(tmp_path)
    manager.engine_dir.mkdir(parents=True)
    manager.engine_path.write_bytes(b"pinned test engine")
    tor = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    tor.write_bytes(b"test tor executable")

    config = manager.build_config(9150, tor_executables=[tor])
    assert config["log"] == {"level": "warn", "timestamp": True}
    inbound = config["inbounds"][0]
    outbound = next(item for item in config["outbounds"] if item["tag"] == "tor-socks")
    rules = config["route"]["rules"]

    assert inbound["type"] == "tun"
    assert inbound["auto_route"] is True
    assert inbound["strict_route"] is True
    assert inbound["dns_mode"] == "hijack"
    assert inbound["auto_redirect"] is True
    assert outbound["server"] == "127.0.0.1"
    assert outbound["server_port"] == 9150
    assert outbound["network"] == "tcp"
    assert outbound["inet4_bind_address"] == "127.0.0.1"
    assert config["dns"]["servers"][0] == {
        "type": "fakeip", "tag": "tor-fakeip",
        "inet4_range": "198.18.0.0/15", "inet6_range": "2001:2::/48",
    }
    assert config["dns"]["rules"] == [{"action": "route", "server": "tor-fakeip"}]
    assert config["dns"]["final"] == "tor-doh"
    assert config["dns"]["reverse_mapping"] is True
    assert config["dns"]["servers"][1]["detour"] == "tor-socks"
    assert config["route"]["default_domain_resolver"] == "tor-doh"
    assert rules[0]["outbound"] == "direct"
    expected_names = {manager.engine_path.name.casefold(), tor.name.casefold()}
    assert expected_names.issubset(set(rules[0]["process_name"]))
    assert str(manager.engine_path.resolve()) in rules[1]["process_path"]
    assert str(tor.resolve()) in rules[1]["process_path"]
    assert rules[2] == {"port": 53, "action": "hijack-dns"}
    assert rules[3] == {
        "ip_cidr": ["172.19.0.0/30", "fdfe:dcba:9876::/126"],
        "action": "reject",
        "method": "drop",
    }
    assert rules[4] == {"network": "udp", "action": "reject", "method": "default"}
    assert rules[5] == {"network": "tcp", "action": "route", "outbound": "tor-socks"}
    assert config["route"]["final"] == "block"






def test_host_policy_route_fields_accept_ipv4_and_ipv6_addresses():
    blocked = system_tunnel.HostRules.from_values(["192.0.2.9", "2001:db8::9"])

    routes = [
        system_tunnel._host_rule_route_fields(rule)
        for rule in blocked.rules
    ]

    assert routes == [
        {"ip_cidr": ["192.0.2.9/32"]},
        {"ip_cidr": ["2001:db8::9/128"]},
    ]


def test_system_tunnel_config_applies_saved_host_policy_before_default_tor_route(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Linux")
    manager = _manager(tmp_path)
    manager.engine_dir.mkdir(parents=True)
    manager.engine_path.write_bytes(b"pinned test engine")
    tor = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    tor.write_bytes(b"test tor executable")
    manager.directories.config.mkdir(parents=True)
    (manager.directories.config / "blocked_hosts.json").write_text(
        json.dumps([
            "blocked.example",
            "=exact.blocked.example",
            "*.sub.blocked.example",
            "*-api.blocked.example",
            "192.0.2.9",
            "shared.example",
        ]),
        encoding="utf-8",
    )
    (manager.directories.config / "exclude_hosts.json").write_text(
        json.dumps(["excluded.example", "shared.example"]),
        encoding="utf-8",
    )

    config = manager.build_config(9150, tor_executables=[tor])
    rules = config["route"]["rules"]

    assert rules[0]["outbound"] == "direct"
    assert rules[1]["outbound"] == "direct"
    assert rules[2] == {"port": 53, "action": "hijack-dns"}
    assert rules[3] == {
        "ip_cidr": ["172.19.0.0/30", "fdfe:dcba:9876::/126"],
        "action": "reject",
        "method": "drop",
    }
    assert rules[4] == {"network": "tcp", "action": "sniff"}

    blocked = rules[5:11]
    excluded = rules[11:13]
    assert blocked[0] == {
        "network": "tcp",
        "domain": ["blocked.example"],
        "domain_suffix": [".blocked.example"],
        "action": "reject",
        "method": "default",
    }
    assert blocked[1] == {
        "network": "tcp",
        "domain": ["exact.blocked.example"],
        "action": "reject",
        "method": "default",
    }
    assert blocked[2] == {
        "network": "tcp",
        "domain_suffix": [".sub.blocked.example"],
        "action": "reject",
        "method": "default",
    }
    glob_pattern = blocked[3]["domain_regex"][0]
    assert re.fullmatch(glob_pattern.removeprefix("^").removesuffix("$"), "v2-api.blocked.example")
    assert not re.fullmatch(glob_pattern.removeprefix("^").removesuffix("$"), "deep.v2-api.blocked.example")
    assert blocked[4] == {
        "network": "tcp",
        "ip_cidr": ["192.0.2.9/32"],
        "action": "reject",
        "method": "default",
    }
    assert blocked[5]["domain"] == ["shared.example"]
    assert blocked[5]["action"] == "reject"

    assert excluded[0] == {
        "network": "tcp",
        "domain": ["excluded.example"],
        "domain_suffix": [".excluded.example"],
        "action": "route",
        "outbound": "direct",
    }
    assert excluded[1]["domain"] == ["shared.example"]
    assert excluded[1]["action"] == "route"
    assert excluded[1]["outbound"] == "direct"
    assert rules.index(blocked[5]) < rules.index(excluded[1])
    assert rules[13] == {"network": "udp", "action": "reject", "method": "default"}
    assert rules[14] == {"network": "tcp", "action": "route", "outbound": "tor-socks"}



@pytest.mark.parametrize("bypass_tunnel, expected_rule_count", [(True, 1), (False, 0)])
def test_system_tunnel_config_applies_selected_application_path_bypass(
    tmp_path, monkeypatch, bypass_tunnel, expected_rule_count
):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Linux")
    manager = _manager(tmp_path)
    manager.engine_dir.mkdir(parents=True)
    manager.engine_path.write_bytes(b"pinned test engine")
    tor = tmp_path / "tor"
    tor.write_bytes(b"test tor executable")
    application = tmp_path / "browser"
    application.write_bytes(b"test browser executable")

    from torproxy.app_exclusions import save_app_exclusions
    save_app_exclusions(
        [{
            "path": str(application.resolve()),
            "bypass_proxy": True,
            "bypass_tunnel": bypass_tunnel,
        }],
        manager.directories.config,
    )

    config = manager.build_config(9150, tor_executables=[tor])
    rules = config["route"]["rules"]
    expected = (
        [{
            "process_path": [str(application.resolve())],
            "action": "route",
            "outbound": "direct",
        }]
        if bypass_tunnel else []
    )
    assert rules[2:2 + expected_rule_count] == expected
    assert rules[2 + expected_rule_count] == {"port": 53, "action": "hijack-dns"}
    assert rules[3 + expected_rule_count]["action"] == "reject"
    assert rules[-1] == {"network": "tcp", "action": "route", "outbound": "tor-socks"}


def test_privileged_helper_uses_the_same_saved_host_policy_fragment_as_tun_builder(tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "blocked_hosts.json").write_text(
        json.dumps(["blocked.example", "=exact.example", "*.suffix.example", "*-api.glob.example", "192.0.2.10"]),
        encoding="utf-8",
    )
    (config_dir / "exclude_hosts.json").write_text(
        json.dumps(["excluded.example", "shared.example"]),
        encoding="utf-8",
    )

    rules, sniff_required = system_tunnel._build_host_policy_route_rules(config_dir)

    assert sniff_required is True
    assert rules[0] == {
        "network": "tcp",
        "domain": ["blocked.example"],
        "domain_suffix": [".blocked.example"],
        "action": "reject",
        "method": "default",
    }
    assert rules[1] == {
        "network": "tcp",
        "domain": ["exact.example"],
        "action": "reject",
        "method": "default",
    }
    assert rules[2] == {
        "network": "tcp",
        "domain_suffix": [".suffix.example"],
        "action": "reject",
        "method": "default",
    }
    assert rules[3]["domain_regex"] == [r"^[^.]*-api\.glob\.example$"]
    assert rules[4] == {
        "network": "tcp",
        "ip_cidr": ["192.0.2.10/32"],
        "action": "reject",
        "method": "default",
    }
    assert rules[5]["action"] == "route"
    assert rules[5]["outbound"] == "direct"
    assert rules[6]["domain"] == ["shared.example"]
    assert rules[6]["outbound"] == "direct"


def test_next_tunnel_config_build_uses_edited_host_policy_files(tmp_path):
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    blocked_path = config_dir / "blocked_hosts.json"
    excluded_path = config_dir / "exclude_hosts.json"
    blocked_path.write_text(json.dumps(["first-blocked.example"]), encoding="utf-8")
    excluded_path.write_text(json.dumps(["first-direct.example"]), encoding="utf-8")

    first_rules, first_sniff = system_tunnel._build_host_policy_route_rules(config_dir)
    assert first_sniff is True
    assert first_rules[0]["domain"] == ["first-blocked.example"]
    assert first_rules[1]["domain"] == ["first-direct.example"]
    assert first_rules[1]["outbound"] == "direct"

    blocked_path.write_text(json.dumps(["second-blocked.example"]), encoding="utf-8")
    excluded_path.write_text(json.dumps(["second-direct.example"]), encoding="utf-8")
    next_rules, next_sniff = system_tunnel._build_host_policy_route_rules(config_dir)

    assert next_sniff is True
    assert next_rules[0]["domain"] == ["second-blocked.example"]
    assert next_rules[0]["action"] == "reject"
    assert next_rules[1]["domain"] == ["second-direct.example"]
    assert next_rules[1]["outbound"] == "direct"
    assert all("first-" not in str(rule) for rule in next_rules)


def test_system_tunnel_fails_closed_when_saved_host_policy_is_invalid(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Linux")
    manager = _manager(tmp_path)
    manager.engine_dir.mkdir(parents=True)
    manager.engine_path.write_bytes(b"pinned test engine")
    tor = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    tor.write_bytes(b"test tor executable")
    manager.directories.config.mkdir(parents=True)
    (manager.directories.config / "blocked_hosts.json").write_text(
        json.dumps(["https://blocked.example/path"]),
        encoding="utf-8",
    )

    with pytest.raises(SystemTunnelError, match="blocked_hosts.json"):
        manager.build_config(9150, tor_executables=[tor])

def test_tor_socks_dialer_binds_to_loopback_even_with_default_interface_detection(tmp_path):
    manager = _manager(tmp_path)
    tor = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    tor.write_bytes(b"tor")
    config = manager.build_config(9150, tor_executables=[tor])

    assert config["route"]["auto_detect_interface"] is True
    outbound = next(item for item in config["outbounds"] if item["tag"] == "tor-socks")
    assert outbound["server"] == "127.0.0.1"
    assert outbound["inet4_bind_address"] == "127.0.0.1"


def test_windows_and_linux_helpers_share_one_complete_argument_builder(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(SystemTunnelManager, "engine_sha256", property(lambda _self: "a" * 64))
    args = manager._helper_action_arguments("start", tmp_path / "helper.json")
    mapping = {}
    index = 1  # args[0] is the helper action ("start" or "stop").
    while index < len(args):
        flag = args[index]
        if flag == "--unverified-release":
            mapping[flag] = True
            index += 1
        else:
            mapping[flag] = args[index + 1]
            index += 2
    assert mapping["--version"] == manager.version
    assert mapping["--policy-dir"] == str(manager.directories.config)
    assert mapping["--config-root"] == str(manager.directories.config)
    assert mapping["--data-root"] == str(manager.directories.data)
    assert mapping["--state-root"] == str(manager.directories.state)
    assert mapping["--logs-root"] == str(manager.directories.logs)
    assert mapping["--user-home"] == str(Path.home())
    assert "--user-uid" in mapping
    assert mapping["--source-url"] == manager.platform_asset["url"]
    assert mapping["--archive-type"] == manager.platform_asset["archive"]
    assert "--release-sha256" in mapping
    assert "--archive-sha256" in mapping
    assert "--result" in mapping


def test_socks5_connect_probe_sends_protocol_bytes_and_completes_connect(monkeypatch):
    class FakeSocket:
        def __init__(self):
            self.responses = bytearray(bytes((5, 0, 5, 0, 0, 1, 1, 1, 1, 1, 1, 187)))
            self.sent = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def settimeout(self, _timeout):
            pass

        def sendall(self, payload):
            self.sent.append(payload)

        def recv(self, size):
            result = bytes(self.responses[:size])
            del self.responses[:size]
            return result

    fake = FakeSocket()
    monkeypatch.setattr(
        system_tunnel.socket,
        "create_connection",
        lambda _address, timeout=None: fake,
    )

    SystemTunnelManager._socks5_connect_probe(9150, "1.1.1.1", 443)

    assert fake.sent == [
        bytes((5, 1, 0)),
        bytes((5, 1, 0, 1, 1, 1, 1, 1, 1, 187)),
    ]


def test_windows_start_uses_one_gvisor_attempt_without_network_probes_or_restarts(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Windows")
    manager = _manager(tmp_path)
    monkeypatch.setattr(manager, "is_installed", lambda: True)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    config_writes = []
    monkeypatch.setattr(manager, "_write_and_check_config", lambda *args, **kwargs: config_writes.append((args, kwargs)))
    helper_actions = []
    monkeypatch.setattr(
        manager, "_invoke_helper",
        lambda action: helper_actions.append(action) or {"ok": True, "active": True},
    )
    monkeypatch.setattr(manager, "_socks5_connect_probe",
                        lambda *_args, **_kwargs: pytest.fail("Start must not run remote network probes"))
    monkeypatch.setattr(manager, "_verify_tunnel_tcp_tls",
                        lambda *_args, **_kwargs: pytest.fail("Start must not probe TUN traffic"))
    monkeypatch.setattr(manager, "stop",
                        lambda: pytest.fail("Start must not stop/restart the tunnel automatically"))

    result = manager.start(9150, tor_executables=[tmp_path / "tor.exe"])

    assert len(config_writes) == 1
    assert config_writes[0][0] == (9150, [tmp_path / "tor.exe"])
    assert config_writes[0][1] == {}
    assert helper_actions == ["start"]
    assert "Test traffic" in result


def test_system_tunnel_115_uses_native_stack_without_legacy_stack_option(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Windows")
    manager = _manager(tmp_path)
    manager.version = "1.15.0"
    tor = tmp_path / "tor.exe"
    tor.write_bytes(b"test tor")
    manager.engine_dir.mkdir(parents=True, exist_ok=True)
    manager.engine_path.write_bytes(b"test sing-box")

    config = manager.build_config(9150, tor_executables=[tor])

    assert "stack" not in config["inbounds"][0]


def test_socks5_connect_probe_can_verify_tls_before_tun_start(monkeypatch):
    class FakeSocket:
        def __init__(self):
            self.responses = bytearray(bytes((5, 0, 5, 0, 0, 1, 1, 1, 1, 1, 1, 187)))
            self.sent = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def settimeout(self, _timeout):
            pass

        def sendall(self, payload):
            self.sent.append(payload)

        def recv(self, size):
            result = bytes(self.responses[:size])
            del self.responses[:size]
            return result

    class FakeTLS:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def getpeercert(self):
            return {"subject": ((("commonName", "cloudflare-dns.com"),),)}

    class FakeSSLContext:
        def wrap_socket(self, _sock, *, server_hostname):
            assert server_hostname == "cloudflare-dns.com"
            return FakeTLS()

    fake = FakeSocket()
    monkeypatch.setattr(system_tunnel.socket, "create_connection", lambda *_args, **_kwargs: fake)
    monkeypatch.setattr(system_tunnel.ssl, "create_default_context", lambda: FakeSSLContext())

    SystemTunnelManager._socks5_connect_probe(
        9150, "1.1.1.1", 443, server_name="cloudflare-dns.com"
    )


def test_system_tunnel_start_does_not_gate_startup_on_network_connectivity(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(manager, "is_installed", lambda: True)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)
    config_writes = []
    monkeypatch.setattr(manager, "_write_and_check_config", lambda *args, **kwargs: config_writes.append((args, kwargs)))
    helper_actions = []
    monkeypatch.setattr(
        manager, "_invoke_helper",
        lambda action: helper_actions.append(action) or {"ok": True, "active": True},
    )
    monkeypatch.setattr(manager, "_socks5_connect_probe",
                        lambda *_args, **_kwargs: pytest.fail("Network testing belongs to test_connection"))
    monkeypatch.setattr(manager, "_verify_tunnel_tcp_tls",
                        lambda *_args, **_kwargs: pytest.fail("Network testing belongs to test_connection"))
    monkeypatch.setattr(manager, "stop",
                        lambda: pytest.fail("A failed external probe must not roll back a created TUN"))

    result = manager.start(9150, tor_executables=[tmp_path / "tor"])

    assert config_writes
    assert helper_actions == ["start"]
    assert "TUN interface are active" in result


def test_test_connection_runs_remote_checks_without_starting_or_stopping_helper(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(manager, "status", lambda: {"active": True, "verified": True, "detail": "active"})
    socks_calls = []
    tun_calls = []
    monkeypatch.setattr(manager, "_socks5_connect_probe", lambda *args, **kwargs: socks_calls.append((args, kwargs)))
    monkeypatch.setattr(manager, "_verify_tunnel_tcp_tls", lambda *args, **kwargs: tun_calls.append((args, kwargs)))
    monkeypatch.setattr(manager, "_invoke_helper",
                        lambda *_args, **_kwargs: pytest.fail("Traffic tests must not request elevation"))

    result = manager.test_connection(9150, timeout=3.0)

    assert "Tunnel traffic verified" in result
    assert len(socks_calls) == 1
    assert socks_calls[0][0] == (9150, "1.1.1.1", 443)
    assert socks_calls[0][1]["server_name"] == "cloudflare-dns.com"
    assert socks_calls[0][1]["timeout"] == 3.0
    assert tun_calls == [((("1.1.1.1", "cloudflare-dns.com"),), {"timeout": 3.0})]


def test_test_connection_refuses_to_probe_when_tunnel_is_not_active(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(manager, "status", lambda: {"active": False, "verified": True, "detail": "stopped"})
    monkeypatch.setattr(manager, "_socks5_connect_probe",
                        lambda *_args, **_kwargs: pytest.fail("A stopped tunnel must not be probed"))

    with pytest.raises(SystemTunnelError, match="stopped"):
        manager.test_connection(9150)


def test_windows_tun_config_is_ipv4_only_and_uses_gvisor_stack(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Windows")
    manager = _manager(tmp_path)
    manager.engine_dir.mkdir(parents=True, exist_ok=True)
    manager.engine_path.write_bytes(b"engine")
    tor = tmp_path / "tor.exe"
    tor.write_bytes(b"tor")

    config = manager.build_config(9150, tor_executables=[tor])
    inbound = config["inbounds"][0]

    assert inbound["stack"] == "gvisor"
    assert "auto_redirect" not in inbound
    assert inbound["address"] == ["172.19.0.1/30"]
    assert inbound["dns_address"] == ["172.19.0.2"]
    assert config["dns"]["servers"][0] == {
        "type": "fakeip", "tag": "tor-fakeip", "inet4_range": "198.18.0.0/15"
    }
    assert config["dns"]["reverse_mapping"] is True
    assert config["route"]["default_domain_resolver"] == "tor-doh"
    assert config["route"]["rules"][2] == {"port": 53, "action": "hijack-dns"}
    assert config["route"]["rules"][3] == {
        "ip_cidr": ["172.19.0.0/30"],
        "action": "reject",
        "method": "drop",
    }
    assert config["route"]["rules"][5] == {
        "network": "tcp", "action": "route", "outbound": "tor-socks"
    }
    assert config["route"]["final"] == "block"
    system_config = manager.build_config(9150, tor_executables=[tor], tun_stack="system")
    assert system_config["inbounds"][0]["stack"] == "system"
    assert system_config["inbounds"][0]["address"] == ["172.19.0.1/30"]


def test_tunnel_engine_download_refuses_an_unspecified_network_route(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(manager, "is_running", lambda: False)

    def reject_route(*_args, **_kwargs):
        raise system_tunnel.NetworkRouteError("No explicit route was selected.")

    monkeypatch.setattr(system_tunnel, "create_session", reject_route)
    with pytest.raises(SystemTunnelError, match="safe sing-box download route"):
        manager.install_engine("1.14.4")


def test_latest_tunnel_release_check_refuses_an_unspecified_network_route(monkeypatch):
    def reject_route(*_args, **_kwargs):
        raise system_tunnel.NetworkRouteError("No explicit route was selected.")

    monkeypatch.setattr(system_tunnel, "create_session", reject_route)
    with pytest.raises(SystemTunnelError, match="safe release-check route"):
        SystemTunnelManager.check_latest_release()


def test_supported_sing_box_versions_have_pinned_platform_assets(tmp_path):
    manager = _manager(tmp_path)

    assert manager.supported_versions() == ("1.14.4", "1.14.3", "1.14.2")
    for version in manager.supported_versions():
        manager.select_version(version)
        asset = manager.platform_asset
        assert f"/v{version}/" in asset["url"]
        assert len(asset["sha256"]) == 64
        assert asset["archive"] in {"zip", "tar.gz"}
        assert asset["executable"] in {"sing-box.exe", "sing-box"}


def test_packaged_sing_box_is_imported_and_verified_on_first_install_check(tmp_path, monkeypatch):
    from types import SimpleNamespace

    manager_root = tmp_path / "portable"
    app = manager_root / ("TorProxy.exe" if os.name == "nt" else "TorProxy")
    app.parent.mkdir(parents=True)
    app.write_bytes(b"frozen app")
    packaged_dir = app.parent / "bundles" / "sing-box"
    packaged_dir.mkdir(parents=True)
    executable = "sing-box.exe" if os.name == "nt" else "sing-box"
    archive_path = packaged_dir / (
        f"sing-box-{system_tunnel.SING_BOX_LATEST_VERSION}-"
        f"{system_tunnel.platform.system().lower()}.archive"
    )
    payload = b"test sing-box executable"
    with zipfile.ZipFile(archive_path, "w") as bundle:
        bundle.writestr(f"sing-box-release/{executable}", payload)
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    asset = {
        "url": "https://github.com/SagerNet/sing-box/releases/download/v1.14.4/test.archive",
        "sha256": digest,
        "archive": "zip",
        "executable": executable,
    }
    monkeypatch.setattr(
        SystemTunnelManager,
        "platform_asset",
        property(lambda _self: asset),
    )
    monkeypatch.setattr(system_tunnel.sys, "frozen", True, raising=False)
    monkeypatch.setattr(system_tunnel.sys, "executable", str(app))

    def fake_run(*_args, **_kwargs):
        return SimpleNamespace(
            returncode=0,
            stdout=f"sing-box version {system_tunnel.SING_BOX_LATEST_VERSION}",
        )

    monkeypatch.setattr(system_tunnel.subprocess, "run", fake_run)
    manager = _manager(tmp_path / "user-data")

    assert manager.is_installed() is True
    assert manager.installed_version == system_tunnel.SING_BOX_LATEST_VERSION
    assert manager.engine_path.read_bytes() == payload
    assert manager.install_manifest.is_file()
    manifest = json.loads(manager.install_manifest.read_text(encoding="utf-8"))
    assert manifest["verification_method"] == "torproxy-pinned-sha256"
    assert manifest["archive_sha256"] == digest


def test_upstream_release_can_be_selected_only_with_explicit_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Windows")
    monkeypatch.setattr(system_tunnel.platform, "machine", lambda: "AMD64")
    manager = _manager(tmp_path)
    asset = {
        "url": "https://github.com/SagerNet/sing-box/releases/download/v1.15.0/sing-box-1.15.0-windows-amd64.zip",
        "filename": "sing-box-1.15.0-windows-amd64.zip",
        "archive": "zip",
        "size": 32 * 1024 * 1024,
        "sha256": "a" * 64,
    }

    with pytest.raises(SystemTunnelError, match="explicitly accept"):
        manager.select_version("1.15.0", release_asset=asset)

    manager.select_version("1.15.0", release_asset=asset, allow_unpinned=True)

    assert manager.version == "1.15.0"
    assert manager.platform_asset["url"] == asset["url"]
    assert manager.platform_asset["sha256"] == "a" * 64


def test_upstream_release_asset_rejects_non_github_download_hosts(tmp_path, monkeypatch):
    monkeypatch.setattr(system_tunnel.platform, "system", lambda: "Windows")
    monkeypatch.setattr(system_tunnel.platform, "machine", lambda: "AMD64")
    manager = _manager(tmp_path)
    asset = {
        "url": "https://example.invalid/sing-box-1.15.0-windows-amd64.zip",
        "filename": "sing-box-1.15.0-windows-amd64.zip",
        "archive": "zip",
        "size": 1024,
        "sha256": "a" * 64,
    }

    with pytest.raises(SystemTunnelError, match="exact official SagerNet GitHub"):
        manager.select_version("1.15.0", release_asset=asset, allow_unpinned=True)


def test_version_selection_uses_a_version_specific_archive_and_rejects_unpinned_versions(tmp_path):
    manager = _manager(tmp_path)
    latest_archive = manager.archive_path

    manager.select_version("1.14.3")

    assert manager.archive_path != latest_archive
    assert "1.14.3" in manager.archive_path.name
    with pytest.raises(SystemTunnelError, match="not been pinned"):
        manager.select_version("1.14.1")


def test_active_tunnel_cannot_change_engine_version(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.select_version("1.14.4")
    monkeypatch.setattr(manager, "is_running", lambda: True)

    with pytest.raises(SystemTunnelError, match="Stop the active"):
        manager.select_version("1.14.3")


def test_system_tunnel_config_requires_a_valid_tor_executable(tmp_path):
    manager = _manager(tmp_path)
    with pytest.raises(SystemTunnelError, match="Tor executable"):
        manager.build_config(9150, tor_executables=[])


@pytest.mark.parametrize("member", ["../sing-box", "/sing-box", "folder/../../sing-box", r"..\\sing-box.exe"])
def test_system_tunnel_rejects_unsafe_archive_paths(member):
    with pytest.raises(SystemTunnelError, match="unsafe"):
        SystemTunnelManager._safe_archive_member(member)


def test_windows_archive_extracts_only_allowlisted_regular_runtime_files(tmp_path):
    archive = tmp_path / "sing-box.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("sing-box-1.14.4-windows-amd64/sing-box.exe", b"engine")
        bundle.writestr("sing-box-1.14.4-windows-amd64/libcronet.dll", b"runtime")
        bundle.writestr("sing-box-1.14.4-windows-amd64/wintun.dll", b"wintun runtime")
        bundle.writestr("sing-box-1.14.4-windows-amd64/LICENSE", b"GPL text")
        bundle.writestr("sing-box-1.14.4-windows-amd64/unexpected.txt", b"ignore")
    destination = tmp_path / "engine"
    destination.mkdir()

    hashes = SystemTunnelManager._extract_zip_runtime(archive, destination, "sing-box.exe")

    assert set(hashes) == {"sing-box.exe", "libcronet.dll", "wintun.dll", "LICENSE"}
    assert (destination / "sing-box.exe").read_bytes() == b"engine"
    assert (destination / "wintun.dll").read_bytes() == b"wintun runtime"
    assert not (destination / "unexpected.txt").exists()


def test_archive_engine_checksum_is_derived_from_verified_member(tmp_path):
    archive = tmp_path / "sing-box.zip"
    payload = b"pinned executable payload"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("sing-box-1.14.4-windows-amd64/sing-box.exe", payload)

    digest = SystemTunnelManager._archive_executable_sha256(archive, "zip", "sing-box.exe")

    assert digest == hashlib.sha256(payload).hexdigest()


def test_system_tunnel_install_state_checks_both_archive_and_executable_hashes(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.engine_dir.mkdir(parents=True)
    manager.engine_path.write_bytes(b"engine")
    manager.archive_path.parent.mkdir(parents=True, exist_ok=True)
    manager.archive_path.write_bytes(b"archive")
    engine_hash = hashlib.sha256(b"engine").hexdigest()
    archive_hash = manager.platform_asset["sha256"]
    manager.install_manifest.write_text(
        json.dumps({
            "version": system_tunnel.SING_BOX_VERSION,
            "archive_sha256": archive_hash,
            "files": {manager.engine_path.name: engine_hash},
        }),
        encoding="utf-8",
    )
    real_hash = system_tunnel._sha256

    def fake_hash(path):
        if Path(path) == manager.archive_path:
            return archive_hash
        return real_hash(Path(path))

    monkeypatch.setattr(system_tunnel, "_sha256", fake_hash)
    assert manager.is_installed() is True
    assert manager.engine_sha256 == engine_hash

    manager.engine_path.write_bytes(b"modified engine")
    assert manager.is_installed() is False


def test_tunnel_stop_clears_only_a_dead_stale_pid_record(tmp_path, monkeypatch):
    state_path = tmp_path / "tunnel-state.json"
    state_path.write_text(json.dumps({"pid": 2_000_000_000}), encoding="utf-8")
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: False)

    result = system_tunnel._helper_stop(state_path, "torproxy-tun")

    assert result["active"] is False
    assert not state_path.exists()


def test_tunnel_stop_refuses_to_take_over_a_live_unmatched_pid(tmp_path, monkeypatch):
    state_path = tmp_path / "tunnel-state.json"
    state_path.write_text(json.dumps({"pid": 321}), encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: True)

    with pytest.raises(SystemTunnelError, match="refus"):
        system_tunnel._helper_stop(state_path, "torproxy-tun")
    assert state_path.exists()


def test_pinned_archive_hashes_all_runtime_files_not_only_the_executable(tmp_path):
    archive = tmp_path / "sing-box.zip"
    payloads = {
        "sing-box-1.14.4-windows-amd64/sing-box.exe": b"engine",
        "sing-box-1.14.4-windows-amd64/libcronet.dll": b"runtime",
        "sing-box-1.14.4-windows-amd64/wintun.dll": b"wintun",
        "sing-box-1.14.4-windows-amd64/LICENSE": b"license",
    }
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, data in payloads.items():
            bundle.writestr(name, data)
    hashes = SystemTunnelManager._archive_runtime_file_hashes(archive, "zip", "sing-box.exe")
    assert set(hashes) == {"sing-box.exe", "libcronet.dll", "wintun.dll", "LICENSE"}
    assert hashes["wintun.dll"] == hashlib.sha256(b"wintun").hexdigest()


def test_install_state_rejects_extra_runtime_files_next_to_elevated_engine(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.engine_dir.mkdir(parents=True)
    manager.engine_path.write_bytes(b"engine")
    manager.archive_path.write_bytes(b"archive")
    engine_hash = hashlib.sha256(b"engine").hexdigest()
    archive_hash = manager.platform_asset["sha256"]
    manager.install_manifest.write_text(
        json.dumps({
            "version": system_tunnel.SING_BOX_VERSION,
            "archive_sha256": archive_hash,
            "files": {manager.engine_path.name: engine_hash},
        }),
        encoding="utf-8",
    )
    real_hash = system_tunnel._sha256
    def fake_hash(path):
        if Path(path) == manager.archive_path:
            return archive_hash
        return real_hash(Path(path))
    monkeypatch.setattr(system_tunnel, "_sha256", fake_hash)
    assert manager.is_installed() is True
    (manager.engine_dir / "unexpected.dll").write_bytes(b"untrusted side-load")
    assert manager.is_installed() is False


def test_status_flags_an_untracked_tun_interface_as_unverified(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: True)

    status = manager.status()

    assert status["active"] is False
    assert status["verified"] is False
    assert "untracked" in status["detail"]


def test_status_marks_a_dead_sing_box_pid_record_as_recoverable(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.process_state_path.parent.mkdir(parents=True)
    manager.process_state_path.write_text(json.dumps({"pid": 321}), encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: False)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    status = manager.status()

    assert status["active"] is False
    assert status["verified"] is True
    assert "safely remove it" in status["detail"]


def test_status_allows_reaping_only_the_verified_sing_box_process_without_tun(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.process_state_path.parent.mkdir(parents=True)
    manager.process_state_path.write_text(json.dumps({"pid": 321}), encoding="utf-8")

    class FakeProcess:
        pid = 321

    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: FakeProcess())
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    status = manager.status()

    assert status["active"] is False
    assert status["verified"] is True
    assert status["pid"] == 321
    assert "reaped by exact PID/image/config identity" in status["detail"]


def test_status_refuses_to_reap_a_live_unmatched_sing_box_pid(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.process_state_path.parent.mkdir(parents=True)
    manager.process_state_path.write_text(json.dumps({"pid": 321}), encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: True)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    status = manager.status()

    assert status["active"] is False
    assert status["verified"] is False
    assert "refusing to terminate it" in status["detail"]


def test_stop_refuses_to_claim_success_when_an_untracked_tun_interface_remains(tmp_path, monkeypatch):
    state_path = tmp_path / "tunnel-state.json"
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: True)

    with pytest.raises(SystemTunnelError, match="verified sing-box process record"):
        system_tunnel._helper_stop(state_path, "torproxy-tun")


def test_stop_refuses_to_clear_a_stale_process_record_when_tun_adapter_remains(tmp_path, monkeypatch):
    state_path = tmp_path / "tunnel-state.json"
    state_path.write_text(json.dumps({"pid": 2_000_000_000}), encoding="utf-8")
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: False)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: True)

    with pytest.raises(
        SystemTunnelError,
        match="adapter remains|Automatic orphan-adapter recovery is supported only",
    ):
        # A PID-only record does not contain enough process/adapter identity
        # to authorize Windows device removal. The helper must fail closed.
        system_tunnel._helper_stop(state_path, "torproxy-tun")
    assert state_path.exists()



def test_cleanup_previous_session_stops_only_when_a_state_record_exists(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    calls = []
    monkeypatch.setattr(
        manager, "status",
        lambda: {"active": False, "verified": True, "detail": "A stale sing-box PID record was found."},
    )
    monkeypatch.setattr(manager, "stop", lambda: calls.append("stop") or "Stale tunnel state removed.")
    manager.process_state_path.parent.mkdir(parents=True)
    manager.process_state_path.write_text(json.dumps({"pid": 321}), encoding="utf-8")

    result = manager.cleanup_previous_session()

    assert result == "Stale tunnel state removed."
    assert calls == ["stop"]


def test_cleanup_previous_session_does_not_request_elevation_when_nothing_is_left(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    calls = []
    monkeypatch.setattr(
        manager, "status",
        lambda: {"active": False, "verified": True, "detail": "System tunnel is stopped."},
    )
    monkeypatch.setattr(manager, "stop", lambda: calls.append("stop") or "stopped")

    result = manager.cleanup_previous_session()

    assert result == "No previous TorProxy tunnel state needs cleanup."
    assert calls == []


def test_cleanup_previous_session_refuses_untracked_adapter_without_process_record(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    calls = []
    monkeypatch.setattr(
        manager, "status",
        lambda: {"active": False, "verified": False, "detail": "An untracked TorProxy adapter exists."},
    )
    monkeypatch.setattr(manager, "stop", lambda: calls.append("stop") or "stopped")

    with pytest.raises(SystemTunnelError, match="untracked TorProxy adapter"):
        manager.cleanup_previous_session()
    assert calls == []



def test_helper_persists_process_identity_before_waiting_for_the_tun_adapter():
    import inspect

    source = inspect.getsource(system_tunnel._helper_start)
    record_write = source.index("_persist_sing_box_process_identity(")
    wait_for_interface = source.index("while time.monotonic() < deadline")

    assert record_write < wait_for_interface
    assert "mode=0o644" in inspect.getsource(system_tunnel._persist_sing_box_process_identity)

def test_stop_retains_corrupt_state_record_even_when_no_tun_adapter_exists(tmp_path, monkeypatch):
    state_path = tmp_path / "tunnel-state.json"
    state_path.write_text("{corrupt", encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    with pytest.raises(SystemTunnelError, match="unreadable"):
        system_tunnel._helper_stop(state_path, "torproxy-tun")

    assert state_path.exists()



def test_stop_retains_malformed_record_without_a_verifiable_pid(tmp_path, monkeypatch):
    state_path = tmp_path / "tunnel-state.json"
    state_path.write_text(json.dumps({"unexpected": "no saved PID"}), encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    with pytest.raises(SystemTunnelError, match="no valid PID"):
        system_tunnel._helper_stop(state_path, "torproxy-tun")

    assert state_path.exists()


def test_stop_retains_malformed_record_when_tun_adapter_is_still_present(tmp_path, monkeypatch):
    state_path = tmp_path / "tunnel-state.json"
    state_path.write_text(json.dumps({"unexpected": "no saved PID"}), encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: True)

    with pytest.raises(SystemTunnelError, match="adapter remains"):
        system_tunnel._helper_stop(state_path, "torproxy-tun")
    assert state_path.exists()


def test_tunnel_process_uses_graceful_termination_on_linux(monkeypatch):
    class FakeProcess:
        pid = 4321
        terminated = False
        killed = False
        def terminate(self):
            self.terminated = True
        def wait(self, timeout=None):
            assert timeout == 6
            return 0
        def kill(self):
            self.killed = True

    fake = FakeProcess()
    monkeypatch.setattr(system_tunnel.os, "name", "posix")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: fake)

    system_tunnel._stop_verified_process(fake, {"pid": fake.pid})

    assert fake.terminated is True
    assert fake.killed is False


def test_windows_shutdown_console_is_created_hidden_for_sing_box(monkeypatch):
    calls = []

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self.callback(*args)

    class FakeLibrary:
        pass

    kernel32 = FakeLibrary()
    kernel32.FreeConsole = FakeFunction(lambda: calls.append(("free_console",)) or True)
    kernel32.AllocConsole = FakeFunction(lambda: calls.append(("alloc_console",)) or True)
    kernel32.GetConsoleWindow = FakeFunction(lambda: 1234)
    user32 = FakeLibrary()
    user32.ShowWindow = FakeFunction(lambda hwnd, command: calls.append(("show_window", hwnd, command)) or True)

    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(
        system_tunnel.ctypes,
        "WinDLL",
        lambda name, use_last_error=True: kernel32 if name == "kernel32" else user32,
        raising=False,
    )

    system_tunnel._prepare_windows_sing_box_console()

    assert calls == [
        ("free_console",),
        ("alloc_console",),
        ("show_window", 1234, 0),
    ]


def test_windows_ctrl_break_targets_only_the_sing_box_process_group(monkeypatch):
    calls = []

    class FakeFunction:
        def __init__(self, callback):
            self.callback = callback
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            return self.callback(*args)

    class FakeLibrary:
        pass

    kernel32 = FakeLibrary()
    kernel32.FreeConsole = FakeFunction(lambda: calls.append(("free_console",)) or True)
    kernel32.AttachConsole = FakeFunction(lambda pid: calls.append(("attach", pid)) or True)
    kernel32.GenerateConsoleCtrlEvent = FakeFunction(
        lambda event, group: calls.append(("ctrl_event", event, group)) or True
    )
    kernel32.SetConsoleCtrlHandler = FakeFunction(
        lambda handler, enabled: calls.append(("ctrl_handler", handler, enabled)) or True
    )

    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(
        system_tunnel.ctypes,
        "WinDLL",
        lambda *_args, **_kwargs: kernel32,
        raising=False,
    )

    assert system_tunnel._send_windows_ctrl_break(6543) is True
    assert ("attach", 6543) in calls
    assert ("ctrl_event", 1, 6543) in calls
    assert ("ctrl_event", 1, 0) not in calls
    assert calls.count(("free_console",)) == 2


def test_windows_adapter_identity_accepts_wintun_pnp_guid_instance(monkeypatch):
    instance_id = r"SWD\WINTUN\{01234567-89AB-CDEF-0123-456789ABCDEF}"
    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(
        system_tunnel,
        "_run_windows_powershell",
        lambda _script: json.dumps({
            "instance_id": instance_id,
            "interface_index": 42,
            "interface_guid": "01234567-89ab-cdef-0123-456789abcdef",
        }),
    )

    identity = system_tunnel._windows_tun_adapter_identity(
        system_tunnel.TUN_INTERFACE_WINDOWS
    )

    assert identity["instance_id"] == instance_id
    assert identity["interface_index"] == 42
    assert identity["interface_guid"] == "01234567-89ab-cdef-0123-456789abcdef"


def test_windows_orphan_cleanup_removes_only_matching_wintun_device_and_checks_routes(monkeypatch):
    instance_id = r"SWD\WINTUN\{01234567-89AB-CDEF-0123-456789ABCDEF}"
    adapter_guid = "01234567-89ab-cdef-0123-456789abcdef"
    state = {
        "engine": r"C:\TorProxy\system-tunnel\engine\sing-box.exe",
        "config": r"C:\TorProxy\state\system-tunnel\sing-box.json",
        "interface": system_tunnel.TUN_INTERFACE_WINDOWS,
        "sha256": "a" * 64,
        "pnp_device_id": instance_id,
        "interface_guid": adapter_guid,
    }
    adapter_present = {"value": True}
    command_calls = []
    route_checks = []

    def run_command(command, **_kwargs):
        command_calls.append(command)
        adapter_present["value"] = False

        class Completed:
            returncode = 0
            stdout = "Device removed"
            stderr = ""

        return Completed()

    def verify_routes(script, *, timeout=12.0):
        route_checks.append((script, timeout))
        return ""

    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(system_tunnel, "hidden_subprocess_kwargs", lambda: {})
    monkeypatch.setattr(system_tunnel.shutil, "which", lambda _name: r"C:\Windows\System32\pnputil.exe")
    monkeypatch.setattr(system_tunnel.subprocess, "run", run_command)
    monkeypatch.setattr(
        system_tunnel,
        "_windows_tun_adapter_identity",
        lambda _name: {
            "instance_id": instance_id,
            "interface_index": 42,
            "interface_guid": adapter_guid,
        },
    )
    monkeypatch.setattr(
        system_tunnel,
        "_interface_exists",
        lambda _name: adapter_present["value"],
    )
    monkeypatch.setattr(system_tunnel, "_run_windows_powershell", verify_routes)

    system_tunnel._remove_stale_windows_tun_adapter(
        state,
        system_tunnel.TUN_INTERFACE_WINDOWS,
    )

    assert command_calls == [[r"C:\Windows\System32\pnputil.exe", "/remove-device", instance_id]]
    assert len(route_checks) == 2
    assert "InterfaceIndex -eq 42" in route_checks[0][0]
    assert "Remove-NetRoute -Confirm:$false" in route_checks[0][0]
    assert "InterfaceIndex -eq 42" in route_checks[1][0]
    assert "Get-NetRoute |" in route_checks[1][0]


def test_windows_stop_recovers_dead_process_record_with_orphaned_tun_adapter(tmp_path, monkeypatch):
    state_path = tmp_path / "sing-box-process.json"
    state_path.write_text(
        json.dumps({
            "pid": 2_000_000_000,
            "create_time": 100.0,
            "engine": r"C:\TorProxy\system-tunnel\engine\sing-box.exe",
            "config": r"C:\TorProxy\state\system-tunnel\sing-box.json",
            "interface": system_tunnel.TUN_INTERFACE_WINDOWS,
            "sha256": "a" * 64,
        }),
        encoding="utf-8",
    )
    adapter_present = {"value": True}
    cleanup_calls = []

    def remove_adapter(state, interface_name):
        cleanup_calls.append((state, interface_name))
        adapter_present["value"] = False

    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: False)
    monkeypatch.setattr(
        system_tunnel,
        "_interface_exists",
        lambda _name: adapter_present["value"],
    )
    monkeypatch.setattr(system_tunnel, "_remove_stale_windows_tun_adapter", remove_adapter)

    result = system_tunnel._helper_stop(state_path, system_tunnel.TUN_INTERFACE_WINDOWS)

    assert result["ok"] is True
    assert result["active"] is False
    assert "orphaned TorProxy Wintun adapter" in result["detail"]
    assert len(cleanup_calls) == 1
    assert cleanup_calls[0][1] == system_tunnel.TUN_INTERFACE_WINDOWS
    assert not state_path.exists()


def test_windows_stop_refuses_live_pid_when_creation_time_still_matches(tmp_path, monkeypatch):
    state_path = tmp_path / "sing-box-process.json"
    state_path.write_text(
        json.dumps({
            "pid": 321,
            "create_time": 100.0,
            "engine": r"C:\TorProxy\system-tunnel\engine\sing-box.exe",
            "config": r"C:\TorProxy\state\system-tunnel\sing-box.json",
            "interface": system_tunnel.TUN_INTERFACE_WINDOWS,
            "sha256": "a" * 64,
        }),
        encoding="utf-8",
    )
    cleanup_calls = []
    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    class SameProcess:
        def create_time(self):
            return 100.0

    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: True)
    monkeypatch.setattr(system_tunnel.psutil, "Process", lambda _pid: SameProcess())
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: True)
    monkeypatch.setattr(
        system_tunnel,
        "_remove_stale_windows_tun_adapter",
        lambda *_args: cleanup_calls.append("must-not-run"),
    )

    with pytest.raises(SystemTunnelError, match="original identity cannot be disproved"):
        system_tunnel._helper_stop(state_path, system_tunnel.TUN_INTERFACE_WINDOWS)

    assert cleanup_calls == []
    assert state_path.exists()


def test_windows_stop_cleans_orphaned_adapter_when_saved_pid_was_reused(tmp_path, monkeypatch):
    state_path = tmp_path / "sing-box-process.json"
    state_path.write_text(
        json.dumps({
            "pid": 321,
            "create_time": 100.0,
            "engine": r"C:\TorProxy\system-tunnel\engine\sing-box.exe",
            "config": r"C:\TorProxy\state\system-tunnel\sing-box.json",
            "interface": system_tunnel.TUN_INTERFACE_WINDOWS,
            "sha256": "a" * 64,
        }),
        encoding="utf-8",
    )
    adapter_present = {"value": True}
    cleanup_calls = []

    class ReusedProcess:
        def create_time(self):
            return 200.0

    def remove_adapter(state, interface_name):
        cleanup_calls.append((state, interface_name))
        adapter_present["value"] = False

    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: True)
    monkeypatch.setattr(system_tunnel.psutil, "Process", lambda _pid: ReusedProcess())
    monkeypatch.setattr(
        system_tunnel,
        "_interface_exists",
        lambda _name: adapter_present["value"],
    )
    monkeypatch.setattr(system_tunnel, "_remove_stale_windows_tun_adapter", remove_adapter)

    result = system_tunnel._helper_stop(state_path, system_tunnel.TUN_INTERFACE_WINDOWS)

    assert result["ok"] is True
    assert "after confirming Windows had reused the former sing-box PID" in result["detail"]
    assert len(cleanup_calls) == 1
    assert not state_path.exists()


def test_windows_tunnel_stop_uses_short_graceful_ctrl_break_window(monkeypatch):
    class FakeProcess:
        pid = 6543
        waited = []
        def wait(self, timeout=None):
            self.waited.append(timeout)
            return 0

    fake = FakeProcess()
    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(system_tunnel, "_send_windows_ctrl_break", lambda pid: pid == fake.pid)

    system_tunnel._stop_verified_process(fake, {"pid": fake.pid})

    assert fake.waited == [3]


def test_windows_tunnel_stop_uses_verified_terminate_when_ctrl_break_fails(monkeypatch):
    class FakeProcess:
        pid = 9876
        terminated = False
        waited = []
        def terminate(self):
            self.terminated = True
        def wait(self, timeout=None):
            self.waited.append(timeout)
            return 0

    fake = FakeProcess()
    monkeypatch.setattr(system_tunnel.os, "name", "nt")
    monkeypatch.setattr(system_tunnel, "_send_windows_ctrl_break", lambda _pid: False)
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: fake)

    system_tunnel._stop_verified_process(fake, {"pid": fake.pid})

    assert fake.terminated is True
    assert fake.waited == [3]



def test_sing_box_child_is_stopped_when_persisting_its_identity_fails(tmp_path, monkeypatch):
    state_path = tmp_path / "state" / "sing-box-process.json"
    engine = tmp_path / "engine" / "sing-box"
    config_path = tmp_path / "state" / "sing-box.json"
    interface_name = system_tunnel.TUN_INTERFACE_LINUX

    class FakeChild:
        pid = 32191

        def __init__(self):
            self.returncode = None
            self.terminate_calls = 0

        def poll(self):
            return self.returncode

        def terminate(self):
            self.terminate_calls += 1
            self.returncode = 0

        def wait(self, timeout=None):
            return self.returncode

        def kill(self):
            self.returncode = -9

    child = FakeChild()
    monkeypatch.setattr(
        system_tunnel.psutil,
        "Process",
        lambda _pid: type("FakePsutilProcess", (), {"create_time": lambda self: 123.0})(),
    )
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    def fail_write(*_args, **_kwargs):
        raise OSError("simulated state disk failure")

    monkeypatch.setattr(system_tunnel, "_atomic_json", fail_write)

    with pytest.raises(SystemTunnelError, match="new child was stopped"):
        system_tunnel._persist_sing_box_process_identity(
            child,
            engine,
            config_path,
            interface_name,
            "a" * 64,
            state_path,
        )

    assert child.terminate_calls == 1
    assert child.poll() is not None
    assert not state_path.exists()



def test_failed_sing_box_launch_escalates_to_kill_when_terminate_errors(tmp_path, monkeypatch):
    state_path = tmp_path / "state" / "sing-box-process.json"

    class FakeChild:
        pid = 32192

        def __init__(self):
            self.returncode = None
            self.terminate_calls = 0
            self.kill_calls = 0

        def poll(self):
            return self.returncode

        def terminate(self):
            self.terminate_calls += 1
            raise OSError("terminate denied")

        def kill(self):
            self.kill_calls += 1
            self.returncode = -9

        def wait(self, timeout=None):
            return self.returncode

    child = FakeChild()
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    system_tunnel._stop_failed_sing_box_launch(
        child,
        "torproxy-tun",
        state_path,
        {
            "pid": child.pid,
            "create_time": 123.0,
            "engine": "/opt/torproxy/sing-box",
            "config": "/opt/torproxy/sing-box.json",
            "interface": "torproxy-tun",
            "sha256": "a" * 64,
        },
    )

    assert child.terminate_calls == 1
    assert child.kill_calls == 1
    assert child.poll() is not None
    assert not state_path.exists()



def test_sing_box_process_identity_file_is_readable_by_the_unprivileged_ui(tmp_path, monkeypatch):
    state_path = tmp_path / "state" / "sing-box-process.json"
    engine = tmp_path / "engine" / "sing-box"
    config_path = tmp_path / "state" / "sing-box.json"

    class FakePsutilProcess:
        def create_time(self):
            return 123.456

    class FakeChild:
        pid = 32192

    monkeypatch.setattr(system_tunnel.psutil, "Process", lambda _pid: FakePsutilProcess())
    record = system_tunnel._persist_sing_box_process_identity(
        FakeChild(),
        engine,
        config_path,
        system_tunnel.TUN_INTERFACE_LINUX,
        "b" * 64,
        state_path,
    )

    assert record["pid"] == 32192
    assert system_tunnel._read_json(state_path)["pid"] == 32192
    if os.name != "nt":
        assert state_path.stat().st_mode & 0o777 == 0o644


def test_sing_box_process_identity_rejects_a_reused_pid_with_matching_image_and_config(tmp_path, monkeypatch):
    engine = tmp_path / "sing-box"
    config = tmp_path / "sing-box.json"

    class FakeProcess:
        def is_running(self):
            return True

        def status(self):
            return "running"

        def create_time(self):
            return 100.5

        def exe(self):
            return str(engine)

        def cmdline(self):
            return ["sing-box", "run", "-c", str(config)]

    monkeypatch.setattr(system_tunnel.psutil, "Process", lambda _pid: FakeProcess())
    state = {
        "pid": 44123,
        "create_time": 100.0,
        "engine": str(engine),
        "config": str(config),
    }

    assert system_tunnel._process_matches(state) is None



def test_sing_box_process_identity_matches_windows_paths_case_insensitively(monkeypatch):
    # Simulate Windows normcase semantics on every host so this regression is
    # covered even when the test suite runs on Linux.
    monkeypatch.setattr(system_tunnel.Path, "resolve", lambda self, *args, **kwargs: self)
    monkeypatch.setattr(
        system_tunnel.os.path,
        "normcase",
        lambda value: str(value).replace("\\", "/").casefold(),
    )

    engine = r"C:\Users\Nima\AppData\Local\TorProxy\system-tunnel\engine\sing-box.exe"
    config = r"C:\Users\Nima\AppData\Local\TorProxy\state\system-tunnel\sing-box.json"

    class FakeProcess:
        def is_running(self):
            return True

        def status(self):
            return "running"

        def create_time(self):
            return 123.456

        def exe(self):
            return engine.lower()

        def cmdline(self):
            return ["sing-box.exe", "run", "-c", config.lower()]

    process = FakeProcess()
    monkeypatch.setattr(system_tunnel.psutil, "Process", lambda _pid: process)
    state = {
        "pid": 44125,
        "create_time": 123.456,
        "engine": engine,
        "config": config,
    }

    assert system_tunnel._process_matches(state) is process


def test_sing_box_identity_requires_config_after_run_c_flag(tmp_path, monkeypatch):
    engine = tmp_path / "sing-box"
    config = tmp_path / "sing-box.json"

    class FakeProcess:
        def is_running(self):
            return True

        def status(self):
            return "running"

        def create_time(self):
            return 123.456

        def exe(self):
            return str(engine)

        def cmdline(self):
            return ["sing-box", "run", "--log-file", str(config)]

    monkeypatch.setattr(system_tunnel.psutil, "Process", lambda _pid: FakeProcess())
    state = {
        "pid": 44124,
        "create_time": 123.456,
        "engine": str(engine),
        "config": str(config),
    }

    assert system_tunnel._process_matches(state) is None



def test_sing_box_process_identity_rejects_nonfinite_creation_time(tmp_path, monkeypatch):
    engine = tmp_path / "sing-box"
    config = tmp_path / "sing-box.json"

    class FakeProcess:
        def is_running(self):
            return True

        def status(self):
            return "running"

        def create_time(self):
            return float("nan")

        def exe(self):
            return str(engine)

        def cmdline(self):
            return ["sing-box", "run", "-c", str(config)]

    monkeypatch.setattr(system_tunnel.psutil, "Process", lambda _pid: FakeProcess())
    state = {
        "pid": 44125,
        "create_time": float("nan"),
        "engine": str(engine),
        "config": str(config),
    }

    assert system_tunnel._process_matches(state) is None



@pytest.mark.skipif(os.name == "nt", reason="Validates POSIX pkexec caller identity and ownership.")
def test_privileged_helper_accepts_only_invoking_users_private_tunnel_paths(tmp_path, monkeypatch):
    from types import SimpleNamespace

    uid = os.getuid()
    home = Path.home().resolve()
    roots = {
        "config_root": tmp_path / "config",
        "data_root": tmp_path / "data",
        "state_root": tmp_path / "state",
        "logs_root": tmp_path / "logs",
    }
    for root in roots.values():
        root.mkdir(parents=True)
        root.chmod(0o700)
    (roots["data_root"] / "system-tunnel" / "engine").mkdir(parents=True)
    (roots["state_root"] / "system-tunnel").mkdir(parents=True)
    (roots["logs_root"] / "system-tunnel.log").parent.mkdir(parents=True, exist_ok=True)

    args = SimpleNamespace(
        action="start",
        version="1.14.4",
        interface=system_tunnel.TUN_INTERFACE_LINUX,
        user_home=str(home),
        user_uid=str(uid),
        config_root=str(roots["config_root"]),
        data_root=str(roots["data_root"]),
        state_root=str(roots["state_root"]),
        logs_root=str(roots["logs_root"]),
        policy_dir=str(roots["config_root"]),
        engine=str(roots["data_root"] / "system-tunnel" / "engine" / "sing-box"),
        config=str(roots["state_root"] / "system-tunnel" / "sing-box.json"),
        state=str(roots["state_root"] / "system-tunnel" / "sing-box-process.json"),
        log=str(roots["logs_root"] / "system-tunnel.log"),
        archive=str(roots["data_root"] / "system-tunnel" / "sing-box-1.14.4-linux.archive"),
        result=str(roots["state_root"] / "system-tunnel" / ("helper-result-" + "a" * 32 + ".json")),
    )
    monkeypatch.setenv("PKEXEC_UID", str(uid))

    assert system_tunnel._validate_helper_paths(args) == Path(args.result)

    args.result = str(tmp_path / "outside.json")
    with pytest.raises(SystemTunnelError, match="private state directory"):
        system_tunnel._validate_helper_paths(args)


@pytest.mark.skipif(os.name == "nt", reason="Validates POSIX pkexec caller identity and ownership.")
def test_privileged_helper_rejects_an_unowned_or_symlinked_root(tmp_path, monkeypatch):
    from types import SimpleNamespace

    uid = os.getuid()
    roots = {}
    for key in ("config_root", "data_root", "state_root", "logs_root"):
        root = tmp_path / key
        root.mkdir()
        root.chmod(0o700)
        roots[key] = root
    (roots["data_root"] / "system-tunnel" / "engine").mkdir(parents=True)
    (roots["state_root"] / "system-tunnel").mkdir(parents=True)
    args = SimpleNamespace(
        action="start", version="1.14.4", interface=system_tunnel.TUN_INTERFACE_LINUX,
        user_home=str(Path.home()), user_uid=str(uid), **{key: str(value) for key,value in roots.items()},
        policy_dir=str(roots["config_root"]),
        engine=str(roots["data_root"] / "system-tunnel/engine/sing-box"),
        config=str(roots["state_root"] / "system-tunnel/sing-box.json"),
        state=str(roots["state_root"] / "system-tunnel/sing-box-process.json"),
        log=str(roots["logs_root"] / "system-tunnel.log"),
        archive=str(roots["data_root"] / "system-tunnel/sing-box-1.14.4-linux.archive"),
        result=str(roots["state_root"] / "system-tunnel" / ("helper-result-" + "b" * 32 + ".json")),
    )
    monkeypatch.setenv("PKEXEC_UID", str(uid))
    symlink = tmp_path / "external-data"
    symlink.symlink_to(roots["data_root"], target_is_directory=True)
    args.data_root = str(symlink)
    with pytest.raises(SystemTunnelError, match="unsafe data directory"):
        system_tunnel._validate_helper_paths(args)



def test_status_marks_corrupt_process_record_unverified_without_an_adapter(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.process_state_path.parent.mkdir(parents=True)
    manager.process_state_path.write_text("{corrupt", encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    status = manager.status()

    assert status["active"] is False
    assert status["verified"] is False
    assert "unreadable" in status["detail"]



def test_helper_start_refuses_corrupt_process_record_before_launch():
    # Pin the lifecycle guard independently from bundle/config validation.
    import inspect

    source = inspect.getsource(system_tunnel._helper_start)
    malformed_guard = source.index('if state_path.exists() and (')
    spawn = source.index('process = subprocess.Popen(')
    assert malformed_guard < spawn
    assert "refusing to start another tunnel instance" in source[malformed_guard:spawn]



@pytest.mark.skipif(os.name == "nt", reason="Validates POSIX pkexec result-path guard.")
def test_elevated_helper_never_writes_an_unvalidated_result_path(tmp_path, monkeypatch, capsys):
    uid = os.getuid()
    home = Path.home().resolve()
    roots = {
        "config_root": tmp_path / "config",
        "data_root": tmp_path / "data",
        "state_root": tmp_path / "state",
        "logs_root": tmp_path / "logs",
    }
    for root in roots.values():
        root.mkdir()
        root.chmod(0o700)
    (roots["data_root"] / "system-tunnel" / "engine").mkdir(parents=True)
    (roots["state_root"] / "system-tunnel").mkdir(parents=True)

    result_path = tmp_path / "outside-result.json"
    args = [
        "stop",
        "--version", "1.14.4",
        "--engine", str(roots["data_root"] / "system-tunnel/engine/sing-box"),
        "--config", str(roots["state_root"] / "system-tunnel/sing-box.json"),
        "--policy-dir", str(roots["config_root"]),
        "--state", str(roots["state_root"] / "system-tunnel/sing-box-process.json"),
        "--log", str(roots["logs_root"] / "system-tunnel.log"),
        "--user-home", str(home),
        "--user-uid", str(uid),
        "--config-root", str(roots["config_root"]),
        "--data-root", str(roots["data_root"]),
        "--state-root", str(roots["state_root"]),
        "--logs-root", str(roots["logs_root"]),
        "--sha256", "",
        "--archive", str(roots["data_root"] / "system-tunnel/sing-box-1.14.4-linux.archive"),
        "--archive-sha256", "a" * 64,
        "--release-sha256", "",
        "--source-url", "https://example.invalid/sing-box.tar.gz",
        "--archive-type", "tar.gz",
        "--interface", system_tunnel.TUN_INTERFACE_LINUX,
        "--result", str(result_path),
    ]
    monkeypatch.setenv("PKEXEC_UID", str(uid))
    monkeypatch.setattr(system_tunnel, "_require_elevation", lambda: None)
    write_calls = []
    monkeypatch.setattr(
        system_tunnel,
        "_atomic_json",
        lambda *a, **kw: write_calls.append((a, kw)),
    )

    exit_code = system_tunnel.system_tunnel_helper_main(args)

    assert exit_code == 1
    assert not write_calls
    assert not result_path.exists()
    assert '"ok": false' in capsys.readouterr().out.lower()



def test_system_tunnel_helper_lock_serializes_concurrent_posix_helpers(tmp_path):
    if os.name == "nt":
        pytest.skip("The Windows byte-range lock is exercised by Windows CI without same-process reentrancy.")
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    state_dir.chmod(0o700)

    with system_tunnel._system_tunnel_helper_lock(state_dir):
        with pytest.raises(SystemTunnelError, match="already in progress"):
            with system_tunnel._system_tunnel_helper_lock(state_dir):
                pass

    # The OS releases the lock after the elevated helper exits or raises.
    with system_tunnel._system_tunnel_helper_lock(state_dir):
        pass



def test_system_tunnel_is_running_fails_closed_for_malformed_process_record(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.process_state_path.parent.mkdir(parents=True)
    manager.process_state_path.write_text("{corrupt", encoding="utf-8")
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    assert manager.is_running() is True


def test_system_tunnel_is_running_fails_closed_for_reused_pid(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    manager.process_state_path.parent.mkdir(parents=True)
    manager.process_state_path.write_text(
        json.dumps({
            "pid": 98765,
            "create_time": 100.0,
            "engine": str(manager.engine_path),
            "config": str(manager.config_path),
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(system_tunnel, "_process_matches", lambda _state: None)
    monkeypatch.setattr(system_tunnel.psutil, "pid_exists", lambda _pid: True)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    assert manager.is_running() is True


def test_system_tunnel_is_running_detects_untracked_adapter(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: True)

    assert manager.is_running() is True



def test_sing_box_identity_record_is_retained_when_child_is_alive_but_adapter_is_absent(tmp_path, monkeypatch):
    state_path = tmp_path / "state" / "sing-box-process.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text(
        json.dumps({
            "pid": 44421,
            "create_time": 123.0,
            "engine": "/opt/torproxy/sing-box",
            "config": "/opt/torproxy/sing-box.json",
        }),
        encoding="utf-8",
    )

    class LiveChild:
        def poll(self):
            return None

    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    removed = system_tunnel._remove_sing_box_record_if_fully_stopped(
        LiveChild(),
        state_path,
        system_tunnel.TUN_INTERFACE_LINUX,
    )

    assert removed is False
    assert state_path.is_file()
    assert json.loads(state_path.read_text(encoding="utf-8"))["pid"] == 44421


def test_sing_box_identity_record_is_removed_only_after_process_and_adapter_stop(tmp_path, monkeypatch):
    state_path = tmp_path / "state" / "sing-box-process.json"
    state_path.parent.mkdir(parents=True)
    state_path.write_text("{\"pid\":44422}", encoding="utf-8")

    class ExitedChild:
        def poll(self):
            return 0

    monkeypatch.setattr(system_tunnel, "_interface_exists", lambda _name: False)

    removed = system_tunnel._remove_sing_box_record_if_fully_stopped(
        ExitedChild(),
        state_path,
        system_tunnel.TUN_INTERFACE_LINUX,
    )

    assert removed is True
    assert not state_path.exists()



def test_sing_box_system_proxy_fallback_is_used_when_main_tor_is_disconnected():
    from ui_.window.tunnel_window import TunnelManagerWindow

    host = SimpleNamespace(
        proxy=SimpleNamespace(tor=SimpleNamespace(state="STOPPED")),
        chk_use_system_proxy=SimpleNamespace(isChecked=lambda: True),
    )

    assert TunnelManagerWindow._resolve_network_route(
        host, "sing-box latest-release check"
    ) == (None, False)


def test_sing_box_route_keeps_main_tor_ahead_of_system_proxy_fallback():
    from ui_.window.tunnel_window import TunnelManagerWindow

    host = SimpleNamespace(
        proxy=SimpleNamespace(
            tor=SimpleNamespace(state="READY", socks_port=19050)
        ),
        chk_use_system_proxy=SimpleNamespace(isChecked=lambda: True),
    )

    assert TunnelManagerWindow._resolve_network_route(
        host, "sing-box latest-release check"
    ) == ("socks5h://127.0.0.1:19050", False)



def test_latest_sing_box_release_check_passes_system_proxy_route(monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "tag_name": "1.14.5",
                "draft": False,
                "prerelease": False,
                "published_at": "2026-11-01T00:00:00Z",
                "html_url": "https://github.com/SagerNet/sing-box/releases/tag/v1.14.5",
                "assets": [],
            }

    class Session:
        def get(self, url, **kwargs):
            calls.append(("get", url, kwargs))
            return Response()

        def close(self):
            calls.append(("close",))

    def create_session(proxy_url=None, **kwargs):
        calls.append(("session", proxy_url, kwargs))
        return Session()

    monkeypatch.setattr(system_tunnel, "create_session", create_session)
    result = SystemTunnelManager.check_latest_release(use_system_proxy=True)

    assert result["version"] == "1.14.5"
    assert calls[0] == (
        "session",
        None,
        {
            "allow_direct": False,
            "use_system_proxy": True,
            "request_url": system_tunnel.SING_BOX_RELEASES_API,
        },
    )
    assert calls[-1] == ("close",)


def test_sing_box_install_passes_system_proxy_to_asset_download(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    monkeypatch.setattr(manager, "is_running", lambda: False)
    asset_url = "https://github.com/SagerNet/sing-box/releases/download/v1.14.4/test.zip"
    monkeypatch.setattr(
        SystemTunnelManager,
        "platform_asset",
        property(lambda _self: {
            "url": asset_url,
            "sha256": "0" * 64,
            "archive": "zip",
            "executable": "sing-box.exe",
        }),
    )
    captured = {}

    def reject_route(proxy_url=None, **kwargs):
        captured["proxy_url"] = proxy_url
        captured.update(kwargs)
        raise system_tunnel.NetworkRouteError("system proxy unavailable")

    monkeypatch.setattr(system_tunnel, "create_session", reject_route)
    with pytest.raises(SystemTunnelError, match="safe sing-box download route"):
        manager.install_engine("1.14.4", use_system_proxy=True)

    assert captured == {
        "proxy_url": None,
        "allow_direct": False,
        "use_system_proxy": True,
        "request_url": asset_url,
    }
