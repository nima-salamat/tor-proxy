# Troubleshooting


### Windows system tunnel starts but traffic times out

Starting the tunnel creates the configured TUN interface and verifies the sing-box process identity. It does not perform an external internet/TLS test and does not cycle through alternative stacks. On Windows with sing-box versions before 1.15, the default `gvisor` stack is used (the first/default choice in v2rayN as well); sing-box 1.15+ uses its built-in stack and omits the deprecated `stack` field. Start invokes one elevated helper; a later Stop is a separate privileged operation and therefore asks for approval separately. There should not be repeated UAC prompts during one Start operation.

The Tor SOCKS outbound must bind its source to `127.0.0.1` because route-level `auto_detect_interface` normally binds outbound connections to the physical NIC. TorProxy pins that local source address. Client DNS is intercepted and answered from a FakeIP pool with reverse mapping so SOCKS5 can carry the original hostname to Tor. The separate DoH resolver is configured as `route.default_domain_resolver: tor-doh`; sing-box 1.14+ requires this explicit setting when more than one DNS server is configured. If startup reports `missing route.default_domain_resolver or domain_resolver`, verify that the installed config contains this route field and both DNS server tags. DNS interception is evaluated before a guard that drops all other traffic addressed to the complete TUN subnet, including the peer/gateway address, so those packets cannot loop back into the same adapter. On Windows, the TUN uses IPv4 only. sing-box has a documented Windows failure mode where IPv6 connections reset when an IPv6 TUN route is installed but the physical uplink has no usable IPv6 connectivity; strict routing blocks unsupported IPv6 so applications can fall back to IPv4 rather than leak outside Tor. Linux keeps dual-stack TUN addressing. Non-DNS UDP remains blocked because Tor's SOCKS transport is TCP-only; UDP-only applications and some realtime/game traffic will not work through this tunnel.

When Tor cannot bind because a previous TorProxy child survived an earlier UI exit, startup checks whether the Tor process uses TorProxy's dedicated per-user `torrc`, then terminates only that process. This also catches a child left behind by an older Expert Bundle version. A different Tor installation using the same port is left untouched; its conflict is reported instead.

To test actual forwarding, keep Tor connected and the tunnel active, then use **Updates → Tunnel → Test traffic**. This performs external TLS checks separately and does not request Administrator approval, stop the tunnel, or change routes. If it fails while the TUN interface remains active, the tunnel is left running for inspection rather than automatically restarted. The current tunnel session writes WARN-level diagnostics to `system-tunnel.log`; routine per-connection INFO events are disabled by default to reduce disk I/O. The **Test traffic** action is the end-to-end forwarding check. The helper truncates this diagnostic log at the next tunnel start so it represents one session.

If the TUN interface starts but traffic times out, the issue is isolated to forwarding after TUN creation. Check Windows Security/third-party antivirus network shield and firewall history; allow the installed `sing-box.exe` and the TorProxy TUN adapter in the security product. A sing-box report with similar Windows symptoms identified antivirus/network filtering as a cause rather than a TUN defect: https://github.com/SagerNet/sing-box/issues/4348. Do not disable Windows Firewall globally. A read-only adapter-binding overview can be collected with:
```powershell
Get-NetAdapterBinding -Name "*" |
    Where-Object Enabled |
    Format-Table Name, DisplayName, ComponentID -AutoSize
```

Disconnect now stops the tunnel, local HTTP proxy, and Tor on a background worker. The UI remains interactive while the elevated helper and child processes stop.

## Tor does not start

1. Confirm the selected Tor executable exists and is executable.
2. If using the updater, ensure archive download and safe extraction completed. If OpenPGP is enabled in Settings → Advanced, confirm the signature verification stage also succeeded. The installed list distinguishes `SIGNED` from `HTTPS ONLY · UNSIGNED`.
3. Inspect `torproxy.log` and `tor.log` under the user's application state directory. Logs may contain local host names; handle them as private user data.
4. The app validates torrc before launch. Invalid directives, duplicate ports, missing bridge transport binaries, or invalid bridge records should fail early.
5. Check that another application is not occupying configured listener ports. TorProxy does not kill unrelated Tor processes.

## Check Exit IP closes the application or returns an error

