"""Read Snowflake/Meek presets from the selected Tor Expert Bundle, not the network."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .bridges import normalize_bridge_record

BUILTIN_BRIDGE_TYPES = ("snowflake", "meek")
# UI choice, then upstream preset aliases and the actual Tor transport name.
BUILTIN_BRIDGE_LABELS = {"snowflake": "Built-in Snowflake", "meek": "Built-in Meek"}
_PRESETS = {"snowflake": (("snowflake",), "snowflake"), "meek": (("meek-azure", "meek", "meek_lite"), "meek_lite")}
_PT_DIR = PurePosixPath("tor/pluggable_transports")
_PT_CONFIG = _PT_DIR / "pt_config.json"
_DEFAULTS = PurePosixPath("data/torrc-defaults")
_MAX_CONFIG = 1024 * 1024
_PLUGIN = re.compile(r"ClientTransportPlugin[ \t]+([a-z0-9_,]+)[ \t]+exec[ \t]+([^\s]+)(?:[ \t]+(.*))?")
_ARGUMENT = re.compile(r"[A-Za-z0-9_.:/?&=+@,%~-]+")


class BuiltinBridgeError(ValueError):
    """The selected installation cannot supply the requested built-in preset."""


@dataclass(frozen=True)
class BuiltinBridge:
    transport: str
    records: tuple[str, ...]
    executable: Path
    protocols: str
    arguments: tuple[str, ...]


def bridge_settings(mode: str, *, records: str = "", preset: str = "") -> dict:
    """Translate a saved mode into the common TorSettings constructor options."""
    if mode not in ("direct", "custom", "builtin"):
        raise ValueError("Unknown Tor bridge mode.")
    return {
        "bridge_mode": mode,
        "bridges": records if mode == "custom" else "",
        "builtin_bridge": preset if mode == "builtin" else "",
    }


def _member(archive: tarfile.TarFile, name: PurePosixPath, max_size: int):
    matches = [member for member in archive.getmembers() if PurePosixPath(member.name) == name]
    if not matches:
        raise FileNotFoundError(str(name))
    if len(matches) != 1 or not matches[0].isfile() or not 0 < matches[0].size <= max_size:
        raise BuiltinBridgeError("Bundle contains an invalid or ambiguous transport file.")
    stream = archive.extractfile(matches[0])
    if stream is None:
        raise BuiltinBridgeError("A required file inside the Tor Expert Bundle could not be read.")
    return stream


def _transport_filename(browser_path: str) -> str:
    """Safely rebase Tor Browser's PT path to the sibling Expert Bundle directory."""
    value = str(browser_path or "").replace("\\", "/").strip()
    if not value or any(char in value for char in ("\x00", "\n", "\r")):
        raise BuiltinBridgeError("The transport declaration contains an invalid executable path.")

    path_placeholder = "$" + "{pt_path}"
    extension_placeholder = "$" + "{pt_extension}"
    if path_placeholder in value or extension_placeholder in value:
        if value.count(path_placeholder) != 1 or not value.startswith(path_placeholder):
            raise BuiltinBridgeError("The transport declaration has an unsupported path placeholder.")
        value = value.replace(path_placeholder, "", 1)
        value = value.replace(extension_placeholder, ".exe" if os.name == "nt" else "")
        if "/" in value or "\\" in value:
            raise BuiltinBridgeError("The transport declaration contains an unexpected path component.")
        filename = value
    else:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts:
            raise BuiltinBridgeError("The transport declaration contains an unsafe executable path.")
        if path.parent.parts not in (
            ("TorBrowser", "Tor", "PluggableTransports"),
            ("PluggableTransports",),
            (),
        ):
            raise BuiltinBridgeError("The transport declaration has an unsupported executable path.")
        filename = path.name

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", filename):
        raise BuiltinBridgeError("The transport declaration has an invalid executable name.")
    if os.name == "nt" and not filename.casefold().endswith(".exe"):
        raise BuiltinBridgeError("The transport executable extension does not match Windows.")
    if os.name != "nt" and filename.casefold().endswith(".exe"):
        raise BuiltinBridgeError("The transport executable extension does not match this platform.")
    return filename


def _plugin_command(
    declarations, transport: str
) -> tuple[str, str, tuple[str, ...]]:
    """Return one exact upstream ClientTransportPlugin declaration for a PT."""
    matches = set()
    for value in declarations:
        if not isinstance(value, str):
            continue
        declaration = _PLUGIN.fullmatch(value.strip())
        if declaration is None:
            continue
        raw_protocols, browser_path, argument_text = declaration.groups()
        protocols = ",".join(
            item.strip().casefold()
            for item in raw_protocols.split(",")
            if item.strip()
        )
        if transport.casefold() not in protocols.split(","):
            continue
        filename = _transport_filename(browser_path)
        arguments = tuple((argument_text or "").split())
        if any(not _ARGUMENT.fullmatch(argument) for argument in arguments):
            raise BuiltinBridgeError("The bundled transport uses unsupported command arguments.")
        matches.add((protocols, filename, arguments))
    if len(matches) != 1:
        raise BuiltinBridgeError("No unique managed transport declaration was found for this preset.")
    return matches.pop()


