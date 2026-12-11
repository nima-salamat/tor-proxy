# Configuration Reference

## Storage

The legacy-facing facade stores `config.json` in the user's configuration directory:

- Windows: `%APPDATA%\TorProxy`
- macOS: `~/Library/Application Support/TorProxy/Config`
- Linux: `$XDG_CONFIG_HOME/torproxy` (defaults to `~/.config/torproxy`)

Runtime state and downloaded Tor bundles use per-user data/state directories. Logs are stored under the per-user state directory. These paths respect standard environment overrides. On first launch, an existing root-level `config.json` is imported when available.

Writes use a unique temporary file, restrictive permissions where supported, and atomic replacement. Malformed JSON or invalid values produce a diagnostic instead of being silently treated as valid configuration.

## WebTunnel TLS compatibility

`webtunnel_use_default_tls` defaults to `true` and adds the documented `utls=none` option to WebTunnel Bridge records, selecting Go's native TLS fingerprint instead of uTLS impersonation. Main Tor and Developer Tor have independent settings. It can be disabled when a specific uTLS fingerprint is intentionally required.

## Legacy keys retained

| Key | Meaning | Default |
|---|---|---|
| `schema_version` | Legacy configuration schema version | `7` |
| `mode` | Effective appearance, `dark` or `light` | `dark` |
| `theme_preference` | Appearance choice: `system`, `light`, or `dark` | `system` |
| `visual_theme` | Color palette and Connect animation: `violet` (ripples), `lagoon` (orbit), `ember` (sparks), or `glacier` (breathing halo). Each works in both appearances; motion follows supported desktop accessibility settings. | `violet` |
| `connect_button_show_image` | Show the original TorProxy image on the Home Connect/Disconnect button | `false` |
| `bridge` | Enable bridge mode | `false` |
| `auto_prune_bridges` | Independently test bridges before connecting and remove confirmed failures only when another bridge works | `false` |
| `bridges` | User-provided bridge records | empty |
| `bridge_transport` | Currently selected bridge transport profile | `direct` |
| `bridge_profiles` | Separate saved bridge lists keyed by transport (`direct`, `obfs4`, `snowflake`, `webtunnel`, `meek_lite`, or `mixed`) | empty profiles |
| `tor_port` | Stable Main SOCKS gateway port (not a Tor worker listener) | automatically chosen when unset/disabled |
| `tor_socks_bind_all_interfaces` | Bind the Main SOCKS gateway to `0.0.0.0` and require RFC 1929 authentication for remote clients | `false` |
| `control_port` | Optional ControlPort override | automatically chosen when unset/disabled |
| `dns_port` | Optional DNS listener override | automatically chosen when unset/disabled |
| `proxy_port` | Optional local HTTP proxy override | automatically chosen when unset/disabled |
| `http_proxy_enabled` | Start the HTTP proxy with the primary Tor session | `true` |
| `http_proxy_bind_all_interfaces` | Bind HTTP proxy to `0.0.0.0` for LAN clients instead of loopback | `false` |
| `*_checked` | Whether a manual port override is enabled | `false` |
| `tor_path` | Explicit local Tor executable or bundle directory | unset; discover managed bundles |
| `MaxCircuitDirtiness` | Tor circuit dirtiness in seconds | `600` |
| `newnym_interval` | Legacy preference in milliseconds | `0`; automatic rotation disabled |
| `system_proxy_auto` | Manage the OS proxy after Tor reaches a verified connected state, then restore the saved settings on disconnect. When disabled, Set requires approval for a different active proxy; a saved Set selection is applied at each verified connection. | `true` in the desktop compatibility configuration |
| `kill_switch_enabled` | Legacy preference accepted only when parsing older configuration files; ignored by the current application | `false` |
| `data_usage` | Aggregate proxy byte count | `0` |
| `log_level` | Minimum severity written by TorProxy's Python application logger to both the console and `torproxy.log`. The threshold also applies to handlers attached directly to named child loggers such as Stem. | `INFO` |
| `tor_log_max_mb` | Maximum size of each Tor runtime log in MiB; oldest entries are compacted first. Applies to Main Tor, every Custom Tor profile/worker, and Developer Tor. | `50` (range `1`–`1024`) |

