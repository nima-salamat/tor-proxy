# Project source structure

## Entry point

Run the desktop application from a checkout with:

```bash
python main.py
```

The root `main.py` is the only application Python entrypoint kept outside
`src/`. It performs the source-layout bootstrap and calls
`torproxy.application.main()`. Runtime startup, privileged helper dispatch,
launcher IPC, Qt setup, logging and instance locking live in that composition
root instead of being mixed into the repository launcher.

## Production source tree

```text
src/
├── torproxy/
│   ├── application.py       # composition root / application lifecycle
│   ├── tor_manager.py       # Tor process lifecycle and control channel
│   ├── http_proxy_runner.py # local HTTP listener and traffic accounting
│   ├── service_pool.py      # supervised Tor worker pool
│   ├── socks_gateway.py     # stable SOCKS5 gateway and backend routing
│   ├── host_rules.py        # immutable destination policy
│   ├── bundle.py            # download, signature and safe extraction
│   ├── system_tunnel.py     # system TUN lifecycle and privileged helpers
│   ├── onion_hosting.py     # v3 Onion Service orchestration
│   ├── browsers/            # discovery, profiles and launch adapters
│   └── firewall/            # OS firewall helpers
├── ui.py                    # desktop shell and deferred page composition
├── ui_/                     # reusable presentation modules
│   ├── widgets/
│   │   ├── chrome.py         # top bar, status/notification and release-safe buttons
│   │   ├── navigation.py     # navigation buttons and deferred-page placeholders
│   │   └── overlays.py       # tray popup, frame overlay and activity filter
│   └── window/
│       ├── native_geometry.py # Win32 hit testing and cross-monitor geometry helpers
│       ├── ...               # dialogs, pages, settings and window controllers
│       └── mixins/
│           └── deferred_pages.py # activity status, hotkeys and idle-aware page lifecycle
├── config.py                # legacy configuration facade
├── tor.py                   # UI/runtime adapter over Tor services
├── proxy.py                 # local HTTP proxy and traffic-policy facade
├── set_proxy.py             # OS system-proxy adapter
├── updater.py               # bundle inventory and update facade
├── utils.py                 # packaged resource and extraction helpers
└── whatismyip.py            # public IP-check compatibility API
```

The repository still keeps tests, documentation, packaging metadata, assets and
maintenance scripts outside `src/`; those are development/release inputs, not
runtime application modules.

## Design boundaries

- **Presentation modules:** reusable top-bar controls, navigation controls and frame/tray overlays are housed in `ui_.widgets`; custom-window geometry helpers live in `ui_.window.native_geometry`.
- **Window mixins:** deferred startup, hotkey setup, activity status and idle-aware page-import/construction live in `ui_.window.mixins.deferred_pages`. `ui.Window` composes the mixin with `QMainWindow`, retaining the existing method API while keeping the window composition in `ui.py`.
- **Composition Root:** `torproxy.application` creates the Qt application and
  wires lifecycle services in a deliberate order. Helper modes are dispatched
  before the GUI is imported.
- **Facade:** `config`, `tor`, `proxy` and `updater` keep stable import
  surfaces for the existing desktop layer while delegating reusable behavior
  to `torproxy.*`.
- **Adapter / Strategy:** OS-dependent system proxy, firewall and tunnel
  integrations are kept behind platform-specific boundaries rather than
  embedded in UI widgets.
- **Supervisor / Worker:** Tor process managers and service pools own their
  subprocess and recovery lifecycle; Qt worker helpers move blocking operations
  off the GUI thread and send results back through signals.
- **Policy as data:** host rules are normalized and represented separately
  from socket handling so routing decisions can be tested without starting the
  full desktop application.

## Incremental extraction guidance

The move into `src/` does not claim that every older file is already small.
Large UI/controller modules remain in place where they coordinate Qt state or
have extensive regression coverage. Future extractions should move cohesive
units behind explicit interfaces, preserve import compatibility at the facade,
and add focused tests before removing legacy implementations.
