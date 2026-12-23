# Changelog

All notable changes are recorded here. Dates and release numbers are added only when a release is actually published.

## Unreleased

## v1.9.0 — 2026-12-23

### Desktop navigation and page layouts
- Reorder the top navigation to Home, Custom Tor, Developer Tor, Updates, Settings, and Help, with regression coverage for the actual visible widget order.
- Refine the Developer Tor dashboard: balance the six statistics across two rows, keep Runtime controls in one compact right-aligned row, remove unwanted vertical expansion, and retain independent Create Onion Service actions in both the header and service toolbar.
- Match the Custom Tor outer scroll surface and empty-state corner radii, borders, and theme-aware surfaces.

### Main Tor reliability
- Run Main Tor gateway and manager cleanup synchronously when supervisor-thread creation fails, so a process that cannot create another thread can still release its owned listeners and Tor resources.

### Packaging
- Synchronize the Python package, native launcher, splash screen, and both Windows installer version metadata to 1.9.0.

### Main Tor transport recovery
- Allocate a bounded adaptive timeout to each Main SOCKS backend attempt using successful CONNECT latency history and the remaining request deadline, so a slow worker cannot consume the entire failover window.
- Record TCP-connect, SOCKS-handshake, Tor CONNECT timeout, destination refusal, and established-stream relay outcomes separately; destination-level failures no longer increase the backend failure streak or cooldown.
- Enable Tor ControlPort extended stream reasons when available, aggregate only recognized reason classes, and apply a bounded worker-quality penalty only to explicit internal circuit/relay failures.
- Surface retry and stream-path diagnostics in Settings → Tor Services; do not store stream destinations or attempt to migrate/replay an established TCP stream.
- Add unit and regression tests for adaptive deadlines, failure classification, destination refusals, stream-reason scoring, and fallback to a faster backend.

### Desktop experience
- Preserve the active Settings destination when replacing lazy-loading placeholders, so Privacy and other deferred pages become visible immediately after initialization.
- Build Privacy's blocked-host, excluded-host, and excluded-app views independently on first tab selection; import each page module on a low-priority worker while keeping QWidget construction on the GUI thread.
- Add regression coverage for replacing both the currently selected and a hidden stacked Settings page, active-only Settings styling, and lazy Privacy subpages.

### Desktop performance
- Scope generic dynamic theme overrides to the active stacked page, open dialogs, and lightweight desktop chrome; stop applying broad QSS to the main window and page stack, which repolished hidden page trees.
- Drive generic application surfaces from QApplication palette roles, allowing the desktop canvas to follow theme changes without reinstalling its global stylesheet.
- Remove remaining QApplication.setStyleSheet() calls from Settings theme fallback paths so interactive theme changes never trigger a process-wide repolish.
- Scope Settings content stylesheets to the active destination and cache them by palette signature, avoiding synchronous repolishing of hidden page trees.
- Apply navigation and Privacy tab chrome separately, and reduce theme-control and RTL layout updates to one traversal of the active widget tree.
- Extend the UI benchmark to report Privacy container and per-tab construction times.
- Recolor Event Log documents in bounded GUI-thread batches, allowing input and paint events between batches instead of synchronously recoloring up to 2,000 lines during a theme switch.
- Reuse one themed QIcon across each blocked/excluded-host list instead of regenerating an identical icon for every row on theme changes or list refreshes.


### Desktop performance
- Cache Event Log severity and token-highlight ranges when entries are appended, so theme switches reuse semantic formatting rather than rescanning every retained line.
- Retheme the Event Log lazily when its drawer opens or while it is already open; closed and hidden log documents no longer block global theme changes.
- Apply non-QSS palette updates to the active Settings destination and defer nested Privacy/Custom Tor styling until the relevant view is selected.
- Record separate Event Log stylesheet, palette, and cached-document recoloring timings.


## v1.8.7 — 2026-12-12

### Desktop experience
- Apply Event Log theme changes directly from the main theme pipeline, independently of Home page visibility.
- Keep the Event Log's custom drawer and text viewport repaint synchronized after light/dark theme switches.
- Cover visible and hidden Home states with focused Event Log theme-pipeline regression tests.

### Packaging
- Synchronize Python, native launcher, splash screen, and both Windows installer version metadata to 1.8.7.

## v1.8.6 — 2026-12-12