The application log level is available in **Settings → Application behavior → Application logging**. The adjacent **Open application log** button opens `torproxy.log` from the per-user logs directory. Changing the level updates the root logger and its handlers immediately, including console and file output; child-logger handlers use the same threshold.
The Tor log-size preference is available in **Settings → Tor → Tor log storage**. It limits each Tor log file individually, not the combined total across all Tor processes. Existing logs are trimmed in the background when the setting changes, and new Tor processes enforce the same cap while writing.

Unknown keys are ignored by the compatibility facade during loading. The newer typed settings model in `src/torproxy/configuration.py` is intended to become the canonical schema as more UI modules migrate.

## Listener defaults and safety

Main Tor's stable SOCKS endpoint is a TorProxy failover gateway on `tor_port`; the gateway does not launch a Tor process. Every managed Tor worker owns a separate private SOCKS listener on an automatically allocated port. Worker SOCKS listeners, ControlPorts and DNSPorts remain loopback-only. The Main gateway defaults to `127.0.0.1`; Settings → Ports → Allow Main SOCKS connections from the local network opts into binding it to `0.0.0.0`. Non-local clients must use SOCKS5 username/password authentication (RFC 1929); local loopback clients retain no-auth compatibility. Credentials are stored separately from `config.json`. RFC 1929 is not encrypted, so use only on a trusted private network, restrict source devices with the OS firewall, and never forward this port from a router to the public Internet.

The HTTP proxy is enabled by default and starts with the primary Tor session; it can be turned off in Settings → Ports without disabling the Tor SOCKS listener or System Tunnel. By default the listener is restricted to `127.0.0.1:<proxy_port>`. Settings → Ports → Allow HTTP proxy connections from the local network opts into binding `0.0.0.0:<proxy_port>` so other devices on the LAN can connect using this computer’s LAN IP (not `0.0.0.0` as the client address). This proxy has no authentication: enabling the option allows every device that can reach the port to relay traffic through Tor. Use only on a trusted private network and configure the OS firewall to restrict source devices; never expose the port to the public Internet. Disabling the option restores loopback-only binding immediately. It supports HTTP requests and HTTPS/raw TCP tunneling through HTTP `CONNECT`. A listening port or successful TCP ping is not proof that Tor is ready: use Settings → Ports → Test HTTP CONNECT to verify an actual HTTPS request through Tor.

For Telegram Android, select HTTP Proxy and enable “Transparent TCP connection” so Telegram uses HTTP `CONNECT` for TCP streams. Telegram client support for HTTP proxy varies by app; Telegram generally lists SOCKS5 and MTProto as its common proxy types, with HTTP available in certain clients.

Automatic listener ports are initialized once and stored in the existing `proxy_port`, `tor_port`, `control_port` and `dns_port` fields. They are reused across application launches while available. If another process occupies an automatic port, TorProxy allocates and atomically saves a replacement before connection. When the corresponding `*_checked` flag is enabled, the port is user-pinned: TorProxy reports a conflict rather than silently changing the requested value. The DNSPort is probed against both TCP and UDP binds. These stored values do not reserve sockets while TorProxy is stopped; the connection preflight probes them again immediately before starting the listeners.

Browser-only profiles are stored under the per-user data directory in `browser_profiles/`. Manually added browser executables are recorded in `custom_browsers.json` in the per-user configuration directory. Neither feature modifies the user's normal browser profile or operating-system proxy settings.


## Host-rule files

