"""Explicit, reversible system-proxy integration without shell interpolation."""
from __future__ import annotations

import ast
import base64
import json
import logging
import os
import platform
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path
from typing import Any

SRC_ROOT = Path(__file__).resolve().parent / "src"
if SRC_ROOT.is_dir() and str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from torproxy.paths import user_directories

logger = logging.getLogger(__name__)


class Os:
    Windows = "Windows"
    Linux = "Linux"
    Mac = "Darwin"


def get_os_name():
    return platform.system()


def _snapshot_path() -> Path:
    return user_directories().state / "system-proxy-snapshot.json"


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".proxy-snapshot-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def _run_gsettings(*args: str) -> subprocess.CompletedProcess[str]:
    if shutil.which("gsettings") is None:
        raise RuntimeError("gsettings is not installed.")
    try:
        return subprocess.run(
            ["gsettings", *args],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except subprocess.CalledProcessError as exc:
        diagnostic = str(exc.stderr or exc.stdout or "").strip()
        command = " ".join(str(part) for part in (exc.cmd or ()))
        detail = f"gsettings command failed with exit code {exc.returncode}"
        if command:
            detail += f" ({command})"
        if diagnostic:
            detail += f": {diagnostic}"
        raise RuntimeError(detail) from exc


def _exception_detail(exc: BaseException) -> str:
    """Keep useful OS/subprocess diagnostics in the UI instead of hiding them."""
    detail = str(exc).strip()
    stderr = getattr(exc, "stderr", None)
    stdout = getattr(exc, "stdout", None)
    extra = str(stderr or stdout or "").strip()
    if extra and extra not in detail:
        detail = f"{detail}: {extra}" if detail else extra
    return f"{type(exc).__name__}: {detail or 'No additional diagnostic was provided.'}"


def _gvariant_value(raw: str) -> Any:
    value = raw.strip()
    if value.startswith("@as "):
        value = value[4:].strip()
    if value in {"true", "false"}:
        return value == "true"
    try:
        return ast.literal_eval(value)
    except (ValueError, SyntaxError):
        if value.isdecimal():
            return int(value)
        # gsettings prints enum strings with quotes on many versions.
        return value.strip("'\"")


class Handler:
    WINDOWS_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
    GNOME_SCHEMA = "org.gnome.system.proxy"
    GNOME_KEYS = {
        "mode": "manual",
        "autoconfig-url": "",
        "use-same-proxy": False,
        "ignore-hosts": [],
        "http.host": None,
        "http.port": None,
        "https.host": None,
        "https.port": None,
        "ftp.host": None,
        "ftp.port": None,
        "socks.host": None,
        "socks.port": None,
    }

    def __init__(self, host, port):
        self.host = str(host)
        try:
            self.port = int(port)
        except (ValueError, TypeError) as exc:
            raise ValueError("Proxy port must be an integer.") from exc
        if self.host not in {"127.0.0.1", "::1", "localhost"} or not 1 <= self.port <= 65535:
            raise ValueError("System proxy changes are restricted to a loopback host and valid port.")
        self.applied = {"enabled": 1, "server": f"{self.host}:{self.port}"}

    def _windows_values(self):
        try:
            import winreg
        except ImportError as exc:
            raise RuntimeError("Windows Registry access is unavailable.") from exc
        values = {}
        names = ("ProxyEnable", "ProxyServer", "ProxyOverride", "AutoConfigURL", "AutoDetect",
                 "DefaultConnectionSettings", "SavedLegacySettings")
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.WINDOWS_REG_PATH, 0, winreg.KEY_READ) as key:
            for name in names:
                try:
                    value, kind = winreg.QueryValueEx(key, name)
                    if isinstance(value, bytes):
                        value = {"base64": base64.b64encode(value).decode("ascii")}
                    values[name] = {"exists": True, "value": value, "kind": int(kind)}
                except FileNotFoundError:
                    values[name] = {"exists": False}
        return values

    def _set_windows_value(self, name, entry):
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.WINDOWS_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if not entry.get("exists"):
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
                return
            value, kind = entry["value"], entry["kind"]
            if isinstance(value, dict) and "base64" in value:
                value = base64.b64decode(value["base64"], validate=True)
            winreg.SetValueEx(key, name, 0, kind, value)

    @classmethod
    def _windows_proxy_matches_applied(cls, current, applied) -> bool:
        if not isinstance(applied, dict):
            return False
        enabled = current.get("ProxyEnable", {})
        server = current.get("ProxyServer", {})
        return (
            isinstance(enabled, dict)
            and enabled.get("value") == applied.get("enabled")
            and isinstance(server, dict)
            and cls._windows_proxy_server_matches_applied(
                server.get("value"), applied.get("server")
            )
        )

    @staticmethod
    def _windows_proxy_is_enabled(current) -> bool:
        enabled = current.get("ProxyEnable", {})
        try:
            return bool(enabled.get("exists")) and int(enabled.get("value", 0) or 0) != 0
        except (AttributeError, TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _windows_current_proxy_description(current) -> str:
        enabled = current.get("ProxyEnable", {})
        server = current.get("ProxyServer", {})
        if not Handler._windows_proxy_is_enabled(current):
            return "Windows system proxy is disabled"
        value = server.get("value") if isinstance(server, dict) else None
        return "Windows system proxy is enabled at {}".format(
            str(value or "an unknown endpoint")
        )

    def set_windows_proxy_detailed(self, *, force: bool = False) -> dict[str, Any]:
        """Apply Windows proxy, requesting confirmation before replacing an active different proxy."""
        path = _snapshot_path()
        try:
            import winreg
            current = self._windows_values()
        except Exception as exc:
            return {
                "success": False,
                "reason": "inspection_failed",
                "detail": (
                    "TorProxy could not inspect Windows Internet Settings before applying "
                    f"the proxy ({_exception_detail(exc)})."
                ),
                "proxy_still_points_to_torproxy": None,
                "changed_fields": [],
            }

        starting_values = dict(current)
        previous = None
        original = current
        previous_owned = False
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                return {
                    "success": False,
                    "reason": "invalid_snapshot",
                    "detail": (
                        "TorProxy found an unreadable system-proxy restoration snapshot and "
                        f"left Windows settings unchanged ({_exception_detail(exc)})."
                    ),
                    "proxy_still_points_to_torproxy": None,
                    "changed_fields": [],
                }
            if not isinstance(previous, dict) or previous.get("platform") != "Windows":
                return {
                    "success": False,
                    "reason": "snapshot_platform_mismatch",
                    "detail": (
                        "A system-proxy snapshot exists for another platform or has an invalid "
                        "format. TorProxy did not overwrite it or change Windows settings."
                    ),
                    "proxy_still_points_to_torproxy": None,
                    "changed_fields": [],
                }
            previous_applied = previous.get("applied", {})
            previous_owned = self._windows_proxy_matches_applied(current, previous_applied)
            if self._windows_proxy_matches_applied(current, self.applied):
                return {
                    "success": True,
                    "reason": "already_applied",
                    "detail": (
                        f"Windows system proxy already points to {self.applied['server']}."
                    ),
                    "proxy_still_points_to_torproxy": True,
                    "managed": previous_owned and previous_applied == self.applied,
                    "changed_fields": [],
                }
            if previous_owned:
                previous_original = previous.get("original")
                if not isinstance(previous_original, dict):
                    return {
                        "success": False,
                        "reason": "invalid_snapshot",
                        "detail": "The original Windows proxy values in the saved snapshot are malformed.",
                        "proxy_still_points_to_torproxy": True,
                        "changed_fields": [],
                    }
                # The active value is still the previous TorProxy endpoint.
                # Preserve the true pre-TorProxy settings while moving ports.
                original = previous_original
            elif self._windows_proxy_is_enabled(current) and not force:
                current_description = self._windows_current_proxy_description(current)
                return {
                    "success": False,
                    "confirmation_required": True,
                    "reason": "active_proxy_conflict",
                    "detail": (
                        current_description
                        + ". TorProxy wants to use "
                        + self.applied["server"]
                        + "."
                    ),
                    "current_proxy": current_description,
                    "target_proxy": self.applied["server"],
                    "proxy_still_points_to_torproxy": self._windows_proxy_still_points_to_torproxy(
                        current
                    ),
                    "changed_fields": [],
                }
            # On force, or when the external proxy is disabled, use the live
            # settings as the new restore target instead of an outdated snapshot.
        else:
            if self._windows_proxy_matches_applied(current, self.applied):
                # The endpoint is already configured but no safe restoration
                # snapshot proves that TorProxy owns it. Do not claim ownership.
                return {
                    "success": True,
                    "reason": "already_applied",
                    "detail": (
                        f"Windows system proxy already points to {self.applied['server']}; "
                        "no settings were changed because no TorProxy restore snapshot exists."
                    ),
                    "proxy_still_points_to_torproxy": True,
                    "managed": False,
                    "changed_fields": [],
                }
            if self._windows_proxy_is_enabled(current) and not force:
                return {
                    "success": False,
                    "confirmation_required": True,
                    "reason": "active_proxy_conflict",
                    "detail": (
                        self._windows_current_proxy_description(current)
                        + ". TorProxy wants to use "
                        + self.applied["server"]
                        + "."
                    ),
                    "current_proxy": self._windows_current_proxy_description(current),
                    "target_proxy": self.applied["server"],
                    "proxy_still_points_to_torproxy": self._windows_proxy_still_points_to_torproxy(
                        current
                    ),
                    "changed_fields": [],
                }

        try:
            snapshot = {
                "platform": "Windows",
                "original": original,
                "applied": self.applied,
            }
            _atomic_write(path, snapshot)
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                self.WINDOWS_REG_PATH,
                0,
                winreg.KEY_SET_VALUE,
            ) as key:
                winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(
                    key, "ProxyServer", 0, winreg.REG_SZ, self.applied["server"]
                )
            self._notify_windows()

            # A successful registry write is not enough: verify the values
            # Windows now exposes before reporting that the proxy is active.
            current_after_apply = self._windows_values()
            if not self._windows_proxy_matches_applied(current_after_apply, self.applied):
                raise RuntimeError(
                    "Windows did not retain the requested ProxyEnable/ProxyServer values. "
                    "Check Windows policy, registry permissions, or another proxy-management application."
                )
            return {
                "success": True,
                "reason": "applied",
                "detail": (
                    f"Windows system proxy was enabled at {self.applied['server']} "
                    "and the registry values were read back successfully."
                ),
                "proxy_still_points_to_torproxy": True,
                "managed": True,
                "changed_fields": [],
            }
        except Exception as exc:
            logger.exception("Could not set the Windows system proxy.")
            rollback_detail = ""
            rollback_live_values = None
            try:
                if path.exists():
                    failed_snapshot = json.loads(path.read_text(encoding="utf-8"))
                    for name in ("ProxyEnable", "ProxyServer"):
                        self._set_windows_value(
                            name, starting_values.get(name, {"exists": False})
                        )
                    self._notify_windows()
                    restored = self._windows_values()
                    rollback_live_values = restored
                    failed_restore = [
                        name for name in ("ProxyEnable", "ProxyServer")
                        if restored.get(name) != starting_values.get(name, {"exists": False})
                    ]
                    if failed_restore:
                        raise RuntimeError(
                            "Could not verify rollback of " + ", ".join(failed_restore)
                        )
                    if previous is not None:
                        _atomic_write(path, previous)
                    else:
                        path.unlink(missing_ok=True)
            except Exception as rollback_exc:
                rollback_detail = (
                    " Automatic rollback also failed; the snapshot was retained for recovery: "
                    + _exception_detail(rollback_exc)
                )
                logger.exception("Automatic rollback of partial Windows proxy changes failed.")
            return {
                "success": False,
                "reason": "apply_failed",
                "detail": (
                    "Could not apply the Windows system proxy: "
                    + _exception_detail(exc)
                    + rollback_detail
                ),
                "proxy_still_points_to_torproxy": (
                    self._windows_proxy_still_points_to_torproxy(
                        rollback_live_values, self.applied["server"]
                    ) if rollback_live_values is not None else None
                ),
                "managed": False,
                "changed_fields": [],
            }

    def set_windows_proxy(self):
        """Compatibility wrapper retaining the original boolean API."""
        return bool(self.set_windows_proxy_detailed().get("success"))

    @staticmethod
    def _notify_windows():
        try:
            import ctypes
            ctypes.windll.Wininet.InternetSetOptionW(0, 37, 0, 0)
            ctypes.windll.Wininet.InternetSetOptionW(0, 39, 0, 0)
        except (AttributeError, OSError):
            logger.debug("WinINet proxy notification was unavailable.")

    def _windows_is_applied(self, applied=None):
        expected = applied or self.applied
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.WINDOWS_REG_PATH, 0, winreg.KEY_READ) as key:
                enabled = winreg.QueryValueEx(key, "ProxyEnable")[0]
                server = winreg.QueryValueEx(key, "ProxyServer")[0]
            return (
                enabled == expected["enabled"]
                and self._windows_proxy_server_matches_applied(
                    server, expected["server"]
                )
            )
        except OSError:
            return False

    def disable_windows_proxy(self):
        """Explicitly disable the operating-system proxy when the user selects Clear."""
        import winreg
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, self.WINDOWS_REG_PATH, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.SetValueEx(key, "ProxyEnable", 0, winreg.REG_DWORD, 0)
            self._notify_windows()
            snapshot = _snapshot_path()
            if snapshot.exists():
                try:
                    data = json.loads(snapshot.read_text(encoding="utf-8"))
                    if data.get("platform") == "Windows":
                        snapshot.unlink()
                except (OSError, json.JSONDecodeError):
                    logger.warning("Could not remove the old proxy restoration snapshot after explicit Clear.")
            return True
        except Exception:
            logger.exception("Could not disable the Windows system proxy.")
            return False

    @staticmethod
    def _windows_proxy_server_endpoints(server_value: Any) -> list[str]:
        """Parse simple and protocol-specific Windows ProxyServer registry values."""
        if not isinstance(server_value, str):
            return []
        endpoints = []
        for item in server_value.split(";"):
            candidate = item.strip()
            if not candidate:
                continue
            if "=" in candidate:
                candidate = candidate.rsplit("=", 1)[1].strip()
            if candidate:
                endpoints.append(candidate.casefold())
        return endpoints

    @classmethod
    def _windows_proxy_server_contains(cls, server_value: Any, expected_server: str) -> bool:
        expected = str(expected_server or "").strip().casefold()
        return bool(expected) and expected in cls._windows_proxy_server_endpoints(server_value)

    @classmethod
    def _windows_proxy_server_matches_applied(cls, server_value: Any, expected_server: str) -> bool:
        """Accept Windows' per-protocol normalization only when every route is ours."""
        expected = str(expected_server or "").strip().casefold()
        endpoints = cls._windows_proxy_server_endpoints(server_value)
        return bool(expected and endpoints) and all(item == expected for item in endpoints)

    def _windows_proxy_still_points_to_torproxy(self, current, expected_server=None) -> bool:
        enabled = current.get("ProxyEnable", {})
        server = current.get("ProxyServer", {})
        if not isinstance(enabled, dict) or not isinstance(server, dict):
            return False
        expected = expected_server or self.applied["server"]
        return (
            bool(enabled.get("exists"))
            and int(enabled.get("value", 0) or 0) == 1
            and self._windows_proxy_server_contains(server.get("value"), expected)
        )

    def clear_windows_proxy_detailed(self) -> dict[str, Any]:
        """Restore Windows settings and report whether the OS still routes through TorProxy."""
        path = _snapshot_path()
        snapshot = None
        try:
            if not path.exists():
                try:
                    current = self._windows_values()
                    still_applied = self._windows_proxy_still_points_to_torproxy(current)
                except Exception:
                    logger.exception("Could not inspect Windows proxy settings without a snapshot.")
                    return {
                        "success": False,
                        "reason": "inspection_failed",
                        "detail": "The TorProxy restoration snapshot is missing and Windows proxy settings could not be inspected.",
                        "proxy_still_points_to_torproxy": None,
                        "changed_fields": [],
                    }
                return {
                    "success": False,
                    "reason": "snapshot_missing",
                    "detail": (
                        "The TorProxy restoration snapshot is missing; Windows proxy settings still point to TorProxy."
                        if still_applied else
                        "The TorProxy restoration snapshot is missing, but Windows is no longer routing through this TorProxy endpoint."
                    ),
                    "proxy_still_points_to_torproxy": still_applied,
                    "changed_fields": [],
                }

            snapshot = json.loads(path.read_text(encoding="utf-8"))
            if (
                not isinstance(snapshot, dict)
                or snapshot.get("platform") != "Windows"
                or not isinstance(snapshot.get("applied"), dict)
            ):
                return {
                    "success": False,
                    "reason": "invalid_snapshot",
                    "detail": "The saved system-proxy snapshot is invalid or belongs to another platform.",
                    "proxy_still_points_to_torproxy": None,
                    "changed_fields": [],
                }

            expected = snapshot["applied"]
            current = self._windows_values()
            current_enabled = current.get("ProxyEnable", {})
            current_server = current.get("ProxyServer", {})
            changed_fields = []
            if not isinstance(current_enabled, dict) or current_enabled.get("value") != expected.get("enabled"):
                changed_fields.append("ProxyEnable")
            if not isinstance(current_server, dict) or not self._windows_proxy_server_matches_applied(
                current_server.get("value"), expected.get("server")
            ):
                changed_fields.append("ProxyServer")

            still_applied = self._windows_proxy_still_points_to_torproxy(
                current, expected.get("server")
            )
            if changed_fields:
                logger.warning(
                    "Windows system proxy changed outside TorProxy (%s); leaving external values untouched.",
                    ", ".join(changed_fields),
                )
                return {
                    "success": False,
                    "reason": "external_change",
                    "detail": (
                        "Windows proxy settings changed outside TorProxy "
                        f"({', '.join(changed_fields)}); the current values were left untouched."
                    ),
                    "proxy_still_points_to_torproxy": still_applied,
                    "changed_fields": changed_fields,
                }

            original = snapshot.get("original", {})
            if not isinstance(original, dict):
                raise ValueError("The original Windows proxy snapshot is malformed.")
            for name in ("ProxyEnable", "ProxyServer"):
                self._set_windows_value(name, original.get(name, {"exists": False}))
            self._notify_windows()

            restored = self._windows_values()
            failed_restore = [
                name for name in ("ProxyEnable", "ProxyServer")
                if restored.get(name) != original.get(name, {"exists": False})
            ]
            if failed_restore:
                still_applied = self._windows_proxy_still_points_to_torproxy(
                    restored, expected.get("server")
                )
                return {
                    "success": False,
                    "reason": "verification_failed",
                    "detail": (
                        "Windows accepted the proxy restore request, but verification failed for "
                        + ", ".join(failed_restore)
                        + ". The saved snapshot was retained."
                    ),
                    "proxy_still_points_to_torproxy": still_applied,
                    "changed_fields": failed_restore,
                }

            path.unlink()
            return {
                "success": True,
                "reason": "restored",
                "detail": "The original Windows proxy settings were restored and verified.",
                "proxy_still_points_to_torproxy": False,
                "changed_fields": [],
            }
        except Exception as exc:
            logger.exception("Could not restore the original Windows proxy settings.")
            try:
                current = self._windows_values()
                still_applied = self._windows_proxy_still_points_to_torproxy(
                    current,
                    (snapshot or {}).get("applied", {}).get("server"),
                )
            except Exception:
                still_applied = None
            return {
                "success": False,
                "reason": "restore_error",
                "detail": f"Windows proxy restoration failed: {type(exc).__name__}: {exc}",
                "proxy_still_points_to_torproxy": still_applied,
                "changed_fields": [],
            }

    def clear_windows_proxy(self):
        """Compatibility wrapper retaining the original boolean API."""
        return bool(self.clear_windows_proxy_detailed().get("success"))

    def _gsettings_available_values(self):
        values = {}
        mode_error = None
        for dotted_key in self.GNOME_KEYS:
            schema, key = (
                self.GNOME_SCHEMA + "." + dotted_key.rsplit(".", 1)[0],
                dotted_key.rsplit(".", 1)[-1],
            ) if "." in dotted_key else (self.GNOME_SCHEMA, dotted_key)
            try:
                values[dotted_key] = _run_gsettings("get", schema, key).stdout.strip()
            except (subprocess.SubprocessError, RuntimeError) as exc:
                if dotted_key == "mode":
                    mode_error = exc
                continue
        if "mode" not in values:
            detail = (
                f" ({_exception_detail(mode_error)})"
                if mode_error is not None else ""
            )
            raise RuntimeError(
                "The GNOME system-proxy schema could not be read from this desktop session."
                + detail
            ) from mode_error
        return values

    @staticmethod
    def _set_gsettings_value(dotted_key: str, value: Any) -> None:
        schema, key = (Handler.GNOME_SCHEMA + "." + dotted_key.rsplit(".", 1)[0], dotted_key.rsplit(".", 1)[-1]) if "." in dotted_key else (Handler.GNOME_SCHEMA, dotted_key)
        if isinstance(value, str):
            argument = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, bool):
            argument = "true" if value else "false"
        elif isinstance(value, list):
            argument = "[" + ", ".join(json.dumps(item, ensure_ascii=False) if isinstance(item, str) else str(item) for item in value) + "]"
        elif isinstance(value, int):
            argument = str(value)
        else:
            raise ValueError(f"Unsupported GNOME proxy setting type: {type(value).__name__}")
        _run_gsettings("set", schema, key, argument)

    @staticmethod
    def _gsettings_value_arg(raw_value: str) -> Any:
        return _gvariant_value(raw_value)

    @staticmethod
    def _linux_proxy_matches_applied(current, applied) -> bool:
        if not isinstance(applied, dict):
            return False
        return all(
            key in current and _gvariant_value(current[key]) == expected
            for key, expected in applied.items()
        )

    @staticmethod
    def _linux_proxy_is_enabled(current) -> bool:
        try:
            mode = str(_gvariant_value(current.get("mode", "'none'"))).casefold()
        except (TypeError, ValueError):
            return False
        return mode not in {"", "none", "disabled", "off"}

    def _linux_current_matches_target(self, current) -> bool:
        try:
            mode = str(_gvariant_value(current.get("mode", "''"))).casefold()
            if mode != "manual":
                return False
            host = str(_gvariant_value(current.get("http.host", "''")))
            port = int(_gvariant_value(current.get("http.port", "0")))
            if (host, port) != (self.host, self.port):
                return False
            uses_same = bool(_gvariant_value(current.get("use-same-proxy", "false")))
            if uses_same:
                return True
            https_host = str(_gvariant_value(current.get("https.host", "''")))
            https_port = int(_gvariant_value(current.get("https.port", "0")))
            return (https_host, https_port) == (self.host, self.port)
        except (TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _linux_current_proxy_description(current) -> str:
        try:
            mode = str(_gvariant_value(current.get("mode", "''")))
        except (TypeError, ValueError):
            mode = "unknown"
        if mode == "auto":
            try:
                pac = str(_gvariant_value(current.get("autoconfig-url", "''")) or "")
            except (TypeError, ValueError):
                pac = ""
            return (
                "GNOME automatic proxy configuration is active"
                + (f" ({pac})" if pac else "")
            )
        try:
            host = str(_gvariant_value(current.get("http.host", "''")) or "")
            port = int(_gvariant_value(current.get("http.port", "0")) or 0)
            endpoint = f"{host}:{port}" if host and port else "an unknown endpoint"
        except (TypeError, ValueError, OverflowError):
            endpoint = "an unknown endpoint"
        return f"GNOME manual system proxy is active at {endpoint}"

    def set_linux_proxy_detailed(self, *, force: bool = False) -> dict[str, Any]:
        """Apply GNOME proxy, asking before replacing an active different system proxy."""
        path = _snapshot_path()
        if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            return {
                "success": False,
                "reason": "no_desktop_session",
                "detail": (
                    "No DISPLAY or WAYLAND_DISPLAY session variable is available to this "
                    "process. TorProxy cannot update the GNOME desktop proxy from this launch."
                ),
                "proxy_still_points_to_torproxy": None,
                "managed": False,
                "changed_fields": [],
            }

        applied = {
            "mode": "manual",
            "use-same-proxy": True,
            "http.host": self.host,
            "http.port": self.port,
            "https.host": self.host,
            "https.port": self.port,
        }
        try:
            current = self._gsettings_available_values()
        except Exception as exc:
            return {
                "success": False,
                "reason": "inspection_failed",
                "detail": (
                    "TorProxy could not inspect GNOME proxy settings before applying "
                    f"the proxy ({_exception_detail(exc)})."
                ),
                "proxy_still_points_to_torproxy": None,
                "managed": False,
                "changed_fields": [],
            }

        starting_values = dict(current)
        previous = None
        original = current
        previous_owned = False
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                return {
                    "success": False,
                    "reason": "invalid_snapshot",
                    "detail": (
                        "TorProxy found an unreadable system-proxy restoration snapshot and "
                        f"left GNOME settings unchanged ({_exception_detail(exc)})."
                    ),
                    "proxy_still_points_to_torproxy": None,
                    "managed": False,
                    "changed_fields": [],
                }
            if not isinstance(previous, dict) or previous.get("platform") != "Linux":
                return {
                    "success": False,
                    "reason": "snapshot_platform_mismatch",
                    "detail": (
                        "A system-proxy snapshot exists for another platform or has an invalid "
                        "format. TorProxy did not overwrite it or change GNOME settings."
                    ),
                    "proxy_still_points_to_torproxy": None,
                    "managed": False,
                    "changed_fields": [],
                }

            previous_applied = previous.get("applied", {})
            previous_owned = self._linux_proxy_matches_applied(current, previous_applied)
            if self._linux_current_matches_target(current):
                return {
                    "success": True,
                    "reason": "already_applied",
                    "detail": (
                        f"GNOME system proxy already points to {self.host}:{self.port}."
                    ),
                    "proxy_still_points_to_torproxy": True,
                    "managed": previous_owned and previous_applied == applied,
                    "changed_fields": [],
                }
            if previous_owned:
                previous_original = previous.get("original")
                if not isinstance(previous_original, dict):
                    return {
                        "success": False,
                        "reason": "invalid_snapshot",
                        "detail": "The original GNOME proxy values in the saved snapshot are malformed.",
                        "proxy_still_points_to_torproxy": True,
                        "managed": False,
                        "changed_fields": [],
                    }
                # The current values are still the old TorProxy proxy. Preserve
                # the pre-TorProxy settings while moving to the new endpoint.
                original = previous_original
            elif self._linux_proxy_is_enabled(current) and not force:
                return {
                    "success": False,
                    "confirmation_required": True,
                    "reason": "active_proxy_conflict",
                    "detail": (
                        self._linux_current_proxy_description(current)
                        + f". TorProxy wants to use {self.host}:{self.port}."
                    ),
                    "current_proxy": self._linux_current_proxy_description(current),
                    "target_proxy": f"{self.host}:{self.port}",
                    "proxy_still_points_to_torproxy": self._linux_proxy_still_points_to_torproxy(
                        current
                    ),
                    "managed": False,
                    "changed_fields": [],
                }
            # If it is disabled, or the user/automatic mode approved overwrite,
            # capture the live values as the new restore target.
        else:
            if self._linux_current_matches_target(current):
                return {
                    "success": True,
                    "reason": "already_applied",
                    "detail": (
                        f"GNOME system proxy already points to {self.host}:{self.port}; "
                        "no settings were changed because no TorProxy restore snapshot exists."
                    ),
                    "proxy_still_points_to_torproxy": True,
                    "managed": False,
                    "changed_fields": [],
                }
            if self._linux_proxy_is_enabled(current) and not force:
                return {
                    "success": False,
                    "confirmation_required": True,
                    "reason": "active_proxy_conflict",
                    "detail": (
                        self._linux_current_proxy_description(current)
                        + f". TorProxy wants to use {self.host}:{self.port}."
                    ),
                    "current_proxy": self._linux_current_proxy_description(current),
                    "target_proxy": f"{self.host}:{self.port}",
                    "proxy_still_points_to_torproxy": self._linux_proxy_still_points_to_torproxy(
                        current
                    ),
                    "managed": False,
                    "changed_fields": [],
                }

        try:
            snapshot = {
                "platform": "Linux",
                "original": original,
                "applied": applied,
            }
            _atomic_write(path, snapshot)
            for key, value in applied.items():
                self._set_gsettings_value(key, value)

            # gsettings can return success while the desktop setting service
            # is unavailable or another manager immediately rewrites a key.
            current_after_apply = self._gsettings_available_values()
            failed = [
                key for key, expected in applied.items()
                if key not in current_after_apply
                or _gvariant_value(current_after_apply[key]) != expected
            ]
            if failed:
                raise RuntimeError(
                    "GNOME did not retain these requested proxy keys after the update: "
                    + ", ".join(failed)
                    + ". Check the desktop session, dconf policy, or another proxy manager."
                )
            return {
                "success": True,
                "reason": "applied",
                "detail": (
                    f"GNOME system proxy was enabled at {self.host}:{self.port} "
                    "and all managed keys were read back successfully."
                ),
                "proxy_still_points_to_torproxy": True,
                "managed": True,
                "changed_fields": [],
            }
        except Exception as exc:
            logger.exception("Could not set GNOME system proxy.")
            rollback_detail = ""
            try:
                if path.exists():
                    failed_snapshot = json.loads(path.read_text(encoding="utf-8"))
                    keys = tuple(failed_snapshot.get("applied", {}))
                    for key in keys:
                        if key in starting_values:
                            self._set_gsettings_value(
                                key, self._gsettings_value_arg(starting_values[key])
                            )
                    restored = self._gsettings_available_values()
                    failed_restore = [
                        key for key in keys
                        if key not in starting_values
                        or key not in restored
                        or _gvariant_value(restored[key])
                        != _gvariant_value(starting_values[key])
                    ]
                    if failed_restore:
                        raise RuntimeError(
                            "Could not verify rollback of " + ", ".join(failed_restore)
                        )
                    if previous is not None:
                        _atomic_write(path, previous)
                    else:
                        path.unlink(missing_ok=True)
            except Exception as rollback_exc:
                rollback_detail = (
                    " Automatic rollback also failed; the snapshot was retained for recovery: "
                    + _exception_detail(rollback_exc)
                )
                logger.exception("Automatic rollback of partial GNOME proxy changes failed.")
            return {
                "success": False,
                "reason": "apply_failed",
                "detail": (
                    "Could not apply the GNOME system proxy: "
                    + _exception_detail(exc)
                    + rollback_detail
                ),
                "proxy_still_points_to_torproxy": None,
                "managed": False,
                "changed_fields": [],
            }

    def set_linux_proxy(self):
        """Compatibility wrapper retaining the original boolean API."""
        return bool(self.set_linux_proxy_detailed().get("success"))

    def disable_linux_proxy(self):
        """Explicitly select direct mode in GNOME when the user chooses Clear."""
        path = _snapshot_path()
        if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            logger.error("No desktop session was detected; cannot change GNOME proxy settings.")
            return False
        try:
            self._set_gsettings_value("mode", "none")
            if path.exists():
                try:
                    snapshot = json.loads(path.read_text(encoding="utf-8"))
                    if snapshot.get("platform") == "Linux":
                        path.unlink()
                except (OSError, json.JSONDecodeError):
                    logger.warning("Could not remove the old proxy restoration snapshot after explicit Clear.")
            return True
        except Exception:
            logger.exception("Could not disable the GNOME system proxy.")
            return False

    def _linux_proxy_still_points_to_torproxy(
        self,
        current,
        *,
        expected_host: str | None = None,
        expected_port: int | None = None,
    ) -> bool:
        """Check only the endpoint saved when TorProxy applied the GNOME proxy.

        The listener port in current application settings may have changed since
        this snapshot was written. It must never be used to identify an older
        system-proxy endpoint during restore or shutdown.
        """
        try:
            if _gvariant_value(current.get("mode", "''")) != "manual":
                return False
            host_to_match = str(
                self.host if expected_host is None else expected_host
            )
            port_to_match = int(
                self.port if expected_port is None else expected_port
            )
            if not 1 <= port_to_match <= 65535:
                return False

            # TorProxy changes only the GNOME HTTP/HTTPS settings. It never
            # owns the separately configured SOCKS proxy. Respect GNOME's
            # use-same-proxy flag so an ignored HTTPS field cannot be mistaken
            # for an active route.
            uses_same_proxy = _gvariant_value(
                current.get("use-same-proxy", "false")
            )
            endpoints = [("http.host", "http.port")]
            if not uses_same_proxy:
                endpoints.append(("https.host", "https.port"))
            for host_key, port_key in endpoints:
                if host_key not in current or port_key not in current:
                    continue
                host = _gvariant_value(current[host_key])
                port = _gvariant_value(current[port_key])
                if str(host) == host_to_match and int(port) == port_to_match:
                    return True
            return False
        except (TypeError, ValueError, OverflowError):
            return False

    def clear_linux_proxy_detailed(self) -> dict[str, Any]:
        """Restore GNOME proxy keys and report whether any active endpoint still uses TorProxy."""
        path = _snapshot_path()
        try:
            if not path.exists():
                try:
                    current = self._gsettings_available_values()
                    still_applied = self._linux_proxy_still_points_to_torproxy(current)
                except Exception:
                    logger.exception("Could not inspect GNOME proxy settings without a snapshot.")
                    return {
                        "success": False,
                        "reason": "inspection_failed",
                        "detail": "The TorProxy restoration snapshot is missing and GNOME proxy settings could not be inspected.",
                        "proxy_still_points_to_torproxy": None,
                        "changed_fields": [],
                    }
                return {
                    "success": False,
                    "reason": "snapshot_missing",
                    "detail": (
                        "The TorProxy restoration snapshot is missing; GNOME proxy settings still point to TorProxy."
                        if still_applied else
                        "The TorProxy restoration snapshot is missing, but GNOME is no longer routing through this TorProxy endpoint."
                    ),
                    "proxy_still_points_to_torproxy": still_applied,
                    "changed_fields": [],
                }

            snapshot = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(snapshot, dict) or snapshot.get("platform") != "Linux":
                return {
                    "success": False,
                    "reason": "invalid_snapshot",
                    "detail": "The saved system-proxy snapshot is invalid or belongs to another platform.",
                    "proxy_still_points_to_torproxy": None,
                    "changed_fields": [],
                }

            applied = snapshot.get("applied", {})
            if not isinstance(applied, dict):
                raise ValueError("The original GNOME proxy snapshot is malformed.")
            current = self._gsettings_available_values()
            changed_fields = [
                key for key, expected in applied.items()
                if key not in current or _gvariant_value(current[key]) != expected
            ]
            # Read the original applied endpoint from the snapshot. The user
            # may have changed TorProxy's configured listener port since then.
            applied_host = str(applied.get("http.host") or self.host)
            applied_port = int(applied.get("http.port") or self.port)
            still_applied = self._linux_proxy_still_points_to_torproxy(
                current,
                expected_host=applied_host,
                expected_port=applied_port,
            )
            if changed_fields:
                logger.warning(
                    "GNOME system proxy changed outside TorProxy (%s); leaving external values untouched.",
                    ", ".join(changed_fields),
                )
                return {
                    "success": False,
                    "reason": "external_change",
                    "detail": (
                        "GNOME proxy settings changed outside TorProxy "
                        f"({', '.join(changed_fields)}); the current values were left untouched."
                    ),
                    "proxy_still_points_to_torproxy": still_applied,
                    "changed_fields": changed_fields,
                }

            original = snapshot.get("original", {})
            if not isinstance(original, dict):
                raise ValueError("The original GNOME proxy snapshot is malformed.")
            for key in applied:
                if key in original:
                    self._set_gsettings_value(key, self._gsettings_value_arg(original[key]))

            restored = self._gsettings_available_values()
            failed_restore = [
                key for key in applied
                if key not in original
                or key not in restored
                or _gvariant_value(restored[key]) != _gvariant_value(original[key])
            ]
            if failed_restore:
                still_applied = self._linux_proxy_still_points_to_torproxy(
                    restored,
                    expected_host=applied_host,
                    expected_port=applied_port,
                )
                return {
                    "success": False,
                    "reason": "verification_failed",
                    "detail": (
                        "GNOME accepted the proxy restore request, but verification failed for "
                        + ", ".join(failed_restore)
                        + ". The saved snapshot was retained."
                    ),
                    "proxy_still_points_to_torproxy": still_applied,
                    "changed_fields": failed_restore,
                }

            path.unlink()
            return {
                "success": True,
                "reason": "restored",
                "detail": "The original GNOME proxy settings were restored and verified.",
                "proxy_still_points_to_torproxy": False,
                "changed_fields": [],
            }
        except Exception as exc:
            logger.exception("Could not restore original GNOME proxy settings.")
            try:
                current = self._gsettings_available_values()
                applied = (
                    snapshot.get("applied", {})
                    if isinstance(snapshot, dict) else {}
                )
                expected_host = applied.get("http.host") or self.host
                expected_port = applied.get("http.port") or self.port
                still_applied = self._linux_proxy_still_points_to_torproxy(
                    current,
                    expected_host=str(expected_host),
                    expected_port=int(expected_port),
                )
            except Exception:
                still_applied = None
            return {
                "success": False,
                "reason": "restore_error",
                "detail": f"GNOME proxy restoration failed: {type(exc).__name__}: {exc}",
                "proxy_still_points_to_torproxy": still_applied,
                "changed_fields": [],
            }

    def clear_linux_proxy(self):
        """Compatibility wrapper retaining the original boolean API."""
        return bool(self.clear_linux_proxy_detailed().get("success"))



def has_proxy_snapshot() -> bool:
    """Return whether a prior process left a system-proxy restoration snapshot."""
    return _snapshot_path().is_file()


def inspect_proxy_ownership() -> dict[str, Any]:
    """Verify that the current OS proxy is still exactly the endpoint TorProxy applied.

    A snapshot's existence is not proof of current ownership: Windows settings or
    GNOME preferences may have been changed by the user or another application
    since TorProxy wrote it. Startup and shutdown must never treat that stale
    snapshot alone as permission to clear or overwrite current settings.
    """
    path = _snapshot_path()
    if not path.is_file():
        return {
            "owned": False,
            "snapshot_exists": False,
            "reason": "no_snapshot",
            "detail": "",
            "proxy_still_points_to_torproxy": False,
            "changed_fields": [],
        }

    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("applied"), dict):
            raise ValueError("The saved system-proxy snapshot is malformed.")
        applied = snapshot["applied"]
        operating_system = get_os_name()
        if snapshot.get("platform") != operating_system:
            return {
                "owned": False,
                "snapshot_exists": True,
                "reason": "platform_mismatch",
                "detail": (
                    "The saved TorProxy proxy snapshot belongs to a different operating system; "
                    "current proxy settings were not changed."
                ),
                "proxy_still_points_to_torproxy": None,
                "changed_fields": [],
            }

        if operating_system == Os.Windows:
            expected_server = applied.get("server")
            if not isinstance(expected_server, str) or not expected_server.strip():
                raise ValueError("The saved Windows proxy endpoint is missing.")
            handler = Handler("127.0.0.1", 1)
            current = handler._windows_values()
            current_enabled = current.get("ProxyEnable", {})
            current_server = current.get("ProxyServer", {})
            changed_fields = []
            if not isinstance(current_enabled, dict) or current_enabled.get("value") != applied.get("enabled"):
                changed_fields.append("ProxyEnable")
            if not isinstance(current_server, dict) or not handler._windows_proxy_server_matches_applied(
                current_server.get("value"), expected_server
            ):
                changed_fields.append("ProxyServer")
            still_points = handler._windows_proxy_still_points_to_torproxy(
                current, expected_server
            )

        elif operating_system == Os.Linux:
            host = str(applied.get("http.host") or "127.0.0.1")
            port = int(applied.get("http.port") or 0)
            if not 1 <= port <= 65535:
                raise ValueError("The saved GNOME proxy port is invalid.")
            handler = Handler(host, port)
            current = handler._gsettings_available_values()
            changed_fields = [
                key for key, expected in applied.items()
                if key not in current or _gvariant_value(current[key]) != expected
            ]
            still_points = handler._linux_proxy_still_points_to_torproxy(current)
        else:
            return {
                "owned": False,
                "snapshot_exists": True,
                "reason": "unsupported_platform",
                "detail": f"A TorProxy proxy snapshot exists, but proxy ownership cannot be checked on {operating_system}.",
                "proxy_still_points_to_torproxy": None,
                "changed_fields": [],
            }

        if changed_fields:
            return {
                "owned": False,
                "snapshot_exists": True,
                "reason": "external_change",
                "detail": (
                    "A previous TorProxy proxy snapshot exists, but the current operating-system "
                    "proxy no longer matches TorProxy's applied settings "
                    f"({', '.join(changed_fields)}). No automatic clear will be attempted."
                ),
                "proxy_still_points_to_torproxy": bool(still_points),
                "changed_fields": changed_fields,
            }

        return {
            "owned": True,
            "snapshot_exists": True,
            "reason": "owned",
            "detail": "The current operating-system proxy still matches the settings applied by TorProxy.",
            "proxy_still_points_to_torproxy": bool(still_points),
            "changed_fields": [],
        }
    except Exception as exc:
        logger.warning("Could not verify ownership of the saved system-proxy snapshot: %s", exc)
        return {
            "owned": False,
            "snapshot_exists": True,
            "reason": "inspection_failed",
            "detail": (
                "A previous TorProxy proxy snapshot exists, but current ownership "
                f"could not be verified ({type(exc).__name__}: {exc}). No automatic clear will be attempted."
            ),
            "proxy_still_points_to_torproxy": None,
            "changed_fields": [],
        }


