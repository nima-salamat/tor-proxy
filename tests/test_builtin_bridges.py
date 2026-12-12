from __future__ import annotations

import hashlib
import io
import json
import os
import tarfile
from pathlib import Path

import pytest

import updater
from torproxy.builtin_bridges import BuiltinBridgeError, load_builtin_bridge


FINGERPRINT = "2B280B23E1107BB62ABFC40DDCC8824814F80A72"


def _make_bundle(tmp_path: Path, *, preset_records: dict, plugin_map: dict):
    root = tmp_path / "tor-expert-bundle-linux-x86_64-test"
    tor = root / "tor"
    plugin_dir = tor / "pluggable_transports"
    plugin_dir.mkdir(parents=True)
    executable = tor / ("tor.exe" if os.name == "nt" else "tor")
    executable.write_bytes(b"fake tor binary")
    executable.chmod(0o700)
    transport_name = "lyrebird.exe" if os.name == "nt" else "lyrebird"
    transport = plugin_dir / transport_name
    transport.write_bytes(b"fake lyrebird binary")
    transport.chmod(0o700)

    manifest = {
        "recommendedDefault": "obfs4",
        "transports": {},
        "pluggableTransports": plugin_map,
        "bridges": preset_records,
    }
    archive_path = root.with_name(root.name + ".tar.gz")
    with tarfile.open(archive_path, "w:gz") as archive:
        for name, payload in (
            ("tor/pluggable_transports/pt_config.json", json.dumps(manifest).encode("utf-8")),
            (f"tor/pluggable_transports/{transport_name}", b"fake lyrebird binary"),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    return root, executable, transport, digest


def test_load_builtin_snowflake_from_verified_expert_bundle(tmp_path, monkeypatch):
    bridge = (
        "snowflake 192.0.2.3:80 "
        f"fingerprint={FINGERPRINT} url=https://bridge.example/ fronts=cdn.example"
    )
    _root, executable, transport, digest = _make_bundle(
        tmp_path,
        preset_records={"snowflake": [bridge]},
        plugin_map={
            "lyrebird": (
                "ClientTransportPlugin meek_lite,obfs2,obfs3,obfs4,scramblesuit,webtunnel "
                f"exec ./TorBrowser/Tor/PluggableTransports/{transport_name}"
            ),
            "snowflake": (
                f"ClientTransportPlugin snowflake exec ./TorBrowser/Tor/PluggableTransports/{transport_name}"
            ),
        },
    )
    monkeypatch.setattr(updater, "release_bundle_archive_digest", lambda _root: digest)

    result = load_builtin_bridge(executable, "snowflake")

    assert result.transport == "snowflake"
    assert result.records == (bridge,)
    assert result.executable == transport
    assert result.protocols == "snowflake"


def test_meek_ignores_empty_legacy_alias_when_a_valid_alias_exists(tmp_path, monkeypatch):
    bridge = (
        "meek_lite 192.0.2.7:443 "
        f"fingerprint={FINGERPRINT} url=https://meek.example/ front=cdn.example"
    )
    _root, executable, _transport, digest = _make_bundle(
        tmp_path,
        preset_records={"meek-azure": [], "meek": [bridge]},
        plugin_map={
            "meek": (
                f"ClientTransportPlugin meek_lite exec ./TorBrowser/Tor/PluggableTransports/{transport_name}"
            )
        },
    )
    monkeypatch.setattr(updater, "release_bundle_archive_digest", lambda _root: digest)

    result = load_builtin_bridge(executable, "meek")

    assert result.transport == "meek_lite"
    assert result.records == (bridge,)


def test_builtin_meek_fails_closed_when_the_bundle_has_no_meek_preset(tmp_path, monkeypatch):
    bridge = (
        "snowflake 192.0.2.3:80 "
        f"fingerprint={FINGERPRINT} url=https://bridge.example/ fronts=cdn.example"
    )
    _root, executable, _transport, digest = _make_bundle(
        tmp_path,
        preset_records={"snowflake": [bridge]},
        plugin_map={
            "snowflake": (
                f"ClientTransportPlugin snowflake exec ./TorBrowser/Tor/PluggableTransports/{transport_name}"
            )
        },
    )
    monkeypatch.setattr(updater, "release_bundle_archive_digest", lambda _root: digest)

    with pytest.raises(BuiltinBridgeError, match="does not ship that preset"):
        load_builtin_bridge(executable, "meek")