### Desktop experience
- Restore automatic Event Log theme synchronization when Home is hidden behind Settings or the system tray, without refreshing the complete Home page.
- Keep visible Home theme updates single-pass and cover hidden and visible-page behavior with regression tests.

### Packaging
- Synchronize Python, native launcher, splash screen, and both Windows installer version metadata to 1.8.6.

## v1.8.5 — 2026-12-12

### Reliability
- Normalize executable and configuration paths with host operating-system semantics when verifying the identity of a managed sing-box process, preventing false mismatches on case-insensitive Windows paths.

### Desktop experience
- Keep the Home Event Log synchronized with the selected application theme even when Home is hidden behind Settings or the system tray, without forcing a full Home-page refresh.
- Refresh open dialogs and their already-rendered log text when the desktop appearance changes.

### Packaging
- Synchronize Python, native launcher, splash screen, and both Windows installer version metadata to 1.8.5.


## v1.8.4 — 2026-12-12

### Bridge configuration
- Add built-in Snowflake and Meek modes that load pluggable-transport presets from the verified installed Tor Expert Bundle, so users do not need to paste manual Bridge lines.
- Keep custom bridge records as a separate mode and fail closed with a clear error when the selected bundle does not provide a valid built-in preset.
- Add official Tor bridge retrieval links for the Bridges website and `@GetBridgesBot`, automatically detect pasted bridge transports, and retain separate saved bridge lists for Direct, obfs4, Snowflake, WebTunnel, meek_lite, and mixed profiles.

### Desktop experience
- Prevent mouse-wheel gestures over closed drop-down selectors from changing their selected value anywhere in the application; preserve scrolling inside open lists and forward wheel input to the surrounding page scroll area.
- Add an **Open application log** action beside the application Log level selector, and apply the configured severity to root and named child-logger handlers so DEBUG records from Stem are filtered consistently from both console and rotating file output.
- Make the Recovery cleanup icon follow the active light/dark palette, align Open Browser's leading search and URL icons with the shared Blocked/Excluded Hosts line-edit renderer, and retain readable foreground text when bundle/release rows are hovered.
- Avoid expensive full-window theme captures on large/high-DPI displays and apply visible-page theme styles one event-loop turn at a time to keep the interface responsive.
- When the user declines replacing an active external system proxy in Manual mode, persist the policy as **Do not change** and synchronize the Home and system-tray selections; the prompt appears again only after the user explicitly selects Set.
- Keep the custom window outline square on Windows 10 and use DWM rounded corners only on supported Windows 11 builds.

### Reliability and packaging
- Before upgrade, the Windows installers request TorProxy's own verified asynchronous shutdown and abort without replacing files if its owned services or system tunnel cannot be stopped safely.
- Keep the PySide6 dependency below Qt 6.13 so future dependency resolution retains the last Qt release supporting Windows 10.
- Install full-release Tor and sing-box bundles under `%LOCALAPPDATA%\\TorProxy\\bundles`, while retaining portable-archive discovery.
- Improve Windows installer upgrade detection, Start menu/App Paths registration, legacy bundle migration, and opt-in user-data cleanup during uninstall.
- Synchronize Python, native launcher, splash screen, and both Windows installer version metadata to 1.8.4.

## v1.8.3 — 2026-12-12

### Developer Tor
- Fix a NameError when building the isolated Developer Tor configuration by resolving user data and log directories through the existing lazy per-user directory helper.

### Packaging
- Synchronize Python, native launcher, splash screen, and Windows installer metadata to version 1.8.3.

## v1.8.2 — 2026-12-11

### Windows branding and packaging
- Embed the current application ICO into the native Windows launcher from an explicit build-tree resource, and rebuild that resource whenever the source icon changes.
- Use the packaged `_internal/assets/icon.ico` path for the lightweight installer's Start menu, desktop, and uninstall icons.
- Keep both Windows installer executables and installed shortcuts on the current application icon.

## v1.8.1 — 2026-12-11

### Appearance
- Replace fixed-color Settings checkbox artwork with palette-driven indicators that follow all four visual themes in light and dark appearances.
- Keep checkbox checked, unchecked, hover, pressed, partial, and disabled states legible while switching themes.

### Packaging
- Synchronize the Python package, native launcher, splash screen, and Windows installer metadata to version 1.8.1.


## v1.8.0 — 2026-12-11