Blocked hosts and direct exclusions are maintained separately in per-user configuration storage. Both lists use the same host-rule parser and matcher in the HTTP proxy, the primary Tor SOCKS5 failover gateway, and System Tunnel. New HTTP proxy and SOCKS5 connections use saved changes immediately; existing TCP sessions keep their current route until they reconnect. The SOCKS5 gateway rejects blocked destinations, connects excluded destinations directly outside Tor, and forwards only ordinary destinations to a Tor worker. System Tunnel reads the files when it starts. When the tunnel is active, the Privacy host pages offer to restart only the verified tunnel after a host-rule edit; Tor and the HTTP proxy remain running. If the restart is declined or unavailable, the new rules take effect at the next tunnel start. TUN host rules apply to supported TCP connections only; domain rules rely on FakeIP reverse mapping or HTTP/TLS hostname sniffing, while IP-literal rules match destination IPs. TUN DNS continues to use its configured FakeIP and Tor-routed DoH resolver.

- `example.org` — the hostname and all subdomains.
- `=example.org` — exactly that hostname, not its subdomains.
- `*.example.org` — all subdomains at any depth, but not the root hostname. For example, `*.ir` matches `example.ir` and `api.example.ir`.
- `*-api.something.com` — a wildcard inside one DNS label; matches `v2-api.something.com`.
- `api-*.something.com` — matches labels such as `api-v2.something.com`.
- `api.*.example.com` — matches one label in that position, such as `api.eu.example.com`.
- `*example.org` — retained as a legacy shorthand for `*.example.org`.

The `*` character matches zero or more characters within one DNS label; it does not match a dot. Label-glob patterns must match the same number of labels. The special `*.domain` suffix form matches subdomains across any depth. These are glob-style hostname rules, **not regular expressions**; regex syntax such as `?`, `[]`, `+`, or grouping is not supported. Wildcards inside an internationalized label must use its ASCII/IDNA form, although whole IDN labels and IDN suffixes are supported.

Rules accept hostnames/IP literals, not URLs, user-info, paths, or `host:port` authorities. Unicode hostname labels are normalized using IDNA. Block rules take precedence over exclusions. Excluded hosts use a direct connection outside Tor, so only add exclusions when that privacy trade-off is intentional. In System Tunnel, exclusions affect TCP destination routing; DNS remains on the tunnel's configured resolver.

## Application exclusions

Privacy → Excluded Apps stores executable paths in the per-user `exclude_apps.json` file. Each selected application has independent **Bypass Proxy** and **Bypass Tunnel** options.

- **Bypass Proxy** applies to local connections that reach TorProxy's HTTP or SOCKS5 proxy (including applications using the operating-system HTTP proxy setting). TorProxy identifies the local client process and opens that application's proxied request directly. When the option changes, existing proxy sessions for that executable are closed so it reconnects under the new route; active requests or downloads in that app may be interrupted. Other applications' sessions are left open. Applications using another proxy endpoint or network tunnel are not intercepted by this option. If the operating system does not expose the process/socket identity, TorProxy keeps the normal Tor route rather than guessing.
- **Bypass Tunnel** adds an exact executable-path route to the System Tunnel configuration. That process's traffic, including its DNS packets, is routed directly outside the TUN. The rule is supported by sing-box process-path matching on Linux and Windows. When the tunnel is active, changing this option prompts to restart only System Tunnel immediately; Tor and the HTTP proxy stay running, but active TUN connections are briefly interrupted. Declining the prompt leaves the new rule saved for the next tunnel start.
- Direct application traffic is outside Tor and can expose the application's ordinary network address. An independent OS firewall or security policy may still block direct traffic.

The application list does not change the behavior of other applications and is stored separately from `config.json`.

## Bridge records

Bridge mode accepts complete records for obfs4, Snowflake, WebTunnel, or meek_lite with an IPv4:port or bracketed IPv6:port authority. The shared parser normalizes spacing, removes an optional `Bridge` prefix, splits recognizable adjacent records into separate lines, and deduplicates exact repeated records. Manual paste, QR import, the individual bridge-card list, and Tor configuration validation use the same rules. Unrecognized or incomplete text is reported without overwriting the last valid saved bridge list. Transport executable lookup is relative to the selected bundle; missing executables remain startup errors.

