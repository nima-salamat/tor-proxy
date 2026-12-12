import json
import os
import time

import pytest

import torproxy.tor_manager as tor_manager_module
from torproxy.tor_manager import TorManager, TorManagerError, TorSettings, TorState
from torproxy.builtin_bridges import BuiltinBridge


def test_webtunnel_child_environment_disables_only_go_126_secp_mlkem(monkeypatch, tmp_path):
    monkeypatch.setenv("GODEBUG", "netdns=go,tlssecpmlkem=1,tracebacklabels=1")
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        bridges_enabled=True,
        bridges=(
            "webtunnel 192.0.2.10:443 "
            "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 "
            "url=https://bridge.example/ ver=0.0.1"
        ),
        data_directory=tmp_path / "state",
    ))

    environment = manager._child_process_environment()

    assert environment["GODEBUG"] == "netdns=go,tracebacklabels=1,tlssecpmlkem=0"
    assert os.environ["GODEBUG"] == "netdns=go,tlssecpmlkem=1,tracebacklabels=1"


def test_non_webtunnel_runtime_does_not_change_go_tls_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("GODEBUG", "netdns=go,tlssecpmlkem=1")
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        bridges_enabled=True,
        bridges="obfs4 192.0.2.4:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc",
        data_directory=tmp_path / "state",
    ))

    assert manager._child_process_environment()["GODEBUG"] == "netdns=go,tlssecpmlkem=1"


def test_tor_configuration_restricts_listeners_and_enables_cookie_auth(tmp_path):
    executable = tmp_path / "tor"
    executable.write_text("fake")
    data = tmp_path / "state" / "tor"
    manager = TorManager(TorSettings(executable=executable, socks_port=19050, control_port=19051,
                                     data_directory=data))
    torrc = manager.render_torrc()
    assert "SocksPort 127.0.0.1:19050" in torrc
    assert "ControlPort 127.0.0.1:19051" in torrc
    assert "CookieAuthentication 1" in torrc
    assert "CookieAuthFile " in torrc
    assert "0.0.0.0" not in torrc


def test_duplicate_ports_are_rejected(tmp_path):
    with pytest.raises(TorManagerError, match="distinct"):
        TorSettings(executable=tmp_path / "tor", socks_port=9050, control_port=9050)


def test_invalid_bridge_syntax_is_rejected():
    with pytest.raises(TorManagerError, match="supported bridge record"):
        TorManager._parse_bridges("custom-transport bridge.example:443")


def test_valid_bridge_record_keeps_transport_arguments():
    parsed = TorManager._parse_bridges("obfs4 192.0.2.4:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc")
    assert parsed == [("obfs4", "obfs4 192.0.2.4:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc")]


def test_tor_manager_splits_inline_records_using_the_shared_parser():
    parsed = TorManager._parse_bridges(
        "Bridge obfs4 192.0.2.4:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc "
        "Bridge snowflake 198.51.100.4:443 fingerprint=A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    )
    assert parsed == [
        ("obfs4", "obfs4 192.0.2.4:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc"),
        ("snowflake", "snowflake 198.51.100.4:443 fingerprint=A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"),
    ]


def test_webtunnel_tls_issue_allows_non_webtunnel_alternatives():
    webtunnel = (
        "webtunnel",
        "webtunnel 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 "
        "url=https://bridge.example/ ver=0.0.1",
    )
    obfs4 = (
        "obfs4",
        "obfs4 192.0.2.11:443 B1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc",
    )
    direct = (
        "",
        "192.0.2.12:443 C1C2C3D4E5F60718293A4B5C6D7E8F9012345678",
    )

    assert not TorManager._has_non_webtunnel_bridge_alternative([webtunnel])
    assert TorManager._has_non_webtunnel_bridge_alternative([webtunnel, obfs4])
    assert TorManager._has_non_webtunnel_bridge_alternative([webtunnel, direct])


def test_active_bridge_state_requires_ready_control_port_and_built_first_hop(tmp_path):
    from types import SimpleNamespace

    fingerprint = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "state",
        bridges_enabled=True,
        bridges=f"webtunnel 192.0.2.10:443 {fingerprint} url=https://bridge.example/ ver=0.0.1",
    ))
    assert manager.get_active_bridge_fingerprints() == frozenset()

    manager.state = TorState.READY
    manager._controller = SimpleNamespace(get_circuits=lambda: [
        SimpleNamespace(status="BUILT", path=[(f"${fingerprint}~Bridge", "Bridge")]),
        SimpleNamespace(status="LAUNCHED", path=[("B" * 40, "Other")]),
    ])
    assert manager.get_active_bridge_fingerprints() == frozenset({fingerprint})