### Manual system proxy
- Keep Set, Do not change, and Clear selectable in Manual mode while Tor is disconnected.
- Save offline selections without changing operating-system proxy settings, then apply the saved Set/Clear policy only after verified Tor connectivity.
- Apply Clear on connection when TorProxy owns a system-proxy snapshot, while preserving unrelated external proxy settings.

## v1.7.4 — 2026-12-11

### Manual system proxy
- Keep Set, Do not change, and Clear selectable in Manual mode while Tor is disconnected.
- Save offline selections without changing operating-system proxy settings, then apply the saved Set/Clear policy only after verified Tor connectivity.
- Apply Clear on connection when TorProxy owns a system-proxy snapshot, while preserving unrelated external proxy settings.

## v1.7.3 — 2026-12-11

### Desktop experience
- Add an optional, default-off Connect button artwork setting, with theme-aware tinting and higher-contrast state labels. Keep DISCONNECT text white against the red action background.
- Refine notification and tray popup behavior, menu placement, tooltip theming, and Linux desktop/taskbar integration.
- Improve deferred Settings-page loading and startup feedback.

### Reliability and routing
- Move live Tor log reading, pagination, clearing, and compaction off the GUI thread; add a configurable global log-size limit and safer background output draining.
- Improve system-proxy diagnostics, rollback and replacement confirmation, and support live per-application routing exclusions for proxy and tunnel traffic.
- Harden log cursor recovery and worker lifecycle handling.

### Packaging
- Update the Python package, native launcher, and both Windows installer version metadata to 1.7.3.

## v1.7.2 — 2026-12-08

### Reliability and routing

- Verify live operating-system proxy settings before treating a saved snapshot as TorProxy-owned; external proxy changes are preserved rather than overwritten during shutdown.
- Restore TorProxy-managed automatic proxy settings before stopping local listeners. When a system route may still point to TorProxy or cannot be verified safely, keep the required local services alive and report an incomplete shutdown instead of leaving a broken route.
- Harden System Tunnel process and adapter reconciliation, retain retryable ownership when cleanup cannot be confirmed, and fail closed when process identity or route state is incomplete.
- Tighten Tor worker, HTTP proxy resolver, and shutdown coordination so listeners are not restarted or released while owned workers or connections remain active.
- Make worker DNSPort allocation resilient to independent Windows TCP/UDP excluded-port ranges by trying both protocol selection orders while holding the first reservation.
- Move Tor log tail, polling, pagination and clearing to a background worker so large logs do not block the UI; drain Tor stdout on a dedicated thread and enforce a configurable global per-file cap for Main Tor, Custom Tor and Developer Tor (**Settings → Tor → Tor log storage**, 1–1024 MiB, default 50 MiB).

### Desktop and startup

- Move more startup and secondary-page work out of the first Home render, import deferred page modules on a dedicated low-priority worker, and warm pages only while the application is idle.
- Keep deferred-page failures recoverable through an explicit retry path and improve startup activity reporting in the title bar.
- Improve native Windows launcher startup scheduling and restore normal process scheduling once startup is complete.


## v1.7.0 — 2026-12-04

- Main Tor shutdown now retries cleanup of abandoned isolated bridge-probe Tor processes after its own workers have joined; it leaves another application's active bridge-check lock untouched and reports unresolved owned probes as incomplete shutdown.
- Serialized Main Tor Start/Stop and worker replacement registration; retained health-monitor, ControlPort, hotkey and HTTP-proxy worker ownership until each shutdown is confirmed.
- Tracked blocking HTTP proxy DNS/connect workers separately from request handlers so a returned handler cannot hide a still-running resolver worker or permit premature listener restart.
- Developer Tor now serializes every Onion Service profile mutation against runtime shutdown, and keeps retryable relay/telemetry cleanup state when any sidecar fails to stop.
- Restricted the elevated System Tunnel helper to verified per-user config/data/state/log roots, exact expected engine/config/state/log/archive paths and a one-time result file inside the private state directory; unsafe or symlinked paths fail before privileged I/O.