Settings → Bridges keeps a separate bridge list for each detected transport. Pasting a valid bridge record selects its transport automatically; choosing another transport restores that profile without deleting the previous list. The active profile is mirrored into `bridges` for the existing Tor startup path, while `bridge_profiles` retains the other lists. The help menu opens the official [Tor bridges website](https://bridges.torproject.org/) or the official Telegram bot [@GetBridgesBot](https://t.me/GetBridgesBot).

The optional `auto_prune_bridges` preference performs individual, isolated bridge checks before startup, with up to four checks in parallel. Confirmed failures are saved as removed only if another bridge is confirmed working; inconclusive checks and a list with no confirmed success are preserved. This is off by default and can add startup delay.

## System proxy settings

**Manage automatically** is enabled by default in the desktop configuration. After Tor reaches its verified connected state, TorProxy applies its local HTTP proxy endpoint without asking, even when a different system proxy is already active. The live settings that were present immediately before the replacement are saved and restored on disconnect.

When automatic management is disabled, the Home and tray controls are manual policy selectors. All three choices (Set, Do not change, and Clear) can be selected while Tor is offline; the choice is saved without changing operating-system settings until Tor reaches its verified connected state. While connected, Set and Clear take effect immediately. When a saved Set or Clear policy is selected offline, TorProxy evaluates it on the next verified connection; Do not change leaves the OS proxy settings untouched. Set does not silently replace another active proxy: if a different system proxy is already active, it asks for approval. Choosing No leaves all operating-system settings and any existing restoration snapshot untouched, and immediately saves the Manual policy as **Do not change**. The prompt will not appear again on later connections unless the user explicitly selects **Set system proxy** again. Choosing Yes saves the active settings for restoration and applies TorProxy. If the system proxy is disabled, Set applies TorProxy without asking, even when dormant proxy values differ. Selecting the same TorProxy endpoint does not trigger a replacement prompt. Clear restores only a TorProxy-managed system proxy snapshot and does not overwrite unrelated external settings.

Before restoring or clearing settings, TorProxy compares the live OS values with the exact values it previously applied. If another application or the user changed those settings after TorProxy applied them, TorProxy leaves those newer values untouched. If any active system route may still point to TorProxy's local listener, TorProxy keeps the required listeners running and pauses shutdown until that route is resolved. It does not infer ownership from the existence of an old snapshot alone.


## Legacy Kill Switch preference

The `kill_switch_enabled` key remains in the supported-key list so older `config.json` files can be read without losing unrelated settings. The current application does not display this preference, activate an operating-system firewall policy, or use it to gate Tor, direct-exclusion, bundle, or system-tunnel operations.

Persistent firewall rules created by an older release are separate OS state and are not removed by deleting this configuration key. Restore those rules with the recovery controls in the older release that created them; do not delete unrelated firewall state manually.

## Bundle downloads and local imports

When Tor reaches READY, TorProxy's own release-list, artifact, archive, detached-signature, and pinned-key requests use its live local SOCKS5H listener, including remote DNS. Direct bootstrap is a separate, explicitly confirmed operation. Network failures never trigger an automatic direct fallback.

OpenPGP signature verification is optional and disabled by default. Tor Expert Bundles download from the approved official HTTPS endpoints and are safely extracted without requiring GnuPG or a detached signature. To opt into publisher authentication, enable Verify Tor bundle signatures with OpenPGP (GnuPG) in Settings → Advanced. To import a local Tor Expert Bundle, open Bundles → Import .tar.gz and select the exact archive matching this device's OS and architecture. A matching `.asc` file beside it is checked against the pinned Tor key when signature verification is enabled. An import without verified publisher signature is marked `LOCAL · UNSIGNED`, is never mislabeled as an HTTPS download, and requires an explicit trust confirmation before setting it as the default.
