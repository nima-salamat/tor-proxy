"""Offline tests for Linux desktop-entry registration."""

import torproxy.desktop_integration as integration


def test_linux_desktop_entry_registers_a_frozen_application(monkeypatch, tmp_path):
    monkeypatch.setattr(integration.sys, "platform", "linux")
    icon = tmp_path / "assets" / "icon.png"
    icon.parent.mkdir()
    icon.write_bytes(b"icon")

    result = integration.ensure_linux_desktop_entry(
        data_home=tmp_path / "xdg",
        executable=tmp_path / "TorProxy",
        icon_path=icon,
        frozen=True,
    )

    assert result == tmp_path / "xdg" / "applications" / "torproxy.desktop"
    content = result.read_text(encoding="utf-8")
    assert f'Exec="{tmp_path / "TorProxy"}"' in content
    assert f"Icon={icon.resolve()}" in content
    assert "StartupWMClass=TorProxy" in content
    assert "X-TorProxy-Generated=true" in content


def test_linux_desktop_entry_uses_the_source_interpreter_and_script(monkeypatch, tmp_path):
    monkeypatch.setattr(integration.sys, "platform", "linux")
    script = tmp_path / "main.py"
    script.write_text("pass\n", encoding="utf-8")
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"icon")

    result = integration.ensure_linux_desktop_entry(
        data_home=tmp_path,
        executable="/venv/bin/python",
        entry_script=script,
        icon_path=icon,
        frozen=False,
    )

    content = result.read_text(encoding="utf-8")
    assert f'Exec="/venv/bin/python" "{script}"' in content


def test_linux_desktop_entry_does_not_overwrite_a_user_authored_launcher(monkeypatch, tmp_path):
    monkeypatch.setattr(integration.sys, "platform", "linux")
    applications = tmp_path / "applications"
    applications.mkdir()
    desktop_file = applications / "torproxy.desktop"
    original = "[Desktop Entry]\nName=My TorProxy shortcut\n"
    desktop_file.write_text(original, encoding="utf-8")

    result = integration.ensure_linux_desktop_entry(
        data_home=tmp_path,
        executable="/opt/TorProxy",
        icon_path="/opt/TorProxy/assets/icon.png",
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
    icon.write_bytes(b"icon")

    result = integration.ensure_linux_desktop_entry(
        data_home=tmp_path / "xdg",
        executable=app_executable,
        icon_path=icon,
        frozen=True,
    )

    content = result.read_text(encoding="utf-8")
    assert f'Exec="{launcher}"' in content
    assert f'TryExec="{launcher}"' in content