@pytest.mark.parametrize(
    "diagnostic",
    (
        "Managed proxy: Error dialing: tls: CurvePreferences includes unsupported curve",
        "Managed proxy: Error dialing: remote error: tls: illegal parameter",
    ),
)
def test_webtunnel_handshake_errors_do_not_abort_other_bridge_attempts(tmp_path, diagnostic):
    from types import SimpleNamespace

    class FakeProcess:
        pid = 42421

        def __init__(self):
            self.returncode = None

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = 0

        def kill(self):
            self.returncode = -9

        def wait(self, timeout=None):
            return self.returncode

    class FakeController:
        def get_info(self, key, default=None):
            if key == "process/pid":
                return str(process.pid)
            if key == "status/bootstrap-phase":
                return "PROGRESS=100 TAG=done SUMMARY=Done"
            return default

        def close(self):
            pass

    bundle = tmp_path / "bundle"
    tor_dir = bundle / "tor"
    transport_dir = tor_dir / "pluggable_transports"
    transport_dir.mkdir(parents=True)
    executable = tor_dir / ("tor.exe" if os.name == "nt" else "tor")
    executable.write_bytes(b"fake tor executable")
    transport = transport_dir / ("lyrebird.exe" if os.name == "nt" else "lyrebird")
    transport.write_bytes(b"fake lyrebird")
    if os.name != "nt":
        executable.chmod(0o700)
        transport.chmod(0o700)

    process = FakeProcess()
    launched_kwargs = {}

    def fake_popen(*_args, **kwargs):
        launched_kwargs.update(kwargs)
        return process

    def fake_run(*_args, **_kwargs):
        return SimpleNamespace(returncode=0, stdout="")

    manager = TorManager(
        TorSettings(
            executable=executable,
            socks_port=0,
            control_port=19451,
            bridges_enabled=True,
            bridges="\n".join((
                "obfs4 192.0.2.4:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc",
                "webtunnel 192.0.2.10:443 "
                "B1B2C3D4E5F60718293A4B5C6D7E8F9012345678 "
                "url=https://bridge.example/ ver=0.0.1",
            )),
            data_directory=tmp_path / "developer-tor",
            startup_timeout_seconds=2,
        ),
        popen_factory=fake_popen,
        run_factory=fake_run,
    )
    manager._transport_exec_path = lambda path: str(path)
    manager._recent_tor_log_detail = lambda **_kwargs: diagnostic
    manager._port_ready = lambda _port, **_kwargs: True
    manager._connect_controller = lambda: FakeController()
    # This test uses a fake in-memory Popen child, not a real OS process.
    manager._persist_process_identity = lambda _pid: None

    manager.start()

    assert manager.state is TorState.READY
    assert manager.bootstrap_progress == 100
    assert launched_kwargs["stdout"] is tor_manager_module.subprocess.PIPE
    assert launched_kwargs["stderr"] is tor_manager_module.subprocess.STDOUT
    assert launched_kwargs["bufsize"] == 0
    child_environment = launched_kwargs["env"]
    assert "tlssecpmlkem=0" in child_environment["GODEBUG"].split(",")
    manager.stop()


def test_custom_sni_override_only_targets_webtunnel_and_preserves_explicit_value(tmp_path):
    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")

    first_fp = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    second_fp = "B1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    obfs_fp = "C1C2C3D4E5F60718293A4B5C6D7E8F9012345678"
    manager = TorManager(TorSettings(
        executable=executable,
        bridges_enabled=True,
        bridges="\n".join((
            f"webtunnel 192.0.2.10:443 {first_fp} url=https://bridge.example/ ver=0.0.1",
            f"webtunnel 192.0.2.11:443 {second_fp} url=https://other.example/ ver=0.0.1 sni-imitation=custom.example",
            f"obfs4 192.0.2.12:443 {obfs_fp} cert=abc",
        )),
        data_directory=tmp_path / "state",
        webtunnel_sni_imitation="WWW.Google.COM",
    ))

    bridge_lines = [line for line in manager.render_torrc().splitlines() if line.startswith("Bridge ")]
    assert "utls=none" in bridge_lines[0].split()
    assert "sni-imitation=www.google.com" in bridge_lines[0]
    assert "utls=none" in bridge_lines[1].split()
    assert "sni-imitation=custom.example" in bridge_lines[1]
    assert "sni-imitation=" not in bridge_lines[2]


def test_webtunnel_default_tls_mode_adds_utls_none_and_overrides_custom_fingerprint(tmp_path):
    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")

    web_fp = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    obfs_fp = "B1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    manager = TorManager(TorSettings(
        executable=executable,
        bridges_enabled=True,
        bridges="\n".join((
            f"webtunnel 192.0.2.10:443 {web_fp} url=https://bridge.example/ "
            "ver=0.0.1 utls=chrome",
            f"obfs4 192.0.2.12:443 {obfs_fp} cert=abc",
        )),
        data_directory=tmp_path / "state",
        webtunnel_use_default_tls=True,
        webtunnel_sni_imitation="www.example.com",
    ))

    bridge_lines = [line for line in manager.render_torrc().splitlines() if line.startswith("Bridge ")]
    assert "utls=none" in bridge_lines[0]
    assert "utls=chrome" not in bridge_lines[0]
    assert "sni-imitation=www.example.com" in bridge_lines[0]
    assert "utls=" not in bridge_lines[1]


def test_webtunnel_default_tls_mode_can_be_disabled_to_preserve_explicit_utls(tmp_path):
    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")

    fingerprint = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    manager = TorManager(TorSettings(
        executable=executable,
        bridges_enabled=True,
        bridges=(
            f"webtunnel 192.0.2.10:443 {fingerprint} "
            "url=https://bridge.example/ ver=0.0.1 utls=chrome"
        ),
        data_directory=tmp_path / "state",
        webtunnel_use_default_tls=False,
    ))

    bridge_lines = [line for line in manager.render_torrc().splitlines() if line.startswith("Bridge ")]
    assert "utls=chrome" in bridge_lines[0]
    assert "utls=none" not in bridge_lines[0]


def test_bridge_torrc_infers_missing_webtunnel_label_from_url_and_ver(tmp_path):
    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")
    fingerprint = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    endpoint = "[2001:db8::12]:443"
    manager = TorManager(
        TorSettings(
            executable=executable,
            bridges_enabled=True,
            bridges=f'{endpoint} {fingerprint} url=https://bridge.example/secret ver=0.0.1',
            data_directory=tmp_path / "state",
        )
    )

    bridge_lines = [
        line for line in manager.render_torrc().splitlines()
        if line.startswith("Bridge ")
    ]
    assert bridge_lines == [
        f"Bridge webtunnel {endpoint} {fingerprint} url=https://bridge.example/secret ver=0.0.1 utls=none"
    ]


def test_bridge_torrc_registers_lyrebird_transports_in_one_directive(tmp_path):
    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")
    manager = TorManager(
        TorSettings(
            executable=executable,
            socks_port=19650,
            control_port=19651,
            bridges_enabled=True,
            bridges="webtunnel 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1",
            data_directory=tmp_path / "state",
        )
    )
    torrc = manager.render_torrc()
    plugin_lines = [line for line in torrc.splitlines() if line.startswith("ClientTransportPlugin ")]
    assert plugin_lines == [
        "ClientTransportPlugin meek_lite,obfs4,snowflake,webtunnel exec "
        + str(transport_dir / "lyrebird.exe")
    ]
    assert 'Bridge webtunnel 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1' in torrc