Exit-IP verification is sent through TorProxy's explicit local HTTP proxy; it never falls back to a direct internet request. Check the Event Log and the per-user log directory for `torproxy.log`. If the process exits without a Python traceback, inspect `torproxy-crash.log`, which captures Python's native-fault traceback when available. The IP checker needs a verified Tor connection and a working exit circuit; a failed endpoint or blocked API should be shown as a check failure, not interpreted as a disconnected bridge.

## Custom WebTunnel SNI imitation

By default, SNI imitation is disabled and Lyrebird uses the original hostname from the bridge's `url=`. To try an override, go to **Settings → Bridges**, select a suggested hostname or enter a DNS hostname, then reconnect. TorProxy adds `sni-imitation=<hostname>` only to WebTunnel records. The bridge URL, including its original path, remains unchanged. Support depends on the selected Lyrebird build and bridge configuration; not all bridges support it. To undo it, select **Use the hostname in url= (default; no override)** and reconnect.

## Lyrebird reports `CurvePreferences includes unsupported curve`

This message is a local pluggable-transport/runtime compatibility error, not proof that the remote bridge is dead. TorProxy preserves bridge records when isolated checks hit this error and does not use it as a reason to delete nodes. If a direct (non-pluggable-transport) bridge is configured, TorProxy allows it to continue bootstrapping instead of aborting on one Lyrebird TLS warning. If every configured bridge uses Lyrebird, startup reports the incompatibility rather than wasting time deleting the list.

Check which Tor Expert Bundle is selected in Bundles. The `16.0a14` line is an alpha prerelease; try a verified stable Tor Expert Bundle in the updater and repeat the connection test. The updater should select the exact Windows architecture and keep its normal integrity/signature checks. Do not copy `lyrebird.exe` from an unknown source or treat this error as evidence that the bridge endpoints themselves are all offline.

## Tor rejects a bridge fingerprint or says its key digest has the wrong length

Tor bridge lines may contain a 40-character hexadecimal identity fingerprint. For WebTunnel and obfs4, the fingerprint is a bare token after the endpoint; some Snowflake lines also include a `fingerprint=...` transport option. Do not use a nickname, partial fingerprint, or the hashed fingerprint shown in Tor Relay Search in place of the bridge fingerprint. Copy the full bridge line from the Tor Project bridge source. TorProxy now rejects malformed fingerprints before launching Tor, can normalize fingerprints that are split into whitespace-separated hex groups, and reports item-specific reasons in Settings. If Tor still rejects the list, the error includes a secret-safe summary of token lengths and option names; it never prints bridge addresses, fingerprints, or WebTunnel secret paths in that summary.

## Bootstrap stays at 0% or appears frozen

Open **Event Log → Live Tor log** to see the actual `tor.log` file while Tor is running. Initial tail loading, live file reads, and older-page reads run on a background worker; the UI only receives bounded chunks and renders a limited number of lines. This prevents a large file from being scanned on the GUI thread. The same viewer follows new output, colors Tor notice/warning/error lines, caps the visible buffer, and can load older entries in pages. The global per-file size limit is configured in **Settings → Tor → Tor log storage** and applies to Main Tor, Custom Tor, and Developer Tor. The progress indicator also reads Tor's `Bootstrapped N%` log notices if the ControlPort status is not yet available. A reported 100% is not treated as connected until the authenticated ControlPort and SOCKS listener are verified.

At 0%, inspect the live file for the last `Bootstrapped N%` line and nearby `[warn]`/`[err]` messages. If the log never advances beyond `Bootstrapped 0% (starting)`, check whether the selected Tor bundle starts, whether its pluggable transport binary exists, and whether the network can reach the configured bridge. If the log reports progress but the UI is stuck, confirm the latest line in the live viewer rather than relying only on the percentage label. The popup's **Clear log history** action asks for confirmation before truncating the current Tor log; new entries continue to stream afterwards.

Check the system clock, connectivity, and whether Tor is blocked on the current network. If bridges are required, enable bridge mode and provide complete supported bridge records. A transport executable must exist in the selected bundle. Do not include bridge secrets or private network details in a public bug report.