- Added a durable, PID-reuse-resistant process identity record to every Tor DataDirectory (PID, creation time, executable, exact torrc and optional systemd scope), with verified orphan reconciliation shared by Main Tor, Tor Services, Developer Tor and bridge-check workers.
- Tor Services and Developer Tor now surface verified processes left by a previous UI session and allow explicit Stop/reconciliation; Main Tor diagnostics expose each worker PID and its identity-verification state.
- Bridge health probes retain their private state directory when shutdown cannot be confirmed and retry stale-child cleanup before the next probe wave.

- Fixed Windows primary Tor pool startup when the OS chooses a UDP ephemeral port that is excluded for TCP. Dual-protocol worker DNSPort allocation now selects a TCP-available candidate first and verifies the same port over UDP while the TCP reservation is held.

## v1.6.0 — 2026-11-22

### Desktop experience

- Added a compact tray control surface for the three System Proxy policies, with selected-state indicators and theme-aware colors matching Home.
- Reworked the tray popup as a single opaque rounded window surface, removing the nested native menu frame and keeping its background solid in both themes.
- Deferred secondary page construction until after Home is visible, with loading placeholders and retry handling for pages that fail to initialize.
- Improved the native launcher startup path and its splash rendering to reduce work before the main window appears.

### Packaging

- Added a Windows x64 setup installer for the lightweight (no bundled Tor) build, alongside the existing portable ZIP.
- The installer deploys the application, native launcher and Windows firewall helper, and adds Start Menu shortcuts with an optional desktop shortcut.
- Added a second, complete Windows installer that also embeds the latest signature-verified Tor Expert Bundle and the pinned sing-box engine; the lightweight installer and portable archives remain available.

### Reliability

- Added multi-instance New Identity handling and regression coverage for tray controls, deferred startup, and packaging behavior.

## v1.5.0 — 2026-11-15

### Routing and reliability

- Added a dedicated 45-second CONNECT budget for `.onion` destinations, so unreachable Onion Services fail faster while ordinary Tor destinations retain the 125-second budget needed for delayed circuit attachment.
- Routed local requests to hosted public Onion Services through loopback, keeping the local forwarding path explicit.
- Allocated Tor DNSPort from the UDP ephemeral range and covered Windows-safe dual-protocol port allocation.

### Developer Tor

- Serialized dashboard ControlPort snapshots to prevent overlapping controller reads.
- Decoupled Onion relay traffic from SQLite telemetry writes and batched per-service traffic snapshots, so storage activity does not stall active relay connections.

### Desktop experience

- Added reusable, dotted QR displays and a per-service QR action for Developer Tor Onion Services.
- Refined Home proxy controls, endpoint cards, copy/browser feedback, and responsive alignment.
- Made the Event Log adapt between a floating overlay and a docked panel, preserving its width during resize and using a consistent transition threshold.
- Improved native launcher startup and lazy listener-port synchronization.

### Validation

- Added regression coverage for Onion routing and relay behavior, DNS port allocation, QR rendering, responsive Home/Event Log layouts, and startup timing.

## v1.4.0 — 2026-11-14

- Improved first-window startup responsiveness by deferring global hotkey initialization until after the Home window is shown and moving the initialization off the GUI thread.
- Moved strict Tor bundle archive-digest verification from synchronous startup discovery into the connection preflight worker. Tor launch still requires strict verification, including a one-launch guard for alternate launch paths.
- Moved the Home System Tunnel status and installed-version reads to a background worker with a cached snapshot, avoiding repeated synchronous status checks during UI refresh.
- Made the browser chooser a lazy import so its module is loaded only when the user opens the dialog.
- Added regression coverage for deferred startup, background Tunnel status, lazy browser imports, and fast-versus-strict Tor bundle discovery.

## v1.3.0 — 2026-11-13

- Added the pinned sing-box 1.14.4 release archive to both With-Tor portable packages (Windows x64 and Linux x86_64). The first **Updates → Tunnel** check verifies the bundled archive against TorProxy's pinned SHA-256, extracts and version-checks it, then installs it into per-user storage without another network download. The release smoke test now exercises both the bundled Tor executable and the sing-box import/launch path.

- Bounded per-mapping Onion relay workers to 128 concurrent connections and shared a 512-connection process-wide ceiling; stopped temporary services now discard their temporary traffic totals and connection history.
- Added per-service Developer Tor traffic accounting through transparent loopback TCP relays: incoming/outgoing byte totals, connection duration and bounded service-scoped Activity history. Plaintext HTTP/1 exposes only the first request line/status per TCP connection with query strings removed; TLS remains opaque and is not decrypted.
- Split service Activity from the single global Tor runtime log, added aggregate and per-service traffic summaries plus service search/state filters, and added an explicit stopped-service identity rotation action for generating a new cryptographic v3 Onion address.
- Deleting an Onion Service also deletes its own traffic counters and Activity history; address rotation preserves its private client authorization key and local forwarding configuration.