def test_quoted_ipv6_webtunnel_bridge_is_normalized_for_torrc(tmp_path):
    raw = 'Bridge webtunnel "[2001:db8:fe46:edd5:2139:2d5b:b732:854a]:443" A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1'
    parsed = TorManager._parse_bridges(raw)
    assert parsed == [
        ("webtunnel", "webtunnel [2001:db8:fe46:edd5:2139:2d5b:b732:854a]:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1")
    ]

    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")
    manager = TorManager(
        TorSettings(
            executable=executable,
            bridges_enabled=True,
            bridges=raw,
            data_directory=tmp_path / "state",
        )
    )
    bridge_lines = [
        line for line in manager.render_torrc().splitlines()
        if line.startswith("Bridge ")
    ]
    assert bridge_lines == [
        "Bridge webtunnel [2001:db8:fe46:edd5:2139:2d5b:b732:854a]:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1 utls=none"
    ]
    assert '"[2001:db8:fe46:edd5:2139:2d5b:b732:854a]:443"' not in bridge_lines[0]


def test_plain_ipv6_bridge_does_not_require_lyrebird(tmp_path):
    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    raw = 'Bridge "[2001:db8::12]:443" A1B2C3D4E5F60718293A4B5C6D7E8F9012345678'
    manager = TorManager(
        TorSettings(
            executable=executable,
            bridges_enabled=True,
            bridges=raw,
            data_directory=tmp_path / "state",
        )
    )

    torrc = manager.render_torrc()
    assert "UseBridges 1" in torrc
    assert "ClientTransportPlugin " not in torrc
    assert "Bridge [2001:db8::12]:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678" in torrc


def test_mixed_inline_bridges_are_rendered_on_separate_torrc_lines(tmp_path):
    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")
    manager = TorManager(
        TorSettings(
            executable=executable,
            bridges_enabled=True,
            bridges=(
                "obfs4 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc "
                'Bridge "[2001:db8::12]:443" A1B2C3D4E5F60718293A4B5C6D7E8F9012345678'
            ),
            data_directory=tmp_path / "state",
        )
    )
    bridge_lines = [
        line for line in manager.render_torrc().splitlines()
        if line.startswith("Bridge ")
    ]
    assert bridge_lines == [
        "Bridge obfs4 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 cert=abc",
        "Bridge [2001:db8::12]:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678",
    ]


def test_client_transport_plugin_path_is_not_torrc_quoted(tmp_path):
    path = tmp_path / "lyrebird.exe"
    assert TorManager._transport_exec_path(path) == str(path)
    assert not TorManager._transport_exec_path(path).startswith('"')
    assert not TorManager._transport_exec_path(path).endswith('"')


def test_bootstrap_progress_parser_reads_tor_log_notice_formats():
    assert TorManager._parse_bootstrap_log_line(
        "[notice] Bootstrapped 0% (starting): Starting"
    ) == (0, "Starting")
    assert TorManager._parse_bootstrap_log_line(
        '[notice] Bootstrapped 10% (conn_done): Connected to a relay'
    ) == (10, "Connected to a relay")
    assert TorManager._parse_bootstrap_log_line(
        'NOTICE BOOTSTRAP PROGRESS=12 TAG=conn_done SUMMARY="Connected to a relay"'
    ) == (12, "Connected to a relay")
    assert TorManager._parse_bootstrap_log_line("[warn] Bridge connection failed") is None


def test_active_bridge_fingerprints_only_include_first_hop_of_built_circuits(tmp_path):
    from types import SimpleNamespace

    fingerprint = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    not_built = "B1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    manager = TorManager(
        TorSettings(
            executable=tmp_path / "tor",
            data_directory=tmp_path / "state",
            bridges_enabled=True,
            bridges=f"webtunnel [2001:db8::12]:443 {fingerprint} url=https://bridge.example/ ver=0.0.1",
        )
    )
    manager.state = TorState.READY
    manager._controller = SimpleNamespace(get_circuits=lambda: [
        SimpleNamespace(status="BUILT", path=[(f"${fingerprint}~Bridge", "Bridge"), ("C" * 40, "middle")]),
        SimpleNamespace(status="LAUNCHED", path=[(f"${not_built}~Other", "Other")]),
        SimpleNamespace(status="BUILT", path=[]),
    ])

    assert manager.get_active_bridge_fingerprints() == frozenset({fingerprint})

    manager.settings = TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "state",
        bridges_enabled=False,
    )
    assert manager.get_active_bridge_fingerprints() == frozenset()


def test_bridge_settings_can_override_tor_log_path(tmp_path):
    log_path = tmp_path / "probe.log"
    manager = TorManager(
        TorSettings(
            executable=tmp_path / "tor",
            data_directory=tmp_path / "state",
            log_path=log_path,
        )
    )
    assert manager.log_path == log_path


def test_stop_without_owned_process_is_idempotent():
    manager = TorManager(TorSettings(executable="/missing/tor", data_directory="/tmp/torproxy-test-state"))
    manager.stop()
    assert manager.state is TorState.STOPPED



def test_early_startup_exit_reports_recent_tor_log_details(tmp_path):
    manager = TorManager(
        TorSettings(
            executable=tmp_path / "tor",
            socks_port=19050,
            control_port=19051,
            data_directory=tmp_path / "state" / "tor",
        )
    )
    manager.log_path = tmp_path / "logs" / "tor.log"
    manager.log_path.parent.mkdir(parents=True)
    manager.log_path.write_text(
        "old detail that should fall outside the bounded tail\n"
        "[warn] Opening Control listener failed\n"
        "[err] Could not bind to 127.0.0.1:19051: Address already in use\n",
        encoding="utf-8",
    )
    manager._log_start_offset = 0

    detail = manager._recent_tor_log_detail(max_lines=2)
    assert "Tor log" in detail
    assert "Opening Control listener failed" in detail
    assert "Address already in use" in detail
    assert "old detail that should fall outside the bounded tail" not in detail