Automatic bridge cleanup is an opt-in preflight in Settings → Bridges. It checks records independently before the normal connection starts, so it may delay startup. It never removes a bridge when the result is inconclusive, and keeps the full original list if no bridge is confirmed working. If several bridges are removed, recheck the network and transport executable before concluding the bridges themselves are invalid.

## HTTP proxy reports WinError 10053 or a client disconnect

A traceback at `BaseHTTPRequestHandler` while reading the first request line means the local client connection was interrupted before a complete HTTP request was received. This can happen when an application cancels a request, closes a connection abruptly, or otherwise abandons a proxy socket. It does not, by itself, indicate a failed Tor circuit.

The HTTP proxy now handles expected client connection resets/aborts/broken pipes at the request boundary and closes the affected connection. Idle reads are bounded by a 30-second socket timeout so clients that connect but do not send a request cannot occupy worker threads indefinitely. These are per-read timeouts, not an absolute deadline for an entire upload.

If the message coincides with failed page loads, compare the timestamp with **Event Log → Live Tor log** and `tor.log`. Verify the application is configured for the local HTTP proxy and that Tor's SOCKS listener is ready. Do not treat this exception alone as proof of a bridge, exit relay, or Tor bootstrap failure.


Bootstrap completion does not guarantee every destination is reachable. Confirm the local HTTP proxy endpoint is correct, the app uses HTTP proxy for HTTP and HTTPS proxy/CONNECT for TLS destinations, the host is not blocked, and the configured SOCKS listener matches the managed Tor instance. A failed Tor route must not fall back to a direct route.

## Telegram or other TCP applications remain on Connecting behind HTTP proxy

The Main Tor SOCKS gateway now gives Tor one shared 125-second destination-connect window, and the HTTP proxy allows 135 seconds for the corresponding SOCKS request. This is intentional: Tor's default `SocksTimeout` is 120 seconds while it waits for a SOCKS stream to attach to a suitable circuit. A shorter proxy-layer timeout can cancel the request before Tor finishes its own circuit/stream work, even when the proxy listener and an earlier health probe were successful. The shared deadline prevents the timeout from multiplying by the number of Tor workers.

After updating, reconnect TorProxy and retry Telegram. If it still remains on Connecting, inspect Event Log for a shared Tor SOCKS CONNECT timeout, a destination SOCKS refusal, or an HTTP CONNECT 502. Those results distinguish a slow Tor stream from an exit relay refusing the Telegram destination; the timeout adjustment cannot make a destination reachable when the exit policy or destination itself refuses it.

## Exit-IP check fails

The action requires TorProxy to be connected and sends HTTPS through the local HTTP proxy. It will not retry without a proxy. Verify the proxy listener is ready and that the selected Tor exit can reach the IP-check service. A failure is reported as unverified rather than a Tor IP.

## Bundle verification fails

Release discovery recognizes stable and supported alpha names separately. A visible release directory does not imply a compatible artifact is available; TorProxy checks for the exact platform/architecture Expert Bundle and its matching signature before enabling download. If the release is unavailable for this CPU/OS, use a release that publishes a matching Expert Bundle rather than trying a browser installer or `.mar` update archive.