- Fixed Telegram/long-lived TCP connections being cut off while Tor was still attaching a SOCKS stream to a circuit: the failover gateway now has a shared 125-second destination-connect budget aligned with Tor's default 120-second `SocksTimeout`, and the HTTP proxy no longer imposes an earlier 30-second limit.
- Prevent intermittent false SOCKS outages when the independent Tor Check endpoint is unavailable: if no worker passes the egress probe, TorProxy can still try bootstrap-ready, live Tor SOCKS workers. Requests remain Tor-routed; failed worker processes are never used, and the UI does not falsely mark the pool network-healthy.
- Fix WebTunnel's Go TLS curve incompatibility by defaulting WebTunnel Bridge records to the documented `utls=none` option. Main Tor and Developer Tor expose independent toggles; bridge SNI and non-WebTunnel transports are preserved. The scoped `GODEBUG=tlssecpmlkem=0` compatibility environment remains active for Go's native TLS path.
- Added per-worker diagnostics for failed Tor SOCKS CONNECT replies. When a destination (including an Onion Service) is unreachable, logs now expose the selected backend port, RFC 1928 reply code/reason, and whether all healthy workers rejected the destination; the gateway still preserves the SOCKS reply and does not mark a responsive worker unhealthy solely because one destination failed.
- Force `.onion` destinations through the Tor route even when a broad Exclude rule matches them; explicit Block rules remain authoritative. Added routing regression coverage and clarified the Main Tor versus Developer Tor path for onion browsing.
- Improved HTTP proxy 502 diagnostics: event logs now identify the destination, Tor SOCKS versus explicit direct route, local SOCKS endpoint, and bounded socket/SOCKS failure reason without recording request paths or query strings. Documented the separate Main Tor visitor-side route versus Developer Tor's inbound-only Onion Service forwarding.

- Fixed the Developer Tor Onion Services dashboard deleting its permanent empty-state QLabel while rebuilding service cards. Worker completion, error, and cancellation signals now pass through GUI-thread QObject slots, preventing background callbacks from updating destroyed widgets.
- Tor bundle discovery now hides alpha prereleases by default while keeping the explicit opt-in filter available.
- Added a scoped Go 1.26 WebTunnel compatibility environment (`GODEBUG=tlssecpmlkem=0`) for Tor and its managed Lyrebird process. It disables only the two newly enabled SecP/ML-KEM groups, preserves other GODEBUG options, and does not change the application process environment.
- Distinguished Lyrebird's local unsupported-TLS-curve runtime error from remote WebTunnel handshake alerts. A WebTunnel-only configuration now fails fast with stable-bundle guidance, while a configured non-WebTunnel alternative gets a chance to bootstrap.

- Fixed Tor startup aborting on the first Lyrebird WebTunnel TLS handshake error. Tor now keeps trying configured bridges through its startup window; peer TLS alerts and malformed handshake replies remain inconclusive and are never auto-pruned as dead bridges.
- Made explicit application Exit synchronize with Developer Tor startup: an in-flight bootstrap is cancelled and joined before cleanup completes, live process/DataDirectory ownership is retained on cleanup failure, and the lifecycle is reopened if another shutdown step forces TorProxy to remain running.

- Added independent **Developer Tor → Settings** for direct/custom/Main-bridge connection modes, WebTunnel SNI imitation, circuit and startup/shutdown timings, IPv4/IPv6 selection, and optional SOCKS5 or HTTP CONNECT upstream proxies. Proxy credentials are stored separately from `config.json`; runtime diagnostics now report configured bridge transports and first-hop identities confirmed by Tor's ControlPort.