def test_bridge_config_validation_error_uses_manager_settings_not_undefined_name(tmp_path):
    from types import SimpleNamespace

    executable = tmp_path / "tor.exe"
    executable.write_text("fake tor", encoding="utf-8")
    executable.chmod(executable.stat().st_mode | 0o111)
    settings = TorSettings(
        executable=executable,
        bridges_enabled=True,
        bridges='Bridge "[2001:db8::12]:443" A1B2C3D4E5F60718293A4B5C6D7E8F9012345678',
        data_directory=tmp_path / "state",
        socks_port=19750,
        control_port=19751,
    )

    def fake_run(command, **_kwargs):
        assert "--verify-config" in command
        return SimpleNamespace(
            returncode=1,
            stdout=(
                '[warn] Bridge line did not parse.\n'
                '[err] Reading config failed--see warnings above.\n'
            ),
        )

    manager = TorManager(settings, run_factory=fake_run)
    with pytest.raises(TorManagerError, match="Tor rejected one of the configured Bridge records"):
        manager.start()


def test_bridge_input_shape_diagnostic_hides_bridge_secrets():
    fingerprint = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678"
    source = (
        "webtunnel 192.0.2.10:443 " + fingerprint +
        " url=https://bridge.example/secret ver=0.0.1"
    )
    summary = TorManager._bridge_input_shape_diagnostics(source)
    assert "item 1 (webtunnel)" in summary
    assert "bare-token length=40 hex=True" in summary
    assert "url,ver" in summary
    assert fingerprint not in summary
    assert "192.0.2.10" not in summary
    assert "/secret" not in summary


def test_bridge_digest_length_error_has_specific_actionable_message(tmp_path):
    from types import SimpleNamespace

    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir()
    executable.write_text("fake tor", encoding="utf-8")
    executable.chmod(executable.stat().st_mode | 0o111)
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")
    settings = TorSettings(
        executable=executable,
        bridges_enabled=True,
        bridges=(
            "webtunnel 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 "
            "url=https://bridge.example/ ver=0.0.1"
        ),
        data_directory=tmp_path / "state",
        socks_port=19760,
        control_port=19761,
    )

    def fake_run(_command, **_kwargs):
        return SimpleNamespace(
            returncode=1,
            stdout="[warn] Key digest for Bridge is wrong length.\n"
                   "[err] Bridge line did not parse.\n",
        )

    manager = TorManager(settings, run_factory=fake_run)
    with pytest.raises(TorManagerError, match="identity fingerprint because its digest has the wrong length"):
        manager.start()


def test_tor_config_validation_errors_keep_multiple_output_lines(tmp_path):
    output = "[warn] Reading config file\n[err] Invalid value for ControlPort\n"
    detail = TorManager._summarize_process_output(output, max_lines=2)
    assert "Reading config file" in detail
    assert "Invalid value for ControlPort" in detail



def test_bridge_config_validation_error_does_not_raise_name_error(tmp_path, monkeypatch):
    from types import SimpleNamespace

    executable = tmp_path / "tor" / "tor.exe"
    executable.parent.mkdir(parents=True)
    executable.write_text("fake tor", encoding="utf-8")
    executable.chmod(executable.stat().st_mode | 0o111)
    transport_dir = executable.parent / "pluggable_transports"
    transport_dir.mkdir()
    (transport_dir / "lyrebird.exe").write_text("fake transport", encoding="utf-8")

    manager = TorManager(
        TorSettings(
            executable=executable,
            socks_port=19750,
            control_port=19751,
            bridges_enabled=True,
            bridges="webtunnel 192.0.2.10:443 A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1",
            data_directory=tmp_path / "state",
            log_path=tmp_path / "logs" / "tor.log",
        ),
        run_factory=lambda *_args, **_kwargs: SimpleNamespace(
            returncode=1,
            stdout=(
                '[warn] "[2001:db8::10]:443" is not a k=v value.\\n'
                "[warn] Bridge line did not parse.\\n"
            ),
        ),
    )
    monkeypatch.setattr(manager, "_stop_stale_managed_tor_processes", lambda: None)

    with pytest.raises(TorManagerError, match="IPv6 endpoints must be written"):
        manager.start()

    assert "NameError" not in (manager.last_error or "")


def test_data_directory_lock_prevents_two_managers_from_claiming_same_directory(tmp_path):
    data_directory = tmp_path / "tor-state"
    settings = TorSettings(
        executable=tmp_path / "tor",
        socks_port=19150,
        control_port=19151,
        data_directory=data_directory,
    )
    first = TorManager(settings)
    second = TorManager(settings)

    first._acquire_data_directory_lock()
    try:
        with pytest.raises(TorManagerError, match="already owns data directory"):
            second._acquire_data_directory_lock()
    finally:
        first._release_data_directory_lock()

    # A clean release makes the directory available for the next connection.
    second._acquire_data_directory_lock()
    second._release_data_directory_lock()


def test_data_directory_lock_reports_other_process_and_cleans_up_after_stop(tmp_path, monkeypatch):
    manager = TorManager(
        TorSettings(
            executable=tmp_path / "tor",
            socks_port=19250,
            control_port=19251,
            data_directory=tmp_path / "tor-state",
        )
    )
    manager._acquire_data_directory_lock()
    manager.stop()
    another = TorManager(manager.settings)
    another._acquire_data_directory_lock()
    another._release_data_directory_lock()



def test_stale_tor_cleanup_targets_only_process_using_exact_managed_torrc(tmp_path, monkeypatch):
    manager = TorManager(
        TorSettings(
            executable=tmp_path / "bundles" / "tor.exe",
            socks_port=19350,
            control_port=19351,
            data_directory=tmp_path / "managed" / "tor-state",
        )
    )

    class FakeProcess:
        def __init__(self, pid, name, cmdline):
            self.pid = pid
            self.info = {"pid": pid, "name": name, "cmdline": cmdline, "exe": cmdline[0]}
            self.terminated = False
            self.killed = False

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True

    stale = FakeProcess(
        4567,
        "tor.exe",
        [str(manager.settings.executable), "-f", str(manager.torrc_path)],
    )
    unrelated = FakeProcess(
        4568,
        "tor.exe",
        [str(manager.settings.executable), "-f", str(tmp_path / "other-torrc")],
    )
    other_bundle = FakeProcess(
        4569,
        "tor.exe",
        [str(tmp_path / "old-bundle" / "tor.exe"), "-f", str(manager.torrc_path)],
    )
    monkeypatch.setattr(
        tor_manager_module.psutil,
        "process_iter",
        lambda _attrs: [stale, unrelated, other_bundle],
    )
    monkeypatch.setattr(
        tor_manager_module.psutil,
        "wait_procs",
        lambda processes, timeout: (list(processes), []),
    )

    manager._stop_stale_managed_tor_processes()

    assert stale.terminated is True
    assert stale.killed is False
    assert unrelated.terminated is False
    assert unrelated.killed is False
    # A previous TorProxy bundle may still be running after an update; the
    # dedicated torrc, not the currently selected bundle path, establishes ownership.
    assert other_bundle.terminated is True
    assert other_bundle.killed is False