Open Settings → Advanced and enable “Verify Tor bundle signatures with OpenPGP (GnuPG)” if you want publisher-signature verification. In that mode, TorProxy looks for GnuPG using `PATH`, common platform installation locations, then `TORPROXY_GPG_EXECUTABLE`. On Windows, install GnuPG from its official download page (https://gnupg.org/download/) and either add its `bin` directory to `PATH` or set `TORPROXY_GPG_EXECUTABLE` to the full `gpg.exe` path before restarting TorProxy. The chosen executable is smoke-tested with `--version`; verification subprocesses have timeouts and do not use a shell. The exact archive and detached `.asc` sidecar are required, and the signing key must match the independently pinned full fingerprint. Missing runtime, missing sidecar, wrong signer, invalid signature and timeout stop signed installation. When OpenPGP is disabled, the updater labels bundles `HTTPS ONLY · UNSIGNED`; HTTPS does not authenticate the publisher's signature.

## System proxy will not apply or restore

Tor connectivity and the operating-system proxy are separate states. Tor can be connected while applying the system proxy fails. The Set operation now reports the platform-specific cause in its error dialog and Event Log instead of collapsing every failure into a generic message.

On Linux, TorProxy uses the current GNOME desktop session through `gsettings`. Check that the app was launched inside the graphical session, that the `org.gnome.system.proxy` schema is available, and that no dconf policy or other proxy manager is rewriting those keys. The error detail includes the failed `gsettings` command and stderr when the command itself fails.

On Windows, TorProxy writes the current user's Internet Settings registry values and reads them back. A registry access error, policy restriction, or a concurrent proxy-management utility can prevent the requested values from being retained; the error detail identifies the failed stage.

In Manual mode, all three Home/tray policies remain selectable while Tor is disconnected. The selection is saved, but no operating-system proxy change is made until Tor reaches its verified connected state. At that point, Set applies TorProxy, Clear restores a TorProxy-managed snapshot when one exists, and Do not change leaves the current OS settings untouched. While Tor is already connected, Set and Clear act immediately. Set asks before replacing a different proxy that is currently active. Choosing No leaves the OS settings and any existing snapshot untouched, and immediately saves the Manual policy as **Do not change** so the prompt is not repeated on later connections unless the user selects Set again. Choosing Yes saves the currently active settings as the restore target, then applies TorProxy. If the system proxy is disabled, no prompt is shown even when dormant host/port values differ. Automatic mode always applies TorProxy without prompting and saves the values that were active immediately before it changed them.

When a previous TorProxy snapshot uses an older local listener port, TorProxy recognizes it as its own only if the live OS values still match the saved endpoint; it then preserves the original pre-TorProxy settings while moving to the new port. If the live settings changed externally after TorProxy applied them, automatic restoration is refused to avoid overwriting those newer changes, and the snapshot is retained for inspection. A same-endpoint snapshot is treated as already applied only after the live values are verified.

On unsupported platforms, the system-proxy action fails closed. It does not claim success or run a shell command as a fallback.

## Missing Python/native dependency

Install dependencies with `python -m pip install -e ".[dev]"`. On Debian/Ubuntu, QR decoding requires `libzbar0`. GnuPG is optional and needed only if OpenPGP signature verification is enabled in Settings → Advanced. On Windows, install GnuPG from its official distribution and ensure it can be invoked or set `TORPROXY_GPG_EXECUTABLE` when signed verification is enabled.

## Reporting an issue

Include OS/Python versions, sanitized logs, the action that failed, and whether the issue reproduces with a verified Tor Expert Bundle. Remove IPs, bridge lines, usernames, cookies, credentials, full URLs, and query strings first.


## sing-box or TUN state remains after an interrupted run

When TorProxy starts a new Tor connection, its preflight inspects the saved system-tunnel process record first. If the recorded sing-box process still matches the saved PID, executable, start time and configuration, TorProxy asks the privileged helper to stop it gracefully and verifies that the TUN interface is gone. A dead process record may be removed when its adapter is absent. The same inspection is available from **Settings → Advanced → Emergency sing-box cleanup**.

If the TUN adapter remains without a verifiable process, or the saved PID now belongs to another process, cleanup stops safely and Connect is blocked. The emergency action does not delete arbitrary Windows adapters, Linux routes, or processes; those leftovers need manual inspection because the application cannot prove their ownership from the remaining state.

## Legacy firewall policy remains after upgrading

The current TorProxy desktop no longer exposes or activates the optional Kill Switch. If you upgraded from an older release that had the feature enabled, its persistent firewall policy may remain after the upgrade even though the current application no longer manages it.

To restore the previous firewall policy, run the older TorProxy release that created the policy and use its **Settings → Advanced → Network protection → Restore saved firewall** or the matching emergency recovery action only when normal restore cannot recover connectivity. Do not delete arbitrary Windows Firewall/WFP rules or Linux nftables tables; only remove resources that can be identified as owned by the older TorProxy installation.

The system tunnel no longer requires Kill Switch or WFP interface exceptions. Install and manage the engine from **Updates → Tunnel**, connect Tor, then start the tunnel on that page. Stop the tunnel before disconnecting Tor. If the tunnel cannot verify that its TUN interface was removed, it keeps Tor running and reports the exact tunnel cleanup error in Event Log.
