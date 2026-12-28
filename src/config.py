"""Backward-compatible configuration facade using per-user, atomic storage."""
from __future__ import annotations

import ipaddress
import json
import os
import platform
import re
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

APP_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])).resolve()
SRC_ROOT = Path(__file__).resolve().parent
if SRC_ROOT.is_dir() and str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from set_proxy import get_os_name, Os  # noqa: E402
from torproxy.paths import user_directories  # noqa: E402
from torproxy.hotkeys import parse_hotkey  # noqa: E402
from torproxy.builtin_bridges import BUILTIN_BRIDGE_TYPES  # noqa: E402
from torproxy.bridges import (  # noqa: E402
    SUPPORTED_BRIDGE_TRANSPORTS,
    normalize_sni_hostname,
    parse_bridge_text,
)

IS_WINDOWS = get_os_name() == Os.Windows
IS_LINUX = get_os_name() == Os.Linux
IS_OTHER = not (IS_WINDOWS or IS_LINUX)
OS_NAME = get_os_name()
ARCHITECTURE = 64 if platform.architecture()[0].startswith("64") else 32
BUNDLE_DIR = str(user_directories().data / "bundles")
CHECKSUM_FILE = "sha256sums.txt"
TOR_BUNDLE_BASE_URL = "https://dist.torproject.org/torbrowser/"
TOR_BUNDLE_FALLBACK_URL = "https://archive.torproject.org/tor-package-archive/torbrowser/"
BRIDGE_PROFILE_TYPES = ("direct", *SUPPORTED_BRIDGE_TRANSPORTS, "mixed")


def _bridge_transport_for_text(text: str) -> str:
    """Infer the one transport used by a bridge list, or mixed when ambiguous."""
    parsed = parse_bridge_text(str(text or ""))
    if parsed.invalid_records:
        return "mixed"
    transports = set()
    for record in parsed.records:
        first = record.split(maxsplit=1)[0].casefold()
        transports.add(first if first in SUPPORTED_BRIDGE_TRANSPORTS else "direct")
    if not transports:
        return "direct"
    return next(iter(transports)) if len(transports) == 1 else "mixed"


CURRENT_CONFIG_SCHEMA = 11

DEFAULT_DATA: dict[str, Any] = {
    "schema_version": CURRENT_CONFIG_SCHEMA,
    "bridges": "",
    "bridge_transport": "direct",
    "bridge_profiles": {transport: "" for transport in BRIDGE_PROFILE_TYPES},
    "bridge": False,  # Compatibility mirror of bridge_mode, not a mode selector.
    "bridge_mode": "direct",
    "builtin_bridge": "snowflake",
    "auto_prune_bridges": False,
    "webtunnel_sni_imitation": "",
    "webtunnel_use_default_tls": True,
    "mode": "dark",
    "theme_preference": "system",
    "visual_theme": "violet",
    "connect_button_show_image": False,
    "window_border_width": 1,
    "language": "en",
    "seasonal_effect_event": "auto",
    "seasonal_effects_enabled": True,
    "tor_port": None,
    "tor_port_checked": False,
    "proxy_port": None,
    "proxy_port_checked": False,
    "http_proxy_enabled": True,
    "http_proxy_bind_all_interfaces": False,
    "tor_socks_bind_all_interfaces": False,
    "control_port": None,
    "control_port_checked": False,
    "dns_port": None,
    "dns_port_checked": False,
    "tor_path": None,
    "data_usage": 0,
    "MaxCircuitDirtiness": 600,
    "NewCircuitPeriod": 60,
    # Retained only to load older config.json files. Automatic NEWNYM rotation
    # is intentionally not exposed or scheduled by the current application.
    "newnym_interval": 0,
    "system_proxy_auto": True,
    "system_proxy_mode": "unchanged",
    "log_level": "INFO",
    "tor_log_max_mb": 50,
    "verify_tor_signatures": False,
    "updater_use_system_proxy": False,
    "tunnel_use_system_proxy": False,
    "kill_switch_enabled": False,
    "confirm_exit": True,
    "global_shortcut": "Ctrl+Alt+P",
    "bridge_probe_workers": 8,
    "primary_tor_instances": 1,
    "tor_backend_selection_mode": "balanced",
    "tor_service_workers": 4,
    "tor_services": [],
    "onion_hosting_services": [],
    "developer_tor_settings": {
        "bridge_mode": "direct",
        "bridges": "",
        "webtunnel_sni_imitation": "",
        "webtunnel_use_default_tls": True,
        "max_circuit_dirtiness_seconds": 600,
        "new_circuit_period_seconds": 60,
        "startup_timeout_seconds": 180,
        "shutdown_timeout_seconds": 5,
        "client_use_ipv4": True,
        "client_use_ipv6": True,
        "upstream_proxy_type": "none",
        "upstream_proxy_host": "",
        "upstream_proxy_port": 1080,
    },
}
LEGACY_KEYS = set(DEFAULT_DATA) | {"data_usage_bytes", "exclude_hosts", "blocked_hosts"}