- Added **Home → Developer Tor** for independent v3 Onion Hosting: a dedicated Tor process with its own DataDirectory, ControlPort cookie, logs and lifecycle, with SOCKS/DNS listeners disabled and no bridge/config inheritance from Main or Custom Tor. The dashboard supports multiple services, loopback-only targets, public/private client authorization, persistent/temporary identities, Auto Start, runtime controls and logs. Persistent private keys are stored separately from config metadata; closing to tray leaves hosting running, while explicit Exit stops it.
- Added a dedicated Home → **Custom Tor** management page with Back to Home navigation, while keeping Tor resource/concurrency preferences under Settings. Profile creation/editing now uses the app's custom-framed dialogs, and each service card opens its own live Tor log.
- Profile-list changes use the configuration store's atomic update API. Stop can now cancel an in-progress startup; Force stop can escalate an already-running graceful stop, and explicit application exit joins/escalates existing stops before closing the isolated service pool.
- Clarified lifecycle semantics: closing the window with X hides TorProxy to the system tray (services continue), while Exit TorProxy stops registered custom services.
- Added continuous Tor Check health monitoring for isolated Tor profiles, with per-profile RTT, degraded/unhealthy hysteresis, automatic health recovery, dead-process reconciliation, stale ControlPort cleanup and live Start/Stop state updates. Independent profiles remain isolated and are not load-balanced with one another.
- Bounded the primary SOCKS gateway to 256 concurrent sessions and the local HTTP proxy to 128 concurrent clients by default; added active/rejected session and per-backend connection metrics, pruned stale backend metrics, and made shutdown close active sockets and wait for client handlers.
- Fixed Windows HTTP proxy shutdown: active relays now receive an explicit cancellation event, outbound sockets are registered before Tor/DNS connect begins, and Tor is kept alive if an HTTP client handler has not yet released its upstream tunnel.
- Made the HTTP shutdown path cancellation-aware for blocked network setup: outbound Tor SOCKS connects and direct-route DNS resolution now run in daemon workers polled by the shutdown event; client acceptance is synchronized with the shutdown transition so no late request can escape the final socket sweep.
- Hardened Tor health probes by disabling environment-proxy inheritance, rejecting redirects, streaming a bounded response body, and never retaining exit IP values. Throttled expensive bridge fingerprint ControlPort queries to once every five seconds and use shorter follow-up/recovery intervals after a failed health check.
- Added an enabled-by-default local HTTP proxy preference in Settings → Ports, live listener toggling, and an end-to-end HTTPS/HTTP CONNECT diagnostic. Hardened CONNECT relay handling against buffered read-ahead so initial TCP tunnel bytes are not lost.
- Added deterministic primary bridge distribution after optional concurrent preflight: records sharing an explicit bridge fingerprint stay together, identity groups are weighted by their actual record count, verified bridge groups are seeded into every worker when available, and remaining groups are balanced without overlap where possible. Small pools or fewer verified groups than workers trigger deliberate, visible sharing. Settings reports each instance's assigned bridge count and sharing status.
- Clarified and surfaced that automatic bridge preflight already runs concurrently through a bounded 1–8 worker thread pool, with each unique bridge record tested in an isolated temporary Tor process; confirmed failures alone may be pruned and inconclusive records remain.
- Added per-instance end-to-end Tor health probes through each worker's own SOCKS5 listener using the Tor Project Check API; only workers confirmed with `IsTor: true` are eligible for traffic, and two consecutive probe failures withdraw a worker until it recovers. Settings → Tor Services now displays each primary instance's verified state and probe latency.
- Replaced primary SOCKS round-robin routing with least-active-connection and latency-aware backend selection, plus per-backend cooldown/fallback when a SOCKS connection fails; a sole healthy worker carries all new connections.
- Replaced the single-backend primary Tor SOCKS path with a stable loopback SOCKS5 failover gateway backed by 1–4 isolated Tor workers; the HTTP proxy and sing-box System Tunnel continue to use the configured endpoint, and new connections retry healthy workers when one backend fails. Unexpectedly exited workers receive up to three supervised restart attempts with backoff.
- Added Settings → Tor Services → Primary connection redundancy to configure how many Tor workers back the main connection (default 2). Documented that failover affects new connections only; existing TCP streams cannot migrate and each worker has separate Tor state/circuits.
- Prevented duplicate GUI ControlPort authentication from turning an already verified Tor READY state into a false disconnect; NEWNYM now uses TorManager's authenticated controller.
- Treat Tor and local HTTP proxy shutdown as incomplete while a process or worker thread remains alive, retaining service ownership and retryable Disconnect state.
- Increased the bounded concurrent bridge-health worker limit to eight and clarified completion-order progress reporting.
- Added the TorServicePool core API for multiple isolated Tor processes with unique data directories, log files and listener ports.
- Added Settings → Tor Services with persistent profile creation/editing/removal, independent SOCKS/Control/DNS listeners, per-profile bridge selection and DataDirectory controls, asynchronous Start/Stop and concurrent bulk operations; explicit app exit now stops all registered isolated services.
- Added configurable 1–8 worker limits for parallel bridge health checks and concurrent isolated-service operations.
- Improved Windows elevated tunnel-helper diagnostics for STATUS_CONTROL_C_EXIT and made ShellExecuteEx activation synchronous from background workers.