def test_linux_kill_switch_requires_a_dedicated_cgroup_callback(tmp_path):
    with pytest.raises(TorManagerError, match="cgroup isolation"):
        TorSettings(
            executable=tmp_path / "tor",
            data_directory=tmp_path / "state",
            isolate_in_cgroup=True,
        )

    def callback(_cgroup_id, _level):
        return None
    if tor_manager_module.os.name == "nt":
        with pytest.raises(TorManagerError, match="cgroup isolation"):
            TorSettings(
                executable=tmp_path / "tor",
                data_directory=tmp_path / "state",
                isolate_in_cgroup=True,
                cgroup_callback=callback,
            )
        return

    settings = TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "state",
        isolate_in_cgroup=True,
        cgroup_callback=callback,
    )
    assert settings.isolate_in_cgroup is True


def test_failed_forced_shutdown_keeps_process_owned_and_data_directory_locked(tmp_path, monkeypatch):
    from subprocess import TimeoutExpired

    executable = tmp_path / "tor.exe"
    executable.write_text("fake")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19060,
        control_port=19061,
        data_directory=tmp_path / "state" / "tor",
    ))

    class StuckProcess:
        pid = 12345
        returncode = None

        def poll(self):
            return None

        def terminate(self):
            pass

        def kill(self):
            pass

        def wait(self, timeout=None):
            raise TimeoutExpired("tor.exe", timeout)

    process = StuckProcess()
    manager.process = process
    release_calls = []
    monkeypatch.setattr(manager, "_release_data_directory_lock", lambda: release_calls.append(True))

    with pytest.raises(TorManagerError, match="did not exit after graceful termination"):
        manager.stop()

    assert manager.process is process
    assert manager.state is TorState.FAILED
    assert release_calls == []



def test_force_stop_kills_the_managed_tor_child_without_graceful_wait(tmp_path):
    executable = tmp_path / "tor.exe"
    executable.write_text("fake", encoding="utf-8")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19750,
        control_port=19751,
        data_directory=tmp_path / "state" / "force-stop",
    ))

    class KillableProcess:
        pid = 54321

        def __init__(self):
            self.returncode = None
            self.killed = False

        def poll(self):
            return self.returncode

        def terminate(self):
            raise AssertionError("Force stop must not wait for graceful termination")

        def kill(self):
            self.killed = True
            self.returncode = -9

        def wait(self, timeout=None):
            assert timeout == 2
            return self.returncode

    child = KillableProcess()
    manager.process = child
    manager.state = TorState.READY

    manager.force_stop()

    assert child.killed is True
    assert manager.process is None
    assert manager.state is TorState.STOPPED



def test_tor_process_identity_is_persisted_and_rejects_reused_pid(tmp_path, monkeypatch):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text("fake tor", encoding="utf-8")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19180,
        control_port=19181,
        data_directory=tmp_path / "tor-state",
    ))
    manager.data_directory.mkdir(parents=True)
    manager.torrc_path.write_text("SocksPort 19180\\n", encoding="utf-8")

    class FakeProcess:
        created = 100.0

        def __init__(self, pid):
            self.pid = pid

        def is_running(self):
            return True

        def status(self):
            return "running"

        def create_time(self):
            return self.created

        def exe(self):
            return str(executable)

        def cmdline(self):
            return [str(executable), "-f", str(manager.torrc_path)]

    monkeypatch.setattr(tor_manager_module.psutil, "Process", FakeProcess)
    manager._persist_process_identity(54321)

    identity = manager.process_identity_snapshot()
    assert identity["pid"] == 54321
    assert identity["alive"] is True
    assert identity["verified"] is True
    record = json.loads(manager.process_state_path.read_text(encoding="utf-8"))
    assert record["torrc"] == manager._normalized_process_path(manager.torrc_path)
    if os.name != "nt":
        assert manager.process_state_path.stat().st_mode & 0o777 == 0o600

    # A recycled numeric PID must not be mistaken for the previous Tor child.
    FakeProcess.created = 105.0
    identity = manager.process_identity_snapshot()
    assert identity["alive"] is True
    assert identity["verified"] is False
    assert identity["identity_unverifiable"] is True



def test_tor_process_stop_refuses_to_signal_live_pid_when_identity_is_unreadable(tmp_path, monkeypatch):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    executable.write_text("fake tor", encoding="utf-8")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19182,
        control_port=19183,
        data_directory=tmp_path / "tor-state",
    ))
    manager.data_directory.mkdir(parents=True)
    manager.torrc_path.write_text("SocksPort 19182\\n", encoding="utf-8")

    class OwnedProcess:
        def __init__(self, _pid):
            self.pid = 54322
        def is_running(self):
            return True
        def status(self):
            return "running"
        def create_time(self):
            return 100.0
        def exe(self):
            return str(executable)
        def cmdline(self):
            return [str(executable), "-f", str(manager.torrc_path)]

    monkeypatch.setattr(tor_manager_module.psutil, "Process", OwnedProcess)
    manager._persist_process_identity(54322)

    class PermissionDeniedProcess:
        def __init__(self, _pid):
            self.pid = 54322
        def is_running(self):
            return True
        def create_time(self):
            return 100.0
        def status(self):
            raise tor_manager_module.psutil.AccessDenied(pid=54322)
        def terminate(self):
            raise AssertionError("An unverified PID must never be signalled.")

    monkeypatch.setattr(tor_manager_module.psutil, "Process", PermissionDeniedProcess)
    assert manager.process_identity_snapshot()["identity_unverifiable"] is True
    with pytest.raises(TorManagerError, match="cannot be verified"):
        manager._stop_recorded_process()
    assert manager.process_state_path.is_file()


