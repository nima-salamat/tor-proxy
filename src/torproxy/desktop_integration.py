"""Register a per-user Linux desktop entry for correct shell/taskbar identity."""

from __future__ import annotations

import os
import sys
from pathlib import Path


_GENERATED_MARKER = "X-TorProxy-Generated=true"


def _exec_argument(value: str | Path) -> str:
    """Quote one desktop-entry Exec argument without invoking a shell."""
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", " ")
        .replace("\r", " ")
    )
    return f'"{escaped}"'


def ensure_linux_desktop_entry(
    *,
    data_home: str | Path | None = None,
    executable: str | Path | None = None,
    entry_script: str | Path | None = None,
    icon_path: str | Path,
    frozen: bool | None = None,
) -> Path | None:
    """Create/update TorProxy's generated per-user launcher, without sudo.

    The desktop entry gives GNOME/KDE a stable application ID to associate with
    the running window. Existing user-authored launchers are never overwritten.
    """
    if not sys.platform.startswith("linux"):
        return None

    executable_path = Path(executable or sys.executable).expanduser().resolve()
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)

    if is_frozen:
        # The frozen Python process is the child application (TorProxy). Launch
        # through its native sibling when present so the desktop entry preserves
        # the splash/IPC lifecycle instead of bypassing TorProxyLauncher.
        launcher_candidate = executable_path.with_name("TorProxyLauncher")
        if launcher_candidate.is_file():
            executable_path = launcher_candidate
        command = _exec_argument(executable_path)
    else:
        script = Path(entry_script or sys.argv[0]).expanduser()
        if not script.is_absolute():
            script = Path.cwd() / script
        try:
            script = script.resolve(strict=True)
        except OSError:
            return None
        if not script.is_file():
            return None
        command = f"{_exec_argument(executable_path)} {_exec_argument(script)}"

    if data_home is None:
        configured_home = os.environ.get("XDG_DATA_HOME", "").strip()
        root = Path(configured_home).expanduser() if configured_home else Path.home() / ".local" / "share"
    else:
        root = Path(data_home).expanduser()

    applications_dir = root / "applications"
    desktop_file = applications_dir / "torproxy.desktop"
    resolved_icon = Path(icon_path).expanduser().resolve()
    icon_value = str(resolved_icon).replace("\\", "\\\\").replace("\n", " ").replace("\r", " ")

    content = "\n".join(
        (
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            "Name=TorProxy",
            "Comment=Manage the local Tor connection and system proxy",
            f"Exec={command}",
            f"TryExec={_exec_argument(executable_path)}",
            f"Icon={icon_value}",
            "Terminal=false",
            "StartupNotify=true",
            "StartupWMClass=TorProxy",
            "Categories=Network;Security;",
            _GENERATED_MARKER,
            "",
        )
    )

    try:
        applications_dir.mkdir(parents=True, exist_ok=True)
        if desktop_file.exists():
            try:
                existing = desktop_file.read_text(encoding="utf-8")
            except OSError:
                return None
            if _GENERATED_MARKER not in existing:
                return desktop_file
            if existing == content:
                return desktop_file

        temporary_file = desktop_file.with_name(
            f".torproxy.desktop.{os.getpid()}.tmp"
        )
        temporary_file.write_text(content, encoding="utf-8")
        try:
            temporary_file.chmod(0o644)
            os.replace(temporary_file, desktop_file)
        finally:
            try:
                temporary_file.unlink(missing_ok=True)
            except OSError:
                pass
        return desktop_file
    except OSError:
        return None
