"""Offline tests for Linux desktop-entry and hicolor icon registration."""

import os
from pathlib import Path

import pytest

import torproxy.desktop_integration as integration


pytestmark = pytest.mark.skipif(
    os.name != "posix",
    reason="Linux desktop-entry paths require POSIX filesystem semantics.",
)


def _write_icon(path: Path) -> None:
    from PySide6.QtGui import QColor, QImage

    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(64, 64, QImage.Format.Format_ARGB32)
    image.fill(QColor("#673b9b"))
    assert image.save(str(path), "PNG")


def test_linux_desktop_entry_registers_a_frozen_application(monkeypatch, tmp_path):
    monkeypatch.setattr(integration.sys, "platform", "linux")
    icon = tmp_path / "assets" / "icon.png"
    _write_icon(icon)

    data_home = tmp_path / "xdg"
    result = integration.ensure_linux_desktop_entry(
        data_home=data_home,
        executable=tmp_path / "TorProxy",
        icon_path=icon,
        frozen=True,
    )

    assert result == data_home / "applications" / "torproxy.desktop"
    content = result.read_text(encoding="utf-8")
    assert f'Exec="{tmp_path / "TorProxy"}"' in content
    assert "Icon=torproxy" in content
    assert f"Icon={icon.resolve()}" not in content
    assert "StartupWMClass=TorProxy" in content
    assert "X-TorProxy-Generated=true" in content

    from PySide6.QtGui import QImage

    for size in integration._ICON_SIZES:
        installed = (
            data_home / "icons" / "hicolor" / f"{size}x{size}"
            / "apps" / "torproxy.png"
        )
        image = QImage(str(installed))
        assert not image.isNull()
        assert image.width() <= size
        assert image.height() <= size


def test_linux_desktop_entry_uses_the_source_interpreter_and_script(monkeypatch, tmp_path):
    monkeypatch.setattr(integration.sys, "platform", "linux")
    script = tmp_path / "main.py"
    script.write_text("pass\\n", encoding="utf-8")
    icon = tmp_path / "icon.png"
    _write_icon(icon)

    result = integration.ensure_linux_desktop_entry(
        data_home=tmp_path,
        executable="/venv/bin/python",
        entry_script=script,
        icon_path=icon,
        frozen=False,
    )

    content = result.read_text(encoding="utf-8")
    assert f'Exec="/venv/bin/python" "{script}"' in content
    assert "Icon=torproxy" in content


def test_linux_desktop_entry_does_not_overwrite_a_user_authored_launcher(monkeypatch, tmp_path):
    monkeypatch.setattr(integration.sys, "platform", "linux")
    applications = tmp_path / "applications"
    applications.mkdir()
    desktop_file = applications / "torproxy.desktop"
    original = "[Desktop Entry]\\nName=My TorProxy shortcut\\n"
    desktop_file.write_text(original, encoding="utf-8")

    result = integration.ensure_linux_desktop_entry(
        data_home=tmp_path,
        executable="/opt/TorProxy",
        icon_path="/missing/icon.png",
        frozen=True,
    )

    assert result == desktop_file
    assert desktop_file.read_text(encoding="utf-8") == original


def test_linux_desktop_entry_prefers_the_native_launcher_for_frozen_packages(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(integration.sys, "platform", "linux")
    app_executable = tmp_path / "TorProxy"
    app_executable.write_bytes(b"frozen app")
    launcher = tmp_path / "TorProxyLauncher"
    launcher.write_bytes(b"native launcher")
    icon = tmp_path / "icon.png"
    _write_icon(icon)

    result = integration.ensure_linux_desktop_entry(
        data_home=tmp_path / "xdg",
        executable=app_executable,
        icon_path=icon,
        frozen=True,
    )

    content = result.read_text(encoding="utf-8")
    assert f'Exec="{launcher}"' in content
    assert f'TryExec="{launcher}"' in content
    assert "Icon=torproxy" in content