def test_recycled_tor_pid_is_not_terminated_and_ownership_record_is_retained(tmp_path, monkeypatch):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    executable.write_text("fake tor", encoding="utf-8")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19184,
        control_port=19185,
        data_directory=tmp_path / "tor-state",
    ))
    manager.data_directory.mkdir(parents=True)
    manager.torrc_path.write_text("SocksPort 19184\\n", encoding="utf-8")

    class ReusedProcess:
        def __init__(self, _pid):
            self.pid = 54323
            self.terminated = False
        def is_running(self):
            return True
        def status(self):
            return "running"
        def create_time(self):
            return 100.0
        def exe(self):
            return str(executable)
        def cmdline(self):
            return [str(executable), "-f", str(manager.torrc_path)]
        def terminate(self):
            self.terminated = True

    process = ReusedProcess(54323)
    monkeypatch.setattr(tor_manager_module.psutil, "Process", lambda _pid: process)
    manager._persist_process_identity(54323)
    process.create_time = lambda: 105.0

    with pytest.raises(TorManagerError, match="identity differs"):
        manager._stop_recorded_process()

    assert process.terminated is False
    assert manager.process_state_path.is_file()



def test_tor_process_identity_persists_systemd_scope_and_cgroup_metadata(tmp_path, monkeypatch):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    executable.write_text("fake tor", encoding="utf-8")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19186,
        control_port=19187,
        data_directory=tmp_path / "tor-state",
    ))
    manager.data_directory.mkdir(parents=True)
    manager.torrc_path.write_text("SocksPort 19186\\n", encoding="utf-8")
    manager._scope_unit = "torproxy-tor-0123456789ab.scope"
    manager._tor_cgroup_id = 56789
    manager._tor_cgroup_level = 3

    class FakeProcess:
        def __init__(self, _pid):
            self.pid = 54324
        def is_running(self):
            return True
        def status(self):
            return "running"
        def create_time(self):
            return 100.0
        def exe(self):
            return str(executable)
        def cmdline(self):
            return [str(executable), "-f", str(manager.torrc_path)]

    monkeypatch.setattr(tor_manager_module.psutil, "Process", FakeProcess)
    manager._persist_process_identity(54324)
    record = json.loads(manager.process_state_path.read_text(encoding="utf-8"))
    assert record["scope_unit"] == "torproxy-tor-0123456789ab.scope"
    assert record["cgroup_id"] == 56789
    assert record["cgroup_level"] == 3
    assert manager._read_process_identity() == record

    # A malformed or foreign systemd scope must invalidate the whole record.
    record["scope_unit"] = "unrelated-user-service.scope"
    manager.process_state_path.write_text(json.dumps(record), encoding="utf-8")
    assert manager._read_process_identity() is None


def test_orphan_recovery_releases_a_lock_retained_by_an_earlier_failed_stop(tmp_path, monkeypatch):
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "tor-state",
    ))
    manager._data_directory_lock_handle = object()
    manager._locked_data_directory = "owned"
    record = {
        "scope_unit": "torproxy-tor-0123456789ab.scope",
        "cgroup_id": 12345,
        "cgroup_level": 2,
    }
    monkeypatch.setattr(manager, "_read_process_identity", lambda: record)
    monkeypatch.setattr(manager, "_stop_stale_managed_tor_processes", lambda: None)
    monkeypatch.setattr(manager, "_recorded_tor_process", lambda: None)
    monkeypatch.setattr(manager, "_process_identity_unverifiable", lambda: False)
    stopped = []

    def fake_terminate(*, force=False):
        stopped.append((manager._scope_unit, manager._tor_cgroup_id, manager._tor_cgroup_level, force))
        manager._scope_unit = None
        manager._tor_cgroup_id = None
        manager._tor_cgroup_level = None

    released = []
    def fake_release():
        released.append(True)
        manager._data_directory_lock_handle = None
        manager._locked_data_directory = None

    monkeypatch.setattr(manager, "_terminate_process", fake_terminate)
    monkeypatch.setattr(manager, "_release_data_directory_lock", fake_release)

    manager._stop_orphaned_process()

    assert stopped == [("torproxy-tor-0123456789ab.scope", 12345, 2, False)]
    assert released == [True]
    assert manager._data_directory_lock_handle is None



def test_concurrent_tor_termination_is_serialized(tmp_path):
    import threading
    import time

    manager = TorManager(TorSettings(
        executable=tmp_path / "tor.exe",
        socks_port=19188,
        control_port=19189,
        data_directory=tmp_path / "tor-state",
    ))
    entered_terminate = threading.Event()
    release_wait = threading.Event()

    class BlockingProcess:
        pid = 76543

        def __init__(self):
            self.returncode = None
            self.terminate_calls = 0
            self.wait_calls = 0

        def poll(self):
            return self.returncode

        def terminate(self):
            self.terminate_calls += 1
            entered_terminate.set()

        def wait(self, timeout=None):
            self.wait_calls += 1
            assert release_wait.wait(timeout=3)
            self.returncode = 0
            return 0

    child = BlockingProcess()
    manager.process = child
    first_errors = []
    second_errors = []
    first = threading.Thread(
        target=lambda: _capture_tor_error(manager._terminate_process, first_errors)
    )
    second = threading.Thread(
        target=lambda: _capture_tor_error(manager._terminate_process, second_errors)
    )

    first.start()
    assert entered_terminate.wait(timeout=2)
    second.start()
    time.sleep(0.05)
    assert child.terminate_calls == 1

    release_wait.set()
    first.join(timeout=2)
    second.join(timeout=2)
    assert not first.is_alive()
    assert not second.is_alive()
    assert not first_errors
    assert not second_errors
    assert child.terminate_calls == 1
    assert manager.process is None


def _capture_tor_error(operation, errors):
    try:
        operation()
    except Exception as exc:
        errors.append(exc)