## v1.2.0 — 2026-11-10
- Added native Windows window-management support for top-edge snapping, Snap Layouts, and resizing from all four edges and corners while preserving the custom title bar.
- Made automatic listener-port values read-only until the corresponding Fixed option is enabled; added regression coverage for the state transition.
- Updated the native launcher splash to follow the selected application/system theme.

- Matched the sing-box manager page to the Bundle updater visual language and added live tunnel status refresh while the page is open.
- Added pre-connect reconciliation of recorded sing-box state and an Advanced emergency cleanup action. Cleanup remains identity-checked and refuses to delete untracked TUN adapters or terminate unrelated processes.

### UI, updater, and security redesign
- Browser discovery now starts after the shared popup is shown and runs in a Qt background worker; the dialog immediately renders its last SQLite-cached snapshot and refreshes it atomically when the scan finishes.
- Added stale-install handling for cached browser cards: an executable that was deleted or moved is removed from the database/UI immediately and produces a clear launch error, even while discovery is still running.
- Reworked the Open Browser chooser to use the shared frameless popup shell and existing dialog theme; browser cards now display installed Windows executable/shortcut icons or Linux desktop-theme icons instead of a generic globe.
- Expanded Windows browser discovery to StartMenuInternet registrations, Start Menu shortcuts, App Paths, uninstall metadata and user/machine install folders; Linux discovery now retains desktop-file icon metadata alongside XDG launch information.

- Added a Home-page Open Browser dialog with Windows/Linux detection for common Chromium and Firefox-family browsers, persistent custom-browser entries, isolated per-browser profiles, and a dedicated safe launcher that uses the existing TorProxy HTTP proxy without adding an explicit direct route to Chromium's proxy argument and with Firefox's system-request proxy failover disabled. Chromium's non-proxied WebRTC UDP policy and Firefox's proxy-aware ICE restrictions are applied in those isolated profiles. Repeated Firefox launches reuse the active TorProxy profile without forcing a second Firefox instance.
- Added persistent listener-port allocation. Automatic ports are initialized and saved once, reused on later launches, and replaced only when a port conflict is detected; DNSPort checks both TCP and UDP; manually pinned ports remain user-controlled and fail preflight rather than being silently changed.
- Added browser discovery, profile, launch and listener-port regression tests; included the browser package in PyInstaller builds.


- Hardened the HTTP proxy request boundary against expected client abort/reset/broken-pipe errors, added a bounded idle-read timeout for incomplete requests, and introduced regression tests for disconnect handling and stalled request lines.
- Hardened Check Exit IP: overlapping checks are prevented, the UI always clears the busy state on success/failure, background worker failures record tracebacks, and the request remains explicitly proxied with no direct-network fallback. Added a dedicated `torproxy-crash.log` native-fault trace and main-thread exception logging for diagnosis of previously silent exits.
- Added an optional WebTunnel SNI imitation setting with no-override as the default, a small list of hostname suggestions, custom DNS-hostname validation, and `sni-imitation=` injection for WebTunnel records only. Explicit per-bridge SNI values take precedence, and changes apply on the next Tor start.

