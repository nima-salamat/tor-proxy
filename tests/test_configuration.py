import json

import pytest

from config import (
    CURRENT_CONFIG_SCHEMA,
    Config as AppConfig,
    ConfigError as AppConfigError,
    DEFAULT_DATA,
)
from torproxy.configuration import ConfigStore, ConfigurationError, TorProxyConfig, migrate_legacy_config


def test_missing_configuration_creates_defaults_atomically(tmp_path):
    path = tmp_path / "config" / "config.json"
    store = ConfigStore(path)
    config = store.load()
    assert config.proxy_host == "127.0.0.1"
    assert config.system_proxy_auto is False
    assert store.load() == config
    assert json.loads(path.read_text())["schema_version"] == 1


def test_legacy_settings_are_migrated(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"mode": "light", "bridge": True, "bridges": "obfs4 abc:1", "tor_port": 9052}))
    config = ConfigStore(path).load()
    assert config.mode == "light"
    assert config.bridge_enabled is True
    assert config.bridges == "obfs4 abc:1"
    assert config.socks_port == 9052


def test_corrupt_configuration_fails_with_actionable_error(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{broken")
    with pytest.raises(ConfigurationError, match="Cannot read configuration"):
        ConfigStore(path).load()


def test_non_loopback_proxy_is_rejected():
    with pytest.raises(ConfigurationError, match="loopback"):
        TorProxyConfig(proxy_host="0.0.0.0")


def test_typed_configuration_requires_explicit_opt_in_for_wildcard_proxy_host():
    from torproxy.configuration import TorProxyConfig, ConfigurationError

    with pytest.raises(ConfigurationError, match="proxy_host"):
        TorProxyConfig(proxy_host="0.0.0.0")
    config = TorProxyConfig(proxy_host="0.0.0.0", proxy_allow_remote=True)
    assert config.proxy_allow_remote is True
    migrated = migrate_legacy_config({"http_proxy_bind_all_interfaces": True})
    assert migrated["proxy_allow_remote"] is True
    assert migrated["proxy_host"] == "0.0.0.0"
    with pytest.raises(ConfigurationError, match="proxy_allow_remote"):
        TorProxyConfig(proxy_allow_remote=1)


def test_duplicate_ports_are_rejected():
    with pytest.raises(ConfigurationError, match="distinct"):
        TorProxyConfig(proxy_port=9050, socks_port=9050)


def test_legacy_migration_preserves_supported_values():
    migrated = migrate_legacy_config({"mode": "light", "newnym_interval": 30000, "data_usage": 123})
    assert migrated["mode"] == "light"
    assert migrated["newnym_interval_seconds"] == 30
    assert migrated["data_usage_bytes"] == 123

def test_app_configuration_defaults_openpgp_signature_verification_to_off():
    assert DEFAULT_DATA["verify_tor_signatures"] is False


def test_previous_default_on_openpgp_preference_is_migrated_to_off(tmp_path):
    from config import Config as AppConfig

    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "verify_tor_signatures": True,
        "mode": "dark",
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()

    assert loaded["verify_tor_signatures"] is False
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == CURRENT_CONFIG_SCHEMA
    assert saved["verify_tor_signatures"] is False
    assert saved["theme_preference"] == "dark"


def test_schema_two_preserves_an_explicit_openpgp_opt_in(tmp_path):
    from config import Config as AppConfig

    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "schema_version": 2,
        "verify_tor_signatures": True,
        "mode": "dark",
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()
    assert loaded["verify_tor_signatures"] is True
    assert loaded["theme_preference"] == "dark"
    assert json.loads(path.read_text(encoding="utf-8"))["schema_version"] == CURRENT_CONFIG_SCHEMA


def test_connect_button_image_preference_defaults_off_and_persists(tmp_path):
    assert DEFAULT_DATA["connect_button_show_image"] is False

    store = AppConfig()
    store.path = tmp_path / "connect-button-config.json"
    loaded = store.load()
    assert loaded["connect_button_show_image"] is False

    store["connect_button_show_image"] = True
    assert json.loads(store.path.read_text(encoding="utf-8"))["connect_button_show_image"] is True

    reloaded = AppConfig()
    reloaded.path = store.path
    assert reloaded.load()["connect_button_show_image"] is True

    invalid = dict(DEFAULT_DATA)
    invalid["connect_button_show_image"] = "yes"
    with pytest.raises(AppConfigError, match="connect_button_show_image"):
        AppConfig._validate(invalid)


def test_new_install_uses_system_theme_preference_by_default(tmp_path):
    assert DEFAULT_DATA["theme_preference"] == "system"

    store = AppConfig()
    store.path = tmp_path / "fresh-config.json"
    loaded = store.load()

    assert loaded["theme_preference"] == "system"
    assert loaded["primary_tor_instances"] == 1
    saved = json.loads(store.path.read_text(encoding="utf-8"))
    assert saved["theme_preference"] == "system"
    assert saved["primary_tor_instances"] == 1


def test_existing_theme_preference_is_preserved_during_schema_migration(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "schema_version": 2,
        "mode": "light",
        "verify_tor_signatures": True,
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()

    assert loaded["mode"] == "light"
    assert loaded["theme_preference"] == "light"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == CURRENT_CONFIG_SCHEMA
    assert saved["theme_preference"] == "light"
    assert saved["verify_tor_signatures"] is True


def test_theme_preference_accepts_system_light_and_dark_but_rejects_other_values():
    for preference in ("system", "light", "dark"):
        data = dict(DEFAULT_DATA)
        data["theme_preference"] = preference
        AppConfig._validate(data)

    data = dict(DEFAULT_DATA)
    data["theme_preference"] = "automatic"
    with pytest.raises(AppConfigError, match="theme_preference"):
        AppConfig._validate(data)


def test_app_configuration_defaults_to_no_sni_override_and_normalizes_custom_host():
    data = dict(DEFAULT_DATA)
    assert data["webtunnel_sni_imitation"] == ""
    data["webtunnel_sni_imitation"] = "WWW.Example.COM."
    AppConfig._validate(data)
    assert data["webtunnel_sni_imitation"] == "www.example.com"


def test_app_configuration_rejects_invalid_sni_override():
    data = dict(DEFAULT_DATA)
    data["webtunnel_sni_imitation"] = "https://example.com/path"
    with pytest.raises(AppConfigError, match="webtunnel_sni_imitation is invalid"):
        AppConfig._validate(data)



def test_kill_switch_setting_defaults_to_off_and_requires_boolean_values():
    from torproxy.configuration import TorProxyConfig

    assert DEFAULT_DATA["kill_switch_enabled"] is False
    assert TorProxyConfig().kill_switch_enabled is False

    data = dict(DEFAULT_DATA)
    data["kill_switch_enabled"] = 1
    with pytest.raises(AppConfigError, match="kill_switch_enabled"):
        AppConfig._validate(data)

    with pytest.raises(ConfigurationError, match="Boolean"):
        TorProxyConfig(kill_switch_enabled=1)


def test_kill_switch_preference_survives_typed_legacy_migration():
    migrated = migrate_legacy_config({"kill_switch_enabled": True})
    assert migrated["kill_switch_enabled"] is True
    assert TorProxyConfig(**migrated).kill_switch_enabled is True



def test_config_store_persists_the_kill_switch_preference(tmp_path):
    path = tmp_path / "config.json"
    store = ConfigStore(path)
    store.save(TorProxyConfig(kill_switch_enabled=True))

    loaded = store.load()
    assert loaded.kill_switch_enabled is True
    assert json.loads(path.read_text(encoding="utf-8"))["kill_switch_enabled"] is True


def test_isolated_tor_profiles_and_worker_counts_are_persisted(tmp_path):
    store = AppConfig()
    store.path = tmp_path / "config.json"
    store.load()
    profile = {
        "id": "personal",
        "display_name": "Personal",
        "socks_port": 19155,
        "control_port": 19156,
        "dns_port": 19157,
        "use_primary_bridges": True,
        "bridge_enabled": False,
        "bridges": "",
        "data_directory": None,
    }

    store.update_many({
        "bridge_probe_workers": 6,
        "tor_service_workers": 3,
        "tor_services": [profile],
    })

    reloaded = AppConfig()
    reloaded.path = store.path
    loaded = reloaded.load()
    assert loaded["bridge_probe_workers"] == 6
    assert loaded["tor_service_workers"] == 3
    assert loaded["tor_services"] == [profile]


def test_tor_worker_settings_are_bounded_to_eight():
    for key in ("bridge_probe_workers", "tor_service_workers"):
        for invalid in (0, 9, True, "4"):
            data = dict(DEFAULT_DATA)
            data[key] = invalid
            with pytest.raises(AppConfigError, match=key):
                AppConfig._validate(data)


def test_primary_tor_instance_count_is_bounded_to_four():
    for invalid in (0, 5, True, "2"):
        data = dict(DEFAULT_DATA)
        data["primary_tor_instances"] = invalid
        with pytest.raises(AppConfigError, match="primary_tor_instances"):
            AppConfig._validate(data)


def test_primary_tor_instances_default_to_one_when_missing():
    assert DEFAULT_DATA["primary_tor_instances"] == 1
    data = dict(DEFAULT_DATA)
    data.pop("primary_tor_instances")
    AppConfig._validate(data)


@pytest.mark.parametrize(("saved_count", "expected_count"), [(2, 1), (3, 3), (4, 4)])
def test_schema_four_migrates_old_primary_pool_default_and_preserves_custom_sizes(
    tmp_path, saved_count, expected_count
):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "schema_version": 4,
        "primary_tor_instances": saved_count,
        "theme_preference": "system",
        "mode": "dark",
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()

    assert loaded["primary_tor_instances"] == expected_count
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == CURRENT_CONFIG_SCHEMA
    assert saved["primary_tor_instances"] == expected_count


def test_primary_backend_selection_mode_is_validated():
    assert DEFAULT_DATA["tor_backend_selection_mode"] == "balanced"
    for invalid in ("fastest", "", None, True, ["latency"]):
        data = dict(DEFAULT_DATA)
        data["tor_backend_selection_mode"] = invalid
        with pytest.raises(AppConfigError, match="tor_backend_selection_mode"):
            AppConfig._validate(data)

    data = dict(DEFAULT_DATA)
    data["tor_backend_selection_mode"] = "latency"
    AppConfig._validate(data)


def test_tor_service_profiles_reject_duplicate_ids_and_listener_ports():
    profile = {
        "id": "personal",
        "display_name": "Personal",
        "socks_port": 19155,
        "control_port": 19156,
        "dns_port": 19157,
        "use_primary_bridges": True,
        "bridge_enabled": False,
        "bridges": "",
        "data_directory": None,
    }
    data = dict(DEFAULT_DATA)
    data["tor_services"] = [profile, dict(profile)]
    with pytest.raises(AppConfigError, match="duplicated"):
        AppConfig._validate(data)

    second = dict(profile, id="work", socks_port=19157, control_port=19158, dns_port=None)
    data["tor_services"] = [profile, second]
    with pytest.raises(AppConfigError, match="reuses a port"):
        AppConfig._validate(data)


def test_tor_service_dns_port_rejects_boolean_values():
    data = dict(DEFAULT_DATA)
    data["tor_services"] = [{
        "id": "work",
        "display_name": "Work",
        "socks_port": 19155,
        "control_port": 19156,
        "dns_port": False,
        "use_primary_bridges": True,
        "bridge_enabled": False,
        "bridges": "",
        "data_directory": None,
    }]
    with pytest.raises(AppConfigError, match="dns_port"):
        AppConfig._validate(data)


def test_tor_service_profiles_cannot_reuse_primary_listener_ports():
    data = dict(DEFAULT_DATA)
    data["proxy_port"] = 18888
    data["tor_services"] = [{
        "id": "work",
        "display_name": "Work",
        "socks_port": 18888,
        "control_port": 19156,
        "dns_port": None,
        "use_primary_bridges": True,
        "bridge_enabled": False,
        "bridges": "",
        "data_directory": None,
    }]
    with pytest.raises(AppConfigError, match="primary application listener"):
        AppConfig._validate(data)



def test_http_proxy_lan_binding_defaults_off_and_requires_boolean():
    assert DEFAULT_DATA["http_proxy_bind_all_interfaces"] is False
    data = dict(DEFAULT_DATA)
    data["http_proxy_bind_all_interfaces"] = True
    AppConfig._validate(data)
    data["http_proxy_bind_all_interfaces"] = 1
    with pytest.raises(AppConfigError, match="http_proxy_bind_all_interfaces"):
        AppConfig._validate(data)


def test_http_proxy_preference_defaults_enabled_and_requires_a_boolean():
    assert DEFAULT_DATA["http_proxy_enabled"] is True
    assert TorProxyConfig().http_proxy_enabled is True

    data = dict(DEFAULT_DATA)
    for invalid in (0, 1, "true", None):
        data["http_proxy_enabled"] = invalid
        with pytest.raises(AppConfigError, match="http_proxy_enabled"):
            AppConfig._validate(data)

    with pytest.raises(ConfigurationError, match="Boolean"):
        TorProxyConfig(http_proxy_enabled=1)


def test_http_proxy_preference_survives_typed_legacy_migration():
    migrated = migrate_legacy_config({"http_proxy_enabled": False})
    assert migrated["http_proxy_enabled"] is False
    assert TorProxyConfig(**migrated).http_proxy_enabled is False



def test_main_socks_gateway_lan_access_defaults_off_and_requires_boolean():
    assert DEFAULT_DATA["tor_socks_bind_all_interfaces"] is False
    data = dict(DEFAULT_DATA)
    data["tor_socks_bind_all_interfaces"] = True
    AppConfig._validate(data)
    data["tor_socks_bind_all_interfaces"] = 1
    with pytest.raises(AppConfigError, match="tor_socks_bind_all_interfaces"):
        AppConfig._validate(data)


def test_typed_configuration_requires_explicit_socks_remote_opt_in():
    with pytest.raises(ConfigurationError, match="socks_host"):
        TorProxyConfig(socks_host="0.0.0.0")
    config = TorProxyConfig(socks_host="0.0.0.0", socks_allow_remote=True)
    assert config.socks_allow_remote is True
    migrated = migrate_legacy_config({"tor_socks_bind_all_interfaces": True})
    assert migrated["socks_allow_remote"] is True
    assert migrated["socks_host"] == "0.0.0.0"
    with pytest.raises(ConfigurationError, match="socks_allow_remote"):
        TorProxyConfig(socks_allow_remote=1)

def test_application_language_defaults_to_english_and_validates_supported_values():
    assert DEFAULT_DATA["language"] == "en"

    for language in ("en", "fa"):
        data = dict(DEFAULT_DATA)
        data["language"] = language
        AppConfig._validate(data)

    data = dict(DEFAULT_DATA)
    data["language"] = "ar"
    with pytest.raises(AppConfigError, match="language"):
        AppConfig._validate(data)



def test_application_language_persists_across_configuration_reload(tmp_path):
    store = AppConfig()
    store.path = tmp_path / "config" / "config.json"

    assert store.load()["language"] == "en"
    store["language"] = "fa"

    reloaded = AppConfig()
    reloaded.path = store.path
    assert reloaded.load()["language"] == "fa"



def test_window_border_width_defaults_to_one_and_accepts_zero_through_eight():
    assert DEFAULT_DATA["window_border_width"] == 1

    for width in range(9):
        data = dict(DEFAULT_DATA)
        data["window_border_width"] = width
        AppConfig._validate(data)

    for invalid in (-1, 9, 2.5, True, "2", None):
        data = dict(DEFAULT_DATA)
        data["window_border_width"] = invalid
        with pytest.raises(AppConfigError, match="window_border_width"):
            AppConfig._validate(data)



def test_schema_three_migrates_unused_automatic_proxy_default_and_frame_default(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "schema_version": 3,
        "system_proxy_auto": False,
        "window_border_width": 2,
        "mode": "dark",
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()
    saved = json.loads(path.read_text(encoding="utf-8"))

    assert loaded["system_proxy_auto"] is True
    assert loaded["window_border_width"] == 1
    assert saved["schema_version"] == CURRENT_CONFIG_SCHEMA


def test_schema_four_preserves_an_explicit_manual_system_proxy_preference(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "schema_version": 4,
        "system_proxy_auto": False,
        "window_border_width": 3,
        "theme_preference": "system",
        "mode": "dark",
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()

    assert loaded["system_proxy_auto"] is False
    assert loaded["window_border_width"] == 3


def test_system_proxy_automatic_preference_requires_a_boolean():
    assert DEFAULT_DATA["system_proxy_auto"] is True

    for value in (True, False):
        data = dict(DEFAULT_DATA)
        data["system_proxy_auto"] = value
        AppConfig._validate(data)

    for value in (1, 0, "true", None):
        data = dict(DEFAULT_DATA)
        data["system_proxy_auto"] = value
        with pytest.raises(AppConfigError, match="system_proxy_auto"):
            AppConfig._validate(data)


def test_global_tor_log_size_preference_defaults_persists_and_validates(tmp_path):
    assert DEFAULT_DATA["tor_log_max_mb"] == 50

    store = AppConfig()
    store.path = tmp_path / "tor-log-config.json"
    loaded = store.load()
    assert loaded["tor_log_max_mb"] == 50
    assert json.loads(store.path.read_text(encoding="utf-8"))["schema_version"] == CURRENT_CONFIG_SCHEMA

    store["tor_log_max_mb"] = 128
    assert json.loads(store.path.read_text(encoding="utf-8"))["tor_log_max_mb"] == 128

    for valid in (1, 50, 1024):
        data = dict(DEFAULT_DATA)
        data["tor_log_max_mb"] = valid
        AppConfig._validate(data)

    for invalid in (0, 1025, True, 50.5, "50", None):
        data = dict(DEFAULT_DATA)
        data["tor_log_max_mb"] = invalid
        with pytest.raises(AppConfigError, match="tor_log_max_mb"):
            AppConfig._validate(data)



def test_replace_custom_bridges_refuses_to_overwrite_a_different_mode_or_profile(tmp_path):
    store = AppConfig()
    store.path = tmp_path / "bridge-profile-race.json"
    store.load()
    first = (
        "webtunnel 192.0.2.10:443 "
        "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1"
    )
    updated = first + "\n" + (
        "webtunnel 192.0.2.11:443 "
        "B1B2C3D4E5F60718293A4B5C6D7E8F9012345678 url=https://bridge.example/ ver=0.0.1"
    )
    store.update_many({
        "bridge_mode": "custom",
        "bridge": True,
        "bridge_transport": "webtunnel",
        "bridges": first,
    })

    assert not store.replace_custom_bridges("stale list", "webtunnel", updated)
    store.update_many({"bridge_mode": "builtin", "builtin_bridge": "snowflake"})
    assert not store.replace_custom_bridges(first, "webtunnel", updated)
    assert store["bridges"] == first



def test_empty_legacy_snowflake_profile_migrates_to_builtin_mode(tmp_path):
    from config import Config as AppConfig

    path = tmp_path / "legacy-snowflake.json"
    path.write_text(json.dumps({
        "schema_version": 9,
        "bridge": True,
        "bridge_mode": "custom",
        "bridge_transport": "snowflake",
        "bridges": "",
        "bridge_profiles": {"snowflake": ""},
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()

    assert loaded["bridge_mode"] == "builtin"
    assert loaded["builtin_bridge"] == "snowflake"
    assert loaded["bridge"] is True
    assert loaded["bridges"] == ""
    assert loaded["schema_version"] == CURRENT_CONFIG_SCHEMA


def test_empty_legacy_meek_profile_migrates_to_builtin_mode(tmp_path):
    from config import Config as AppConfig

    path = tmp_path / "legacy-meek.json"
    path.write_text(json.dumps({
        "schema_version": 9,
        "bridge": True,
        "bridge_mode": "custom",
        "bridge_transport": "meek_lite",
        "bridges": "",
        "bridge_profiles": {"meek_lite": ""},
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()

    assert loaded["bridge_mode"] == "builtin"
    assert loaded["builtin_bridge"] == "meek"
    assert loaded["bridge"] is True


def test_nonempty_manual_snowflake_profile_is_not_migrated_to_builtin(tmp_path):
    from config import Config as AppConfig

    manual = (
        "snowflake 192.0.2.3:80 "
        "fingerprint=2B280B23E1107BB62ABFC40DDCC8824814F80A72 "
        "url=https://bridge.example/ fronts=cdn.example"
    )
    path = tmp_path / "manual-snowflake.json"
    path.write_text(json.dumps({
        "schema_version": 9,
        "bridge": True,
        "bridge_mode": "custom",
        "bridge_transport": "snowflake",
        "bridges": manual,
        "bridge_profiles": {"snowflake": manual},
    }), encoding="utf-8")
    store = AppConfig()
    store.path = path

    loaded = store.load()

    assert loaded["bridge_mode"] == "custom"
    assert loaded["builtin_bridge"] == "snowflake"
    assert loaded["bridges"] == manual