def test_stop_during_popen_never_leaves_a_late_tor_child(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace

    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text("fake tor", encoding="utf-8")
    if os.name != "nt":
        executable.chmod(0o700)
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19190,
        control_port=19191,
        startup_timeout_seconds=2,
        data_directory=tmp_path / "tor-state",
    ))

    entered_popen = threading.Event()
    release_popen = threading.Event()
    child = SimpleNamespace(
        pid=76544,
        returncode=None,
        terminate=lambda: setattr(child, "returncode", 0),
        kill=lambda: setattr(child, "returncode", -9),
        poll=lambda: child.returncode,
        wait=lambda timeout=None: child.returncode,
    )
    def verify_config(*_args, **_kwargs):
        return SimpleNamespace(returncode=0, stdout="")

    def blocking_popen(*_args, **_kwargs):
        entered_popen.set()
        assert release_popen.wait(timeout=3)
        return child

    manager._run_factory = verify_config
    manager._popen_factory = blocking_popen
    manager._persist_process_identity = lambda _pid: None

    start_errors = []
    stop_errors = []

    def start():
        try:
            manager.start()
        except Exception as exc:
            start_errors.append(exc)

    def stop():
        try:
            manager.stop()
        except Exception as exc:
            stop_errors.append(exc)

    starter = threading.Thread(target=start)
    starter.start()
    assert entered_popen.wait(timeout=2)

    stopper = threading.Thread(target=stop)
    stopper.start()
    deadline = time.monotonic() + 2
    while not manager._stop_requested.is_set() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert manager._stop_requested.is_set()

    release_popen.set()
    starter.join(timeout=3)
    stopper.join(timeout=3)
    assert not starter.is_alive()
    assert not stopper.is_alive()
    assert start_errors
    assert getattr(start_errors[0], "expected_cancellation", False) is True
    assert not stop_errors
    assert child.returncode is not None
    assert manager.process is None
    assert manager.state is TorState.STOPPED
    assert manager._data_directory_lock_handle is None



def test_tor_start_is_rejected_while_a_stop_request_is_in_progress(tmp_path, monkeypatch):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    executable.parent.mkdir(parents=True, exist_ok=True)
    executable.write_text("fake tor", encoding="utf-8")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19192,
        control_port=19193,
        data_directory=tmp_path / "tor-state",
    ))
    manager._stop_requests = 1

    with pytest.raises(TorManagerError, match="stop operation is still in progress"):
        manager.start()

    assert manager.process is None
    assert manager._stop_requests == 1



def test_tor_pid_reuse_never_falls_back_to_torrc_process_scan(tmp_path, monkeypatch):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    executable.write_text("fake tor", encoding="utf-8")
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=19182,
        control_port=19183,
        data_directory=tmp_path / "tor-state",
    ))
    manager.data_directory.mkdir(parents=True)
    manager.torrc_path.write_text("SocksPort 19182\\n", encoding="utf-8")

    class FakeProcess:
        created = 100.0

        def __init__(self, pid):
            self.pid = pid

        def is_running(self):
            return True

        def status(self):
            return "running"

        def create_time(self):
            return self.created

        def exe(self):
            return str(executable)

        def cmdline(self):
            return [str(executable), "-f", str(manager.torrc_path)]

        def terminate(self):
            raise AssertionError("A PID-reused process must never be terminated")

    monkeypatch.setattr(tor_manager_module.psutil, "Process", FakeProcess)
    manager._persist_process_identity(54322)
    FakeProcess.created = 105.0

    def forbidden_scan(*_args, **_kwargs):
        raise AssertionError("A saved PID conflict must not trigger the legacy torrc scan")

    monkeypatch.setattr(tor_manager_module.psutil, "process_iter", forbidden_scan)

    identity = manager.process_identity_snapshot()
    assert identity["alive"] is True
    assert identity["verified"] is False
    assert identity["identity_unverifiable"] is True

    with pytest.raises(TorManagerError, match="complete identity"):
        manager._stop_stale_managed_tor_processes()
    with pytest.raises(TorManagerError, match="complete identity"):
        manager._stop_orphaned_process()
    assert manager._data_directory_lock_handle is not None
    manager._release_data_directory_lock()



def test_tor_process_identity_requires_config_to_follow_tor_config_flag(tmp_path):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    manager = TorManager(TorSettings(
        executable=executable,
        data_directory=tmp_path / "tor-state",
    ))
    assert manager._command_uses_torrc(
        [str(executable), "-f", str(manager.torrc_path)],
        manager.torrc_path,
    )
    assert manager._command_uses_torrc(
        [str(executable), "--torrc=" + str(manager.torrc_path)],
        manager.torrc_path,
    )
    assert not manager._command_uses_torrc(
        [str(executable), "--log-file", str(manager.torrc_path)],
        manager.torrc_path,
    )
    assert not manager._command_uses_torrc(
        [str(executable), str(manager.torrc_path)],
        manager.torrc_path,
    )



def test_malformed_tor_identity_record_blocks_legacy_process_scan(tmp_path, monkeypatch):
    executable = tmp_path / ("tor.exe" if os.name == "nt" else "tor")
    manager = TorManager(TorSettings(
        executable=executable,
        data_directory=tmp_path / "tor-state",
    ))
    manager.data_directory.mkdir(parents=True)
    manager.torrc_path.write_text("SocksPort 19194\\n", encoding="utf-8")
    manager.process_state_path.write_text(
        json.dumps({"schema": 1, "pid": 54325, "create_time": float("nan")}),
        encoding="utf-8",
    )

    def forbidden_scan(*_args, **_kwargs):
        raise AssertionError("Malformed saved identity must not trigger a legacy process scan")

    monkeypatch.setattr(tor_manager_module.psutil, "process_iter", forbidden_scan)

    snapshot = manager.process_identity_snapshot()
    assert snapshot["alive"] is True
    assert snapshot["verified"] is False
    assert snapshot["identity_unverifiable"] is True
    with pytest.raises(TorManagerError, match="malformed or unreadable"):
        manager._stop_stale_managed_tor_processes()
    with pytest.raises(TorManagerError, match="malformed or unreadable"):
        manager._stop_recorded_process()
    assert manager.process_state_path.is_file()