- Bridge cards now show live usage only when the authenticated Tor ControlPort reports a currently built circuit whose first-hop identity matches that card's configured bridge fingerprint. Configured, unobserved, or identity-unmatchable bridges are labelled accordingly instead of being shown as connected merely because Bridge mode is enabled.
- Automatic preflight and failed-bootstrap recovery now distinguish bridge endpoint failures (refused connections and unresolvable bridge hostnames) from transient timeouts/resets/EOFs, TLS/SNI handshake issues, Lyrebird setup errors, generic SOCKS warnings, DNS-leak notices, and missing directory-node descriptors. One refused connection or permanent DNS lookup failure is endpoint-specific; timeouts, resets, and EOFs require repeated independent dial failures before a bridge is marked unusable. When the real Tor bootstrap times out, the app performs one fresh isolated check and retries once only if a working alternative is verified and failed records can be safely removed. If the checks are inconclusive or the issue is global to the transport runtime, it preserves the entire list.
- Automatic bridge preflight now treats Lyrebird TLS curve/runtime errors as local transport issues: it preserves the full list and continues into normal Tor startup rather than aborting from the preflight helper. If one bridge completes bootstrap, only explicit dial failures of other records can be pruned; inconclusive transport results remain saved. A direct-bridge alternative is allowed to continue when Lyrebird reports an unsupported TLS curve.

- Bridge parsing now validates both bare 40-hex identity fingerprints and `fingerprint=` parameters before writing `torrc`; grouped hex chunks are normalized, and invalid items show indexed reasons instead of reaching Tor's config parser. If Tor still rejects a digest, diagnostics summarize token lengths/options without exposing bridge addresses, identity fingerprints, or WebTunnel secret URLs.

- Fixed Windows pluggable-transport launch configuration: Lyrebird's native executable path is now passed as a literal path token instead of the Torrc-escaped, quoted path that caused `CreateProcessA()` to fail. Transport launch errors are now distinguished from unreachable bridges, so the auto-check never prunes bridge records for a local executable/configuration failure.
- Stabilized the live log viewer by appending streamed rows in place, capping the visible document without redrawing it on every poll, preserving the user's vertical/horizontal scroll position, and keeping the horizontal scrollbar on a left-to-right layout.

- Added a live on-disk Tor log viewer launched from Event Log, with colored severities, configurable visible-line limits, paginated older history, live tailing, and confirmation before clearing the active log.
- Fixed the bootstrap display path to parse Tor's own `Bootstrapped N%` notices when ControlPort status is delayed; `100%` from a log alone no longer marks Tor connected before ControlPort and SOCKS verification.

- Added an opt-in bridge health check that tests multiple bridge records independently in parallel and removes confirmed failures only when at least one alternative completes Tor bootstrap; inconclusive checks and all-failed lists are preserved.
- Updated shortcut capture to show the live modifier/key combination while keys are held and finalize the binding on key release.

- Reworked the desktop shell with the existing top navigation, clearer page hierarchy, a live Tor state summary in the page header, and coordinated light/dark styling while retaining the existing feature views.
- Added stable-versus-alpha Tor release recognition, numeric ordering, and exact Expert Bundle plus detached-signature eligibility checks; unsupported release folders are not treated as downloadable artifacts.
- Added typed streamed-download progress, size/speed/ETA reporting where available, cancellation during safe transfer stages, and distinct signature/extraction/install status.
- Improved GnuPG executable discovery and remediation using PATH, common install paths, and `TORPROXY_GPG_EXECUTABLE`; pinned-fingerprint verification remains fail-closed when enabled in Settings → Advanced.
- Restricted managed-bundle auto-selection to bundles that pass the existing verification-marker, archive-digest, platform, and executable checks.
- Corrected duplicate Qt layout ownership patterns and added regression coverage for release parsing, bundle eligibility, download progress, executable selection, and layout construction.

### Security and architecture redesign

- Added a `src/torproxy` core for validated configuration, host rules, platform paths, IP checks, Tor process management, and configurable bundle signature verification.
- Restricted the local HTTP proxy to loopback and unified host policy across HTTP and CONNECT.
- Replaced request-target logging with privacy-conscious activity logging and bounded bidirectional byte accounting.
- Routed the exit-IP checker through the configured proxy with no direct fallback.
- Added supervised Tor lifecycle states, torrc validation, cookie authentication, bootstrap reporting, managed-process identity checks, and NEWNYM cooldown handling.
- Disabled automatic system-proxy changes and repeating identity requests by default.
- Added snapshot-based Windows/GNOME proxy restoration and protection against clobbering external changes.
- Added OpenPGP-signature verification, download limits, and safe tar extraction; bundle archives are no longer required in source control.
- Added versioned user configuration, per-user writable data paths, focused tests, CI, and security/architecture documentation.
- Preserved compatibility adapters for the desktop UI pending a further migration of all legacy UI modules.