def _digest(handle) -> bytes:
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.digest()


def load_builtin_bridge(tor_executable: Path, preset: str) -> BuiltinBridge:
    """Fail closed unless the selected managed release supplies a complete preset."""
    from updater import release_bundle_archive_digest

    if preset not in BUILTIN_BRIDGE_TYPES:
        raise BuiltinBridgeError("Unknown built-in bridge type.")
    label = BUILTIN_BRIDGE_LABELS[preset]
    aliases, transport = _PRESETS[preset]
    try:
        tor = Path(tor_executable).expanduser().resolve()
        root = tor.parent.parent
        tor_name = "tor.exe" if os.name == "nt" else "tor"
        expected = release_bundle_archive_digest(root) if tor == root / "tor" / tor_name else None
        if not expected:
            raise BuiltinBridgeError("Select a compatible Tor Expert Bundle from an official HTTPS download or an OpenPGP-verified import.")
        with root.with_name(root.name + ".tar.gz").open("rb") as bundle:
            if _digest(bundle).hex() != expected:
                raise BuiltinBridgeError("The selected bundle failed its archive integrity check. Reinstall it.")
            bundle.seek(0)
            with tarfile.open(fileobj=bundle, mode="r:gz") as archive:
                return _read_preset(root, archive, aliases, transport)
    except BuiltinBridgeError as exc:
        raise BuiltinBridgeError(f"{label} is unavailable: {exc}") from exc
    except (OSError, RuntimeError, ValueError, tarfile.TarError, EOFError) as exc:
        raise BuiltinBridgeError(f"{label} is unavailable: could not read the selected bundle's transport files.") from exc


def _read_preset(root: Path, archive: tarfile.TarFile, aliases, transport: str) -> BuiltinBridge:
    try:
        with _member(archive, _PT_CONFIG, _MAX_CONFIG) as config:
            metadata = json.load(config)
    except FileNotFoundError:
        raise BuiltinBridgeError("The bundle does not include pt_config.json.") from None
    if not isinstance(metadata, dict) or not isinstance(metadata.get("bridges"), dict):
        raise BuiltinBridgeError("The bundle has no supported built-in bridge catalog.")
    catalog = metadata["bridges"]
    selected_alias = next(
        (
            key for key in aliases
            if isinstance(catalog.get(key), list) and catalog[key]
        ),
        None,
    )
    if selected_alias is None:
        if any(key in catalog for key in aliases):
            raise BuiltinBridgeError("The bundle's selected preset has no usable bridge records.")
        raise BuiltinBridgeError("This bundle does not ship that preset.")
    entry = catalog[selected_alias]
    records = []
    for record in entry:
        if not isinstance(record, str) or any(ord(char) < 32 or ord(char) == 127 for char in record):
            raise BuiltinBridgeError("The preset contains a malformed bridge record.")
        try:
            canonical = normalize_bridge_record(record)
        except ValueError:
            raise BuiltinBridgeError("The preset contains a malformed bridge record.") from None
        if canonical.split(maxsplit=1)[0] != transport or "#" in canonical:
            raise BuiltinBridgeError("The preset contains an unexpected bridge transport or option.")
        records.append(canonical)
    plugins = metadata.get("pluggableTransports")
    if plugins is None:
        try:
            with _member(archive, _DEFAULTS, _MAX_CONFIG) as defaults:
                declarations = defaults.read().decode("utf-8").splitlines()
        except FileNotFoundError:
            raise BuiltinBridgeError("The bundle has no transport declarations.") from None
    elif isinstance(plugins, dict) and plugins:
        declarations = plugins.values()
    elif isinstance(plugins, dict):
        # Older managed bundles may have a placeholder object but keep the
        # effective declarations in their standard torrc-defaults file.
        try:
            with _member(archive, _DEFAULTS, _MAX_CONFIG) as defaults:
                declarations = defaults.read().decode("utf-8").splitlines()
        except FileNotFoundError:
            raise BuiltinBridgeError("The bundle has no transport declarations.") from None
        except UnicodeDecodeError as exc:
            raise BuiltinBridgeError("The bundle's torrc-defaults is not valid UTF-8.") from exc
    else:
        raise BuiltinBridgeError("The bundle has invalid managed transport declarations.")
    protocols, filename, arguments = _plugin_command(declarations, transport)
    member_path = _PT_DIR / filename
    plugin = root.joinpath(*member_path.parts)
    if plugin.resolve() != plugin or not plugin.is_file() or (os.name != "nt" and not os.access(plugin, os.X_OK)):
        raise BuiltinBridgeError("The bundled transport executable is missing, redirected, or not executable.")
    try:
        with _member(archive, member_path, 128 * 1024 * 1024) as original, plugin.open("rb") as installed:
            if _digest(original) != _digest(installed):
                raise BuiltinBridgeError("The installed transport differs from the verified archive. Reinstall this bundle.")
    except FileNotFoundError:
        raise BuiltinBridgeError("The transport executable is not in the verified archive.") from None
    return BuiltinBridge(
        transport=transport,
        records=tuple(dict.fromkeys(records)),
        executable=plugin,
        protocols=protocols,
        arguments=arguments,
    )
