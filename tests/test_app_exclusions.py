from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from torproxy import app_exclusions


def _executable(tmp_path: Path, name: str = "sample-app") -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    path = tmp_path / f"{name}{suffix}"
    path.write_text("test executable", encoding="utf-8")
    if os.name != "nt":
        path.chmod(0o700)
    return path


def test_application_exclusions_round_trip_and_keep_independent_modes(tmp_path):
    executable = _executable(tmp_path)
    config_dir = tmp_path / "config"

    added, entries = app_exclusions.upsert_app_exclusion(
        executable,
        bypass_proxy=True,
        bypass_tunnel=False,
        config_dir=config_dir,
    )

    assert added is True
    assert entries == [{
        "path": str(executable.resolve()),
        "bypass_proxy": True,
        "bypass_tunnel": False,
    }]
    assert app_exclusions.load_app_exclusions(config_dir) == entries
    assert app_exclusions.is_app_excluded(executable, "proxy", config_dir) is True
    assert app_exclusions.is_app_excluded(executable, "tunnel", config_dir) is False


def test_application_exclusions_update_and_remove_an_existing_executable(tmp_path):
    executable = _executable(tmp_path)
    config_dir = tmp_path / "config"

    created, _ = app_exclusions.upsert_app_exclusion(
        executable, config_dir=config_dir
    )
    assert created is True

    created, entries = app_exclusions.upsert_app_exclusion(
        executable,
        bypass_proxy=False,
        bypass_tunnel=True,
        config_dir=config_dir,
    )
    assert created is False
    assert len(entries) == 1
    assert entries[0]["bypass_proxy"] is False
    assert entries[0]["bypass_tunnel"] is True

    remaining = app_exclusions.remove_app_exclusion(executable, config_dir)
    assert remaining == []
    assert app_exclusions.load_app_exclusions(config_dir) == []


def test_application_exclusions_reject_relative_paths_and_duplicate_entries(tmp_path):
    with pytest.raises(app_exclusions.ApplicationExclusionError, match="absolute"):
        app_exclusions.save_app_exclusions([{
            "path": "relative-app",
            "bypass_proxy": True,
            "bypass_tunnel": True,
        }], tmp_path / "config")

    executable = _executable(tmp_path)
    entry = {
        "path": str(executable.resolve()),
        "bypass_proxy": True,
        "bypass_tunnel": True,
    }
    with pytest.raises(app_exclusions.ApplicationExclusionError, match="more than once"):
        app_exclusions.save_app_exclusions(
            [entry, dict(entry)], tmp_path / "config"
        )


def test_application_exclusion_file_is_private_on_posix(tmp_path):
    if os.name == "nt":
        pytest.skip("POSIX file permissions are not available on Windows.")
    executable = _executable(tmp_path)
    config_dir = tmp_path / "config"
    app_exclusions.save_app_exclusions([{
        "path": str(executable),
        "bypass_proxy": True,
        "bypass_tunnel": True,
    }], config_dir)
    mode = app_exclusions.app_exclusions_path(config_dir).stat().st_mode & 0o777
    assert mode == 0o600


def test_saving_proxy_exclusion_notifies_live_listeners_only_when_proxy_flag_changes(tmp_path):
    executable = _executable(tmp_path, "browser")
    config_dir = tmp_path / "config"

    class Listener:
        def __init__(self):
            self.changed = []

        def app_exclusions_changed(self, paths):
            self.changed.append(tuple(paths))

    listener = Listener()
    app_exclusions.register_exclusion_change_listener(listener)
    entry = {
        "path": str(executable.resolve()),
        "bypass_proxy": True,
        "bypass_tunnel": False,
    }
    try:
        app_exclusions.save_app_exclusions([entry], config_dir)
        assert listener.changed == [(str(executable.resolve()),)]

        # Tunnel-only edits must not reset live HTTP/SOCKS proxy sessions.
        tunnel_only = dict(entry, bypass_tunnel=True)
        app_exclusions.save_app_exclusions([tunnel_only], config_dir)
        assert len(listener.changed) == 1

        # Turning proxy bypass off notifies the active proxy listeners as well.
        disabled = dict(tunnel_only, bypass_proxy=False)
        app_exclusions.save_app_exclusions([disabled], config_dir)
        assert listener.changed[-1] == (str(executable.resolve()),)
    finally:
        app_exclusions.unregister_exclusion_change_listener(listener)


def test_proxy_client_resolution_matches_live_socket_of_selected_process(tmp_path, monkeypatch):
    executable = _executable(tmp_path, "browser")
    config_dir = tmp_path / "config"
    app_exclusions.save_app_exclusions([{
        "path": str(executable.resolve()),
        "bypass_proxy": True,
        "bypass_tunnel": False,
    }], config_dir)

    client = ("127.0.0.1", 43123)
    server = ("127.0.0.1", 18080)

    class FakeProcess:
        def create_time(self):
            return 123.5

        def net_connections(self, kind="tcp"):
            assert kind == "tcp"
            return [
                SimpleNamespace(
                    status="ESTABLISHED",
                    laddr=client,
                    raddr=server,
                )
            ]

    monkeypatch.setattr(
        app_exclusions,
        "_selected_proxy_processes",
        lambda _wanted: [(FakeProcess(), str(executable.resolve()), 123.5)],
    )

    assert app_exclusions.resolve_proxy_client_executable(
        client, server, config_dir
    ) == str(executable.resolve())


def test_proxy_client_resolution_fails_closed_when_process_socket_is_unavailable(
    tmp_path, monkeypatch
):
    executable = _executable(tmp_path, "browser")
    config_dir = tmp_path / "config"
    app_exclusions.save_app_exclusions([{
        "path": str(executable.resolve()),
        "bypass_proxy": True,
        "bypass_tunnel": False,
    }], config_dir)

    class FakeProcess:
        def create_time(self):
            return 123.5

        def net_connections(self, kind="tcp"):
            raise PermissionError("access denied")

    monkeypatch.setattr(
        app_exclusions,
        "_selected_proxy_processes",
        lambda _wanted: [(FakeProcess(), str(executable.resolve()), 123.5)],
    )

    assert app_exclusions.resolve_proxy_client_executable(
        ("127.0.0.1", 43123), ("127.0.0.1", 18080), config_dir
    ) is None
