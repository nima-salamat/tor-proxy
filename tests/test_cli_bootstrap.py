from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

from torproxy import cli_bootstrap


ROOT = Path(__file__).resolve().parents[1]


def test_no_cache_uses_and_cleans_a_unique_temporary_bytecode_prefix(
    monkeypatch, tmp_path
):
    cache_directory = tmp_path / "torproxy-pycache-test"
    registered_cleanup = []

    def create_cache_directory(*, prefix):
        assert prefix == "torproxy-pycache-"
        cache_directory.mkdir()
        return str(cache_directory)

    def register_cleanup(function, *args, **kwargs):
        registered_cleanup.append((function, args, kwargs))

    monkeypatch.setattr(cli_bootstrap.tempfile, "mkdtemp", create_cache_directory)
    monkeypatch.setattr(cli_bootstrap.atexit, "register", register_cleanup)
    monkeypatch.setattr(
        sys, "argv", ["main.py", "--no-cache", "--keep-this"], raising=False
    )
    monkeypatch.setattr(sys, "pycache_prefix", None, raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    assert cli_bootstrap.configure_cli_options("main.py") is None

    assert sys.argv == ["main.py", "--keep-this"]
    assert sys.pycache_prefix == str(cache_directory)
    assert cache_directory.is_dir()
    assert len(registered_cleanup) == 1

    cleanup, args, kwargs = registered_cleanup[0]
    cleanup(*args, **kwargs)
    assert not cache_directory.exists()


def test_profile_imports_reexecutes_with_cpython_importtime(
    monkeypatch, tmp_path
):
    captured = {}

    def fake_run(command, *, env, check):
        captured["command"] = command
        captured["env"] = env
        captured["check"] = check
        return SimpleNamespace(returncode=7)

    monkeypatch.delenv("TORPROXY_PROFILE_IMPORTS_ACTIVE", raising=False)
    monkeypatch.setattr(cli_bootstrap.subprocess, "run", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        ["main.py", "--profile-imports", "--no-cache", "--keep-this"],
        raising=False,
    )
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    result = cli_bootstrap.configure_cli_options(tmp_path / "main.py")

    assert result == 7
    assert captured["command"][:3] == [sys.executable, "-X", "importtime"]
    assert captured["command"][3] == str((tmp_path / "main.py").resolve())
    assert captured["command"][4:] == ["--no-cache", "--keep-this"]
    assert captured["env"]["TORPROXY_PROFILE_IMPORTS_ACTIVE"] == "1"
    assert captured["check"] is False
    assert sys.argv == ["main.py", "--no-cache", "--keep-this"]


def test_frozen_launch_ignores_source_only_diagnostic_flags(monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["TorProxy.exe", "--no-cache", "--profile-imports"], raising=False
    )
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "pycache_prefix", None, raising=False)
    monkeypatch.delenv("TORPROXY_PROFILE_IMPORTS_ACTIVE", raising=False)

    assert cli_bootstrap.configure_cli_options("main.py") is None

    assert sys.argv == ["TorProxy.exe"]
    assert sys.pycache_prefix is None
    output = capsys.readouterr().err
    assert "source launch" in output
    assert "PyInstaller" in output


def test_main_applies_diagnostics_before_importing_application():
    source = (ROOT / "main.py").read_text(encoding="utf-8")

    configure_position = source.index("configure_cli_options(__file__)")
    application_import_position = source.index("from torproxy.application import main")

    assert configure_position < application_import_position