class ConfigError(ValueError):
    """Configuration cannot be loaded or persisted safely."""


class Config:
    file_config = "config.json"
    default_data = DEFAULT_DATA

    def __init__(self) -> None:
        dirs = user_directories()
        self.path = dirs.config / self.file_config
        self._lock = threading.RLock()
        self.data: dict[str, Any] = dict(DEFAULT_DATA)

    def __getitem__(self, name: str) -> Any:
        with self._lock:
            return self.data[name] if name in self.data else self.default_data.get(name)

    def __setitem__(self, name: str, value: Any) -> None:
        self.update_many({name: value})

    def primary_bridge_options(self) -> dict[str, Any]:
        """Snapshot the connection choice without exposing inactive manual records."""
        with self._lock:
            mode = self["bridge_mode"]
            return {
                "bridge_mode": mode,
                "bridge_transport": self["bridge_transport"] if mode == "custom" else "",
                "bridges_enabled": mode != "direct",
                "bridges": self["bridges"] if mode == "custom" else "",
                "builtin_bridge": self["builtin_bridge"] if mode == "builtin" else "",
            }

    def replace_custom_bridges(self, expected: str, transport: str, replacement: str) -> bool:
        """Don't overwrite a profile or mode edited while bridge checks ran."""
        with self._lock:
            if (self["bridge_mode"], self["bridge_transport"], self["bridges"]) != ("custom", transport, expected):
                return False
            self.update_many({"bridges": replacement})
            return True

    def __getattr__(self, name: str) -> Any:
        if name in LEGACY_KEYS:
            return self[name]
        raise AttributeError(name)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in LEGACY_KEYS:
            self[name] = value
        else:
            object.__setattr__(self, name, value)

    @staticmethod
    def _validate(data: dict[str, Any]) -> None:
        if data.get("mode", "dark") not in {"dark", "light"}:
            raise ConfigError("mode must be 'dark' or 'light'.")
        if data.get("theme_preference", "system") not in {"system", "dark", "light"}:
            raise ConfigError("theme_preference must be 'system', 'dark', or 'light'.")
        if data.get("visual_theme", "violet") not in ("violet", "lagoon", "ember", "glacier"):
            raise ConfigError("Unknown visual theme.")
        if data.get("language", "en") not in {"en", "fa"}:
            raise ConfigError("language must be 'en' or 'fa'.")
        if data.get("seasonal_effect_event", "auto") not in {
            "auto", "christmas", "yalda-night", "nowruz", "pride-month", "programmers-day"
        }:
            raise ConfigError("seasonal_effect_event must be auto or a supported celebration key.")
        window_border_width = data.get("window_border_width", 1)
        if type(window_border_width) is not int or not 0 <= window_border_width <= 8:
            raise ConfigError("window_border_width must be an integer between 0 and 8.")
        if data.get("system_proxy_mode", "unchanged") not in {"set", "unchanged", "clear"}:
            raise ConfigError("system_proxy_mode must be 'set', 'unchanged', or 'clear'.")
        tor_log_max_mb = data.get("tor_log_max_mb", 50)
        if type(tor_log_max_mb) is not int or not 1 <= tor_log_max_mb <= 1024:
            raise ConfigError("tor_log_max_mb must be an integer between 1 and 1024.")

        shortcut = data.get("global_shortcut", "Ctrl+Alt+P")
        try:
            parsed_shortcut = parse_hotkey(shortcut)
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"global_shortcut is invalid: {exc}") from exc
        data["global_shortcut"] = parsed_shortcut.text
        for name in ("bridge", "proxy_port_checked", "tor_port_checked", "control_port_checked",
                     "dns_port_checked", "system_proxy_auto", "verify_tor_signatures", "updater_use_system_proxy", "tunnel_use_system_proxy", "confirm_exit",
                     "auto_prune_bridges", "kill_switch_enabled", "connect_button_show_image",
                     "seasonal_effects_enabled",
                     "http_proxy_enabled", "http_proxy_bind_all_interfaces",
                     "tor_socks_bind_all_interfaces",
                      "webtunnel_use_default_tls"):
            if name in data and type(data[name]) is not bool:
                raise ConfigError(f"{name} must be true or false.")
        bridge_mode = data.get("bridge_mode", "direct")
        if bridge_mode not in ("direct", "builtin", "custom"):
            raise ConfigError("bridge_mode must be direct, builtin, or custom.")
        if data.get("builtin_bridge") not in BUILTIN_BRIDGE_TYPES:
            raise ConfigError("builtin_bridge must be snowflake or meek.")
        data["bridge"] = bridge_mode != "direct"
        ports = []
        for name in ("proxy_port", "tor_port", "control_port", "dns_port"):
            value = data.get(name)
            if value is None or value == "":
                continue
            if type(value) is not int or not 1 <= value <= 65535:
                raise ConfigError(f"{name} must be an integer between 1 and 65535.")
            if data.get(name + "_checked"):
                ports.append(value)
        if len(ports) != len(set(ports)):
            raise ConfigError("Enabled listener ports must be distinct.")
        active_bridges = data.get("bridges", "")
        if not isinstance(active_bridges, str) or len(active_bridges) > 65536:
            raise ConfigError("bridges must be text of at most 65536 characters.")
        bridge_transport = data.get("bridge_transport", "direct")
        if bridge_transport not in BRIDGE_PROFILE_TYPES:
            raise ConfigError("bridge_transport must be a supported transport, direct, or mixed.")
        raw_bridge_profiles = data.get("bridge_profiles", {})
        if not isinstance(raw_bridge_profiles, dict):
            raise ConfigError("bridge_profiles must be an object.")
        unknown_bridge_profiles = set(raw_bridge_profiles).difference(BRIDGE_PROFILE_TYPES)
        if unknown_bridge_profiles:
            raise ConfigError(
                "Unsupported bridge profile types: " + ", ".join(sorted(unknown_bridge_profiles))
            )
        bridge_profiles = {transport: "" for transport in BRIDGE_PROFILE_TYPES}
        for transport, bridge_text in raw_bridge_profiles.items():
            if not isinstance(bridge_text, str) or len(bridge_text) > 65536:
                raise ConfigError(f"bridge_profiles.{transport} must be text of at most 65536 characters.")
            bridge_profiles[transport] = bridge_text
        # Keep the active Tor list and the selected transport's saved profile in sync.
        bridge_profiles[bridge_transport] = active_bridges
        data["bridge_profiles"] = bridge_profiles
        try:
            data["webtunnel_sni_imitation"] = normalize_sni_hostname(
                data.get("webtunnel_sni_imitation", "") or ""
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"webtunnel_sni_imitation is invalid: {exc}") from exc
        developer_defaults = DEFAULT_DATA["developer_tor_settings"]
        developer_settings = data.get("developer_tor_settings", developer_defaults)
        if not isinstance(developer_settings, dict):
            raise ConfigError("developer_tor_settings must be an object.")
        forbidden_developer_secrets = {
            "username", "password", "upstream_proxy_username", "upstream_proxy_password",
            "private_key", "client_private_key", "tor_private_key",
        }
        if forbidden_developer_secrets.intersection(developer_settings):
            raise ConfigError(
                "Developer Tor proxy credentials and private keys must be stored outside config.json."
            )
        unknown_developer_keys = set(developer_settings).difference(developer_defaults)
        if unknown_developer_keys:
            raise ConfigError(
                "Unsupported Developer Tor settings: " + ", ".join(sorted(unknown_developer_keys))
            )
        developer_settings = {**developer_defaults, **developer_settings}
        bridge_mode = developer_settings.get("bridge_mode")
        if bridge_mode not in {"direct", "custom", "main"}:
            raise ConfigError("Developer Tor bridge_mode must be direct, custom, or main.")
        developer_bridges = developer_settings.get("bridges", "")
        if not isinstance(developer_bridges, str) or len(developer_bridges) > 65536:
            raise ConfigError("Developer Tor bridges must be text of at most 65536 characters.")
        if bridge_mode == "custom":
            parsed_developer_bridges = parse_bridge_text(developer_bridges)
            if parsed_developer_bridges.invalid_records:
                raise ConfigError(
                    "Developer Tor contains invalid Bridge records: "
                    + " ".join(parsed_developer_bridges.errors[:3])
                )
            if not parsed_developer_bridges.records:
                raise ConfigError("Custom Bridge mode requires at least one valid Bridge record.")
        try:
            developer_settings["webtunnel_sni_imitation"] = normalize_sni_hostname(
                developer_settings.get("webtunnel_sni_imitation", "") or ""
            )
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"Developer Tor WebTunnel SNI is invalid: {exc}") from exc
        for key, minimum, maximum in (
            ("max_circuit_dirtiness_seconds", 10, 86400),
            ("new_circuit_period_seconds", 10, 86400),
            ("startup_timeout_seconds", 15, 900),
            ("shutdown_timeout_seconds", 1, 60),
        ):
            value = developer_settings.get(key)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ConfigError(f"Developer Tor {key} must be an integer between {minimum} and {maximum}.")
        if type(developer_settings.get("webtunnel_use_default_tls")) is not bool:
            raise ConfigError("Developer Tor webtunnel_use_default_tls must be true or false.")
        for key in ("client_use_ipv4", "client_use_ipv6"):
            if type(developer_settings.get(key)) is not bool:
                raise ConfigError(f"Developer Tor {key} must be true or false.")
        if not developer_settings["client_use_ipv4"] and not developer_settings["client_use_ipv6"]:
            raise ConfigError("Developer Tor must allow at least one IP address family.")
        proxy_type = developer_settings.get("upstream_proxy_type")
        if proxy_type not in {"none", "socks5", "https"}:
            raise ConfigError("Developer Tor upstream_proxy_type must be none, socks5, or https.")
        proxy_host = developer_settings.get("upstream_proxy_host", "")
        if not isinstance(proxy_host, str) or len(proxy_host) > 253:
            raise ConfigError("Developer Tor upstream proxy host is invalid.")
        if proxy_type != "none":
            proxy_host = proxy_host.strip()
            if (
                not proxy_host
                or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", proxy_host)
                or ".." in proxy_host
            ):
                raise ConfigError("Developer Tor upstream proxy host must be an IP address or DNS hostname.")
        proxy_port = developer_settings.get("upstream_proxy_port")
        if type(proxy_port) is not int or not 1 <= proxy_port <= 65535:
            raise ConfigError("Developer Tor upstream proxy port must be between 1 and 65535.")
        developer_settings["upstream_proxy_host"] = proxy_host
        data["developer_tor_settings"] = developer_settings

        if type(data.get("data_usage", 0)) is not int or data.get("data_usage", 0) < 0:
            raise ConfigError("data_usage must be a non-negative byte count.")
        interval = data.get("newnym_interval", 0)
        if type(interval) is not int or not 0 <= interval <= 86400000:
            raise ConfigError("newnym_interval must be a duration in milliseconds between 0 and 86400000.")
        new_circuit_period = data.get("NewCircuitPeriod", 60)
        if type(new_circuit_period) is not int or not 10 <= new_circuit_period <= 86400:
            raise ConfigError("NewCircuitPeriod must be an integer between 10 and 86400 seconds.")

        for worker_key in ("bridge_probe_workers", "tor_service_workers"):
            workers = data.get(worker_key, 8 if worker_key == "bridge_probe_workers" else 4)
            if type(workers) is not int or not 1 <= workers <= 8:
                raise ConfigError(f"{worker_key} must be an integer between 1 and 8.")

        primary_instances = data.get("primary_tor_instances", 1)
        if type(primary_instances) is not int or not 1 <= primary_instances <= 4:
            raise ConfigError("primary_tor_instances must be an integer between 1 and 4.")

        backend_selection_mode = data.get("tor_backend_selection_mode", "balanced")
        if (
            not isinstance(backend_selection_mode, str)
            or backend_selection_mode not in {"balanced", "latency"}
        ):
            raise ConfigError("tor_backend_selection_mode must be balanced or latency.")

        services = data.get("tor_services", [])
        if not isinstance(services, list) or len(services) > 32:
            raise ConfigError("tor_services must be a list containing at most 32 profiles.")
        service_ids: set[str] = set()
        claimed_service_ports: set[int] = set()
        primary_ports = {
            data.get("tor_port"), data.get("control_port"),
            data.get("dns_port"), data.get("proxy_port"),
        } - {None, ""}
        for index, profile in enumerate(services, start=1):
            if not isinstance(profile, dict):
                raise ConfigError(f"Tor service profile #{index} must be an object.")
            service_id = profile.get("id")
            if not isinstance(service_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", service_id):
                raise ConfigError(f"Tor service profile #{index} has an invalid ID.")
            if service_id in service_ids:
                raise ConfigError(f"Tor service ID '{service_id}' is duplicated.")
            service_ids.add(service_id)
            display_name = profile.get("display_name", service_id)
            if not isinstance(display_name, str) or not display_name.strip() or len(display_name) > 80:
                raise ConfigError(f"Tor service '{service_id}' needs a display name of at most 80 characters.")
            profile_ports = []
            for port_key in ("socks_port", "control_port"):
                port_value = profile.get(port_key)
                if type(port_value) is not int or not 1 <= port_value <= 65535:
                    raise ConfigError(f"Tor service '{service_id}' has an invalid {port_key}.")
                profile_ports.append(port_value)
            dns_value = profile.get("dns_port")
            if dns_value is not None and not (type(dns_value) is int and dns_value == 0):
                if type(dns_value) is not int or not 1 <= dns_value <= 65535:
                    raise ConfigError(f"Tor service '{service_id}' has an invalid dns_port.")
                profile_ports.append(dns_value)
            if len(profile_ports) != len(set(profile_ports)):
                raise ConfigError(f"Tor service '{service_id}' listener ports must be distinct.")
            if set(profile_ports) & primary_ports:
                raise ConfigError(f"Tor service '{service_id}' conflicts with a primary application listener port.")
            if set(profile_ports) & claimed_service_ports:
                raise ConfigError(f"Tor service '{service_id}' reuses a port assigned to another profile.")
            claimed_service_ports.update(profile_ports)
            for bool_key in ("bridge_enabled", "use_primary_bridges"):
                if type(profile.get(bool_key, False)) is not bool:
                    raise ConfigError(f"Tor service '{service_id}' {bool_key} must be true or false.")
            bridges = profile.get("bridges", "")
            if not isinstance(bridges, str) or len(bridges) > 65536:
                raise ConfigError(f"Tor service '{service_id}' bridges must be text of at most 65536 characters.")
            data_directory = profile.get("data_directory")
            if data_directory is not None and (not isinstance(data_directory, str) or len(data_directory) > 4096):
                raise ConfigError(f"Tor service '{service_id}' data_directory must be a path or null.")
            # New per-profile network options remain optional for old config files.
            if {"upstream_proxy_username", "upstream_proxy_password"}.intersection(profile):
                raise ConfigError(
                    f"Tor service '{service_id}' contains proxy credentials; store them outside config.json."
                )
            proxy_type = profile.get("upstream_proxy_type", "none")
            if not isinstance(proxy_type, str) or proxy_type not in {"none", "socks5", "https"}:
                raise ConfigError(f"Tor service '{service_id}' upstream_proxy_type must be none, socks5, or https.")
            proxy_host = profile.get("upstream_proxy_host", "")
            if not isinstance(proxy_host, str) or len(proxy_host) > 253:
                raise ConfigError(f"Tor service '{service_id}' upstream_proxy_host is invalid.")
            if proxy_type != "none":
                proxy_host = proxy_host.strip()
                if (
                    not proxy_host
                    or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", proxy_host)
                    or ".." in proxy_host
                ):
                    raise ConfigError(f"Tor service '{service_id}' upstream proxy host must be an IP address or DNS hostname.")
            proxy_port = profile.get("upstream_proxy_port", 1080)
            if type(proxy_port) is not int or not 1 <= proxy_port <= 65535:
                raise ConfigError(f"Tor service '{service_id}' upstream_proxy_port must be between 1 and 65535.")
            for key, default in (("client_use_ipv4", True), ("client_use_ipv6", True)):
                if type(profile.get(key, default)) is not bool:
                    raise ConfigError(f"Tor service '{service_id}' {key} must be true or false.")
            if not profile.get("client_use_ipv4", True) and not profile.get("client_use_ipv6", True):
                raise ConfigError(f"Tor service '{service_id}' must allow IPv4, IPv6, or both.")
            for key, minimum, maximum, default in (
                ("max_circuit_dirtiness_seconds", 10, 86400, 600),
                ("new_circuit_period_seconds", 10, 86400, 60),
                ("startup_timeout_seconds", 15, 900, 180),
                ("shutdown_timeout_seconds", 1, 60, 5),
            ):
                value = profile.get(key, default)
                if type(value) is not int or not minimum <= value <= maximum:
                    raise ConfigError(
                        f"Tor service '{service_id}' {key} must be between {minimum} and {maximum}."
                    )

        onion_services = data.get("onion_hosting_services", [])
        if not isinstance(onion_services, list) or len(onion_services) > 32:
            raise ConfigError("onion_hosting_services must be a list containing at most 32 services.")
        onion_ids: set[str] = set()
        for index, service in enumerate(onion_services, start=1):
            if not isinstance(service, dict):
                raise ConfigError(f"Onion Service #{index} must be an object.")
            forbidden_secret_fields = {
                "private_key", "client_private_key", "tor_private_key",
                "private_key_base64", "client_auth_private_key",
            }
            if forbidden_secret_fields.intersection(service):
                raise ConfigError(
                    f"Onion Service #{index} contains private key material; secrets must stay outside config.json."
                )
            service_id = service.get("id")
            if not isinstance(service_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", service_id):
                raise ConfigError(f"Onion Service #{index} has an invalid ID.")
            if service_id in onion_ids:
                raise ConfigError(f"Onion Service ID '{service_id}' is duplicated.")
            onion_ids.add(service_id)
            name = service.get("display_name")
            if not isinstance(name, str) or not name.strip() or len(name) > 80:
                raise ConfigError(f"Onion Service '{service_id}' needs a name of at most 80 characters.")
            try:
                host = ipaddress.ip_address(str(service.get("local_host", "")))
            except ValueError as exc:
                raise ConfigError(f"Onion Service '{service_id}' target must be a literal loopback IP.") from exc
            if not host.is_loopback:
                raise ConfigError(f"Onion Service '{service_id}' may forward only to a loopback target.")
            for key in ("local_port", "onion_port"):
                port = service.get(key)
                if type(port) is not int or not 1 <= port <= 65535:
                    raise ConfigError(f"Onion Service '{service_id}' has an invalid {key}.")
            if "port_mappings" in service:
                mappings = service["port_mappings"]
                if not isinstance(mappings, list) or not 1 <= len(mappings) <= 16:
                    raise ConfigError(
                        f"Onion Service '{service_id}' port_mappings must contain between 1 and 16 entries."
                    )
                onion_ports: set[int] = set()
                local_targets: set[tuple[str, int]] = set()
                for mapping_index, mapping in enumerate(mappings, start=1):
                    if not isinstance(mapping, dict):
                        raise ConfigError(
                            f"Onion Service '{service_id}' port mapping #{mapping_index} must be an object."
                        )
                    mapped_onion = mapping.get("onion_port")
                    mapped_local = mapping.get("local_port")
                    mapped_host = mapping.get("local_host")
                    if type(mapped_onion) is not int or not 1 <= mapped_onion <= 65535:
                        raise ConfigError(
                            f"Onion Service '{service_id}' port mapping #{mapping_index} has an invalid onion_port."
                        )
                    if type(mapped_local) is not int or not 1 <= mapped_local <= 65535:
                        raise ConfigError(
                            f"Onion Service '{service_id}' port mapping #{mapping_index} has an invalid local_port."
                        )
                    try:
                        mapped_ip = ipaddress.ip_address(str(mapped_host))
                    except ValueError as exc:
                        raise ConfigError(
                            f"Onion Service '{service_id}' port mapping #{mapping_index} must use a literal loopback IP."
                        ) from exc
                    if not mapped_ip.is_loopback:
                        raise ConfigError(
                            f"Onion Service '{service_id}' port mapping #{mapping_index} may forward only to loopback."
                        )
                    target = (str(mapped_ip), mapped_local)
                    if mapped_onion in onion_ports or target in local_targets:
                        raise ConfigError(
                            f"Onion Service '{service_id}' port mappings must use unique Onion ports and local targets."
                        )
                    onion_ports.add(mapped_onion)
                    local_targets.add(target)
                primary_mapping = (
                    int(service["onion_port"]),
                    str(host),
                    int(service["local_port"]),
                )
                if primary_mapping not in {
                    (int(item["onion_port"]), str(ipaddress.ip_address(str(item["local_host"]))), int(item["local_port"]))
                    for item in mappings
                }:
                    raise ConfigError(
                        f"Onion Service '{service_id}' port_mappings must include its primary local_host/local_port/onion_port mapping."
                    )
            for key in ("persistent", "auto_start"):
                if type(service.get(key)) is not bool:
                    raise ConfigError(f"Onion Service '{service_id}' {key} must be true or false.")
            if service.get("access_mode") not in {"public", "private"}:
                raise ConfigError(f"Onion Service '{service_id}' access_mode must be public or private.")
            public_key = service.get("client_public_key", "")
            if service["access_mode"] == "private":
                if not isinstance(public_key, str) or not re.fullmatch(r"[a-z2-7]{52}", public_key):
                    raise ConfigError(f"Onion Service '{service_id}' has an invalid v3 client public key.")
            elif public_key not in ("", None):
                raise ConfigError(f"Public Onion Service '{service_id}' cannot keep a client authorization key.")
            onion_address = service.get("service_id", "")
            if onion_address and (
                not isinstance(onion_address, str)
                or not re.fullmatch(r"[a-z2-7]{56}", onion_address)
            ):
                raise ConfigError(f"Onion Service '{service_id}' has an invalid v3 address identifier.")

    @staticmethod
    def _prepare_bridge_profiles(data: dict[str, Any], source: dict[str, Any]) -> None:
        """Migrate the connection mode and seed per-transport manual history."""
        if "bridge_mode" not in source:
            data["bridge_mode"] = "custom" if source.get("bridge") is True else "direct"
        active_text = data.get("bridges", "")
        raw_profiles = source.get("bridge_profiles")
        profiles = {transport: "" for transport in BRIDGE_PROFILE_TYPES}
        if isinstance(raw_profiles, dict):
            profiles.update(raw_profiles)

        if "bridge_profiles" in source and not isinstance(raw_profiles, dict):
            raise ConfigError("bridge_profiles must be an object.")
        if "bridge_transport" in source:
            requested_transport = source["bridge_transport"]
            if requested_transport not in BRIDGE_PROFILE_TYPES:
                raise ConfigError("bridge_transport must be a supported transport, direct, or mixed.")
        else:
            requested_transport = _bridge_transport_for_text(active_text)

        if not isinstance(raw_profiles, dict):
            profiles[requested_transport] = str(active_text or "")
        elif active_text:
            # The legacy bridges field is still the exact list used by Tor at
            # startup, so it remains authoritative for the active profile.
            profiles[requested_transport] = str(active_text)
        elif "bridges" not in source and profiles.get(requested_transport):
            data["bridges"] = profiles[requested_transport]

        # Migrate the former empty Snowflake/Meek profile choice to a
        # bundle-supplied preset. Non-empty saved manual profiles remain custom.
        if (
            data.get("bridge_mode") == "custom"
            and source.get("bridge") is True
            and not str(active_text or "").strip()
            and not str(profiles.get(requested_transport, "") or "").strip()
            and requested_transport in {"snowflake", "meek_lite"}
        ):
            data["bridge_mode"] = "builtin"
            data["builtin_bridge"] = (
                "meek" if requested_transport == "meek_lite" else "snowflake"
            )

        data["bridge_transport"] = requested_transport
        data["bridge_profiles"] = profiles

    def _save_data(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(data)
        payload["schema_version"] = CURRENT_CONFIG_SCHEMA
        fd, temp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            if os.name != "nt":
                os.chmod(temp_name, 0o600)
            os.replace(temp_name, self.path)
        except OSError as exc:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise ConfigError(f"Could not persist configuration in {self.path}: {exc}") from exc

    def update_many(self, values: dict[str, Any]) -> None:
        """Validate and persist a group of settings as one locked atomic update."""
        unknown = set(values).difference(LEGACY_KEYS)
        if unknown:
            raise KeyError(f"Unsupported configuration settings: {', '.join(sorted(unknown))}")
        with self._lock:
            new_data = dict(self.data)
            new_data.update(values)
            if "bridge" in values and "bridge_mode" not in values:
                if values["bridge"] is False:
                    new_data["bridge_mode"] = "direct"
                elif values["bridge"] is True and self.data.get("bridge_mode") != "builtin":
                    new_data["bridge_mode"] = "custom"
            if "bridge_transport" in values:
                previous_transport = self.data.get("bridge_transport", "direct")
                selected_transport = values["bridge_transport"]
                profiles = dict(values.get("bridge_profiles", new_data.get("bridge_profiles") or {}))
                if "bridge_profiles" not in values and selected_transport != previous_transport:
                    profiles[previous_transport] = str(self.data.get("bridges") or "")
                if "bridges" not in values:
                    new_data["bridges"] = str(profiles.get(selected_transport, "") or "")
                elif "bridge_profiles" not in values:
                    profiles[selected_transport] = str(values.get("bridges") or "")
                new_data["bridge_profiles"] = profiles
            elif "bridges" in values and "bridge_profiles" not in values:
                profiles = dict(new_data.get("bridge_profiles") or {})
                selected_transport = new_data.get("bridge_transport", "direct")
                profiles[selected_transport] = str(values["bridges"] or "")
                new_data["bridge_profiles"] = profiles
            self._validate(new_data)
            self._save_data(new_data)
            self.data = new_data

    def save_config(self, data: str) -> None:
        try:
            payload = json.loads(data)
            if not isinstance(payload, dict):
                raise ConfigError("Configuration root must be a JSON object.")
            with self._lock:
                merged = dict(DEFAULT_DATA)
                merged.update(payload)
                schema_version = payload.get("schema_version", 1)
                if "theme_preference" not in payload:
                    # Older exports stored only the effective theme. Preserve
                    # that explicit choice instead of silently switching users
                    # to system-following mode on import.
                    merged["theme_preference"] = payload.get("mode", "dark")
                if type(schema_version) is not int or schema_version < 2:
                    merged["verify_tor_signatures"] = False
                if type(schema_version) is not int or schema_version < 4:
                    # system_proxy_auto existed in schema 3 but had no UI or
                    # runtime behavior. Its old False value was not a user choice.
                    merged["system_proxy_auto"] = True
                    if merged.get("window_border_width") == 2:
                        merged["window_border_width"] = 1
                if type(schema_version) is not int or schema_version < 5:
                    # Two was the previous built-in default for the primary Tor
                    # pool. Move that old default to one, while retaining other
                    # explicitly selected pool sizes.
                    if merged.get("primary_tor_instances") == 2:
                        merged["primary_tor_instances"] = 1
                self._prepare_bridge_profiles(merged, payload)
                self._validate(merged)
                self._save_data(merged)
                self.data = merged
        except json.JSONDecodeError as exc:
            raise ConfigError(f"Invalid JSON configuration: {exc}") from exc

    def get_config(self) -> str:
        with self._lock:
            return json.dumps(self.data)

    def json_format(self, data: str) -> dict[str, Any]:
        try:
            value = json.loads(data)
        except json.JSONDecodeError:
            return dict(DEFAULT_DATA)
        return value if isinstance(value, dict) else dict(DEFAULT_DATA)

    @staticmethod
    def json_to_text(data: dict[str, Any]) -> str:
        return json.dumps(data, indent=2, sort_keys=True)

    def load(self) -> dict[str, Any]:
        with self._lock:
            if not self.path.exists():
                legacy_path = APP_ROOT / self.file_config
                source = legacy_path if legacy_path != self.path and legacy_path.is_file() else None
                if source:
                    try:
                        raw = json.loads(source.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError) as exc:
                        raise ConfigError(f"Could not migrate legacy config {source}: {exc}") from exc
                    if not isinstance(raw, dict):
                        raise ConfigError("Legacy configuration root must be a JSON object.")
                    merged = dict(DEFAULT_DATA)
                    merged.update({key: value for key, value in raw.items() if key in LEGACY_KEYS})
                else:
                    merged = dict(DEFAULT_DATA)
                if source is not None:
                    legacy_schema = raw.get("schema_version", 1)
                    if "theme_preference" not in raw:
                        merged["theme_preference"] = raw.get("mode", "dark")
                    if type(legacy_schema) is not int or legacy_schema < 2:
                        merged["verify_tor_signatures"] = False
                    if type(legacy_schema) is not int or legacy_schema < 4:
                        merged["system_proxy_auto"] = True
                        if merged.get("window_border_width") == 2:
                            merged["window_border_width"] = 1
                    if type(legacy_schema) is not int or legacy_schema < 5:
                        if merged.get("primary_tor_instances") == 2:
                            merged["primary_tor_instances"] = 1
                self._prepare_bridge_profiles(merged, raw if source is not None else {})
                self._validate(merged)
                self._save_data(merged)
                self.data = merged
                return dict(self.data)
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise ConfigError(f"Could not read configuration {self.path}: {exc}") from exc
            if not isinstance(raw, dict):
                raise ConfigError("Configuration root must be a JSON object.")
            merged = dict(DEFAULT_DATA)
            merged.update({key: value for key, value in raw.items() if key in LEGACY_KEYS})
            schema_version = raw.get("schema_version", 1)
            migrated = "theme_preference" not in raw or "bridge_mode" not in raw
            if "theme_preference" not in raw:
                merged["theme_preference"] = raw.get("mode", "dark")
            if type(schema_version) is not int or schema_version < 2:
                merged["verify_tor_signatures"] = False
                migrated = True
            if type(schema_version) is not int or schema_version < 4:
                merged["system_proxy_auto"] = True
                if merged.get("window_border_width") == 2:
                    merged["window_border_width"] = 1
                migrated = True
            if type(schema_version) is not int or schema_version < 5:
                if merged.get("primary_tor_instances") == 2:
                    merged["primary_tor_instances"] = 1
                migrated = True
            self._prepare_bridge_profiles(merged, raw)
            if migrated or type(schema_version) is not int or schema_version < CURRENT_CONFIG_SCHEMA:
                # _save_data() normalizes the persisted payload, but does not
                # mutate its input. Keep the in-memory snapshot on the same
                # schema version as the file written to disk.
                merged["schema_version"] = CURRENT_CONFIG_SCHEMA
                self._validate(merged)
                self._save_data(merged)
            else:
                self._validate(merged)
            self.data = merged
            return dict(self.data)

    def save(self) -> None:
        with self._lock:
            self._validate(self.data)
            self._save_data(self.data)

    def get(self, item: str, default=None):
        value = self[item]
        return default if value is None else value


CONFIG = Config()