def test_tor_owned_transport_children_are_terminated_and_force_escalated(monkeypatch, tmp_path):
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor.exe",
        data_directory=tmp_path / "state" / "tor-children",
    ))

    class FakeChild:
        def __init__(self, pid):
            self.pid = pid
            self.alive = True
            self.terminated = False
            self.killed = False

        def is_running(self):
            return self.alive

        def status(self):
            return "running"

        def terminate(self):
            self.terminated = True
            # Simulate a managed transport that ignores graceful shutdown.

        def kill(self):
            self.killed = True
            self.alive = False

    child = FakeChild(98765)

    def fake_wait_procs(processes, timeout):
        alive = [process for process in processes if process.alive]
        gone = [process for process in processes if not process.alive]
        return gone, alive

    monkeypatch.setattr(tor_manager_module.psutil, "wait_procs", fake_wait_procs)

    manager._stop_owned_descendants([child], force=False)

    assert child.terminated is True
    assert child.killed is True
    assert child.alive is False


def test_force_stop_kills_tracked_tor_children_without_graceful_wait(monkeypatch, tmp_path):
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor.exe",
        data_directory=tmp_path / "state" / "tor-child-force",
    ))

    class FakeChild:
        pid = 98766
        alive = True
        killed = False
        terminated = False

        def is_running(self):
            return self.alive

        def status(self):
            return "running"

        def terminate(self):
            self.terminated = True

        def kill(self):
            self.killed = True
            self.alive = False

    child = FakeChild()
    monkeypatch.setattr(
        tor_manager_module.psutil,
        "wait_procs",
        lambda processes, timeout: (
            [process for process in processes if not process.alive],
            [process for process in processes if process.alive],
        ),
    )

    manager._stop_owned_descendants([child], force=True)

    assert child.killed is True
    assert child.terminated is False
    assert child.alive is False



def test_tor_start_is_idempotent_when_verified_child_outlives_systemd_launcher(tmp_path, monkeypatch):
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "tor-state",
    ))
    manager.state = TorState.READY

    class ExitedSystemdLauncher:
        pid = 54321

        def poll(self):
            return 0

    manager.process = ExitedSystemdLauncher()
    manager.process_identity_snapshot = lambda: {
        "pid": 54322,
        "alive": True,
        "verified": True,
    }

    def should_not_start():
        raise AssertionError("A second Tor process must not be launched")

    monkeypatch.setattr(manager, "_stop_orphaned_process", should_not_start)
    monkeypatch.setattr(manager, "_acquire_data_directory_lock", should_not_start)

    manager.start()

    assert manager.state is TorState.READY


def test_tor_start_refuses_a_live_unverified_pid_without_reusing_data_directory(tmp_path, monkeypatch):
    manager = TorManager(TorSettings(
        executable=tmp_path / "tor",
        data_directory=tmp_path / "tor-state",
    ))
    manager.state = TorState.READY

    class ExitedSystemdLauncher:
        pid = 54331

        def poll(self):
            return 0

    manager.process = ExitedSystemdLauncher()
    manager.process_identity_snapshot = lambda: {
        "pid": 54332,
        "alive": True,
        "verified": False,
        "identity_unverifiable": True,
    }

    def should_not_reuse():
        raise AssertionError("An unverified PID must not be replaced")

    monkeypatch.setattr(manager, "_stop_orphaned_process", should_not_reuse)
    monkeypatch.setattr(manager, "_acquire_data_directory_lock", should_not_reuse)

    with pytest.raises(TorManagerError, match="identity cannot be verified"):
        manager.start()



def test_builtin_snowflake_renders_verified_transport_and_bridge_in_managed_torrc(tmp_path):
    tor_directory = tmp_path / "bundle" / "tor"
    transport_directory = tor_directory / "pluggable_transports"
    transport_directory.mkdir(parents=True)
    executable = tor_directory / ("tor.exe" if os.name == "nt" else "tor")
    executable.write_text("fake tor", encoding="utf-8")
    transport = transport_directory / ("lyrebird.exe" if os.name == "nt" else "lyrebird")
    transport.write_text("fake lyrebird", encoding="utf-8")
    if os.name != "nt":
        executable.chmod(0o700)
        transport.chmod(0o700)

    bridge = (
        "snowflake 192.0.2.3:80 "
        "fingerprint=2B280B23E1107BB62ABFC40DDCC8824814F80A72 "
        "url=https://bridge.example/ fronts=cdn.example"
    )
    descriptor = BuiltinBridge(
        transport="snowflake",
        records=(bridge,),
        executable=transport,
        protocols="snowflake",
        arguments=(),
    )
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=0,
        control_port=19660,
        data_directory=tmp_path / "builtin-state",
        bridges_enabled=True,
        bridges="",
        bridge_mode="builtin",
        builtin_bridge="snowflake",
        builtin_bridge_config=descriptor,
    ))

    torrc = manager.render_torrc()

    assert "UseBridges 1" in torrc
    assert f"ClientTransportPlugin snowflake exec {transport}" in torrc
    assert "Bridge " + bridge in torrc
    assert "Bridge obfs4 " not in torrc


def test_builtin_meek_fails_closed_when_no_verified_preset_is_available(tmp_path, monkeypatch):
    from torproxy.builtin_bridges import BuiltinBridgeError
    import torproxy.tor_manager as manager_module

    executable = tmp_path / "tor"
    executable.write_text("fake tor", encoding="utf-8")
    monkeypatch.setattr(
        manager_module,
        "load_builtin_bridge",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            BuiltinBridgeError("Built-in Meek is unavailable: this bundle does not ship that preset.")
        ),
    )
    manager = TorManager(TorSettings(
        executable=executable,
        socks_port=0,
        control_port=19661,
        data_directory=tmp_path / "meek-state",
        bridges_enabled=True,
        bridge_mode="builtin",
        builtin_bridge="meek",
    ))

    with pytest.raises(TorManagerError, match="Built-in Meek is unavailable"):
        manager.render_torrc()