def manage_proxy_detailed(
    host, port, action="clear", *, force: bool = False
) -> dict[str, Any]:
    """Apply or restore the system proxy with optional confirmed overwrite."""
    operating_system = get_os_name()
    if action not in {"set", "clear"}:
        raise ValueError("Detailed system-proxy results support only set and clear.")

    endpoint_host, endpoint_port = host, port
    if action == "clear":
        # A saved snapshot is authoritative: the app's current listener may have
        # moved since the proxy was originally applied.
        path = _snapshot_path()
        if path.is_file():
            try:
                snapshot = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(snapshot, dict) and snapshot.get("platform") == operating_system:
                    applied = snapshot.get("applied", {})
                    if operating_system == Os.Linux and isinstance(applied, dict):
                        endpoint_host = applied.get("http.host", endpoint_host)
                        endpoint_port = applied.get("http.port", endpoint_port)
                    elif operating_system == Os.Windows and isinstance(applied, dict):
                        server = applied.get("server")
                        endpoints = Handler._windows_proxy_server_endpoints(server)
                        if endpoints:
                            saved_endpoint = endpoints[0]
                            saved_host, separator, saved_port = saved_endpoint.rpartition(":")
                            if separator and saved_port.isdecimal():
                                endpoint_host = saved_host or endpoint_host
                                endpoint_port = int(saved_port)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                # The platform-specific restorer returns the structured
                # invalid-snapshot diagnostic without mutating OS settings.
                pass

    try:
        handler = Handler(endpoint_host, endpoint_port)
    except (TypeError, ValueError) as exc:
        return {
            "success": False,
            "reason": "invalid_endpoint",
            "detail": f"The system-proxy endpoint is invalid: {_exception_detail(exc)}",
            "proxy_still_points_to_torproxy": None,
            "changed_fields": [],
        }

    if operating_system == Os.Windows:
        if action == "set":
            return handler.set_windows_proxy_detailed(force=force)
        return handler.clear_windows_proxy_detailed()
    if operating_system == Os.Linux:
        if action == "set":
            return handler.set_linux_proxy_detailed(force=force)
        return handler.clear_linux_proxy_detailed()
    return {
        "success": False,
        "reason": "unsupported_platform",
        "detail": f"System proxy integration is not supported on {operating_system}.",
        "proxy_still_points_to_torproxy": None,
        "changed_fields": [],
    }


def manage_proxy(host, port, action="set"):
    """Compatibility boolean wrapper around the detailed system-proxy operation."""
    if action == "disable":
        try:
            handler = Handler(host, port)
            operating_system = get_os_name()
            if operating_system == Os.Windows:
                return bool(handler.disable_windows_proxy())
            if operating_system == Os.Linux:
                return bool(handler.disable_linux_proxy())
            logger.error("System proxy integration is not supported on %s.", operating_system)
            return False
        except Exception:
            logger.exception("Could not disable the system proxy.")
            return False
    try:
        return bool(manage_proxy_detailed(host, port, action).get("success"))
    except Exception:
        logger.exception("Could not manage the system proxy.")
        return False
