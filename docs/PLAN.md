# PlayTogedeck plan

## Goal

Stream a (non-Steam) game from a Steam Deck in Game Mode to one friend on Windows over the internet,
so both play at once: the host on the Deck's own controls, the guest on their own gamepad.
Minimal installs: the host installs Decky Loader + this plugin; the guest installs one app.

Long-term goal (2026-12-12): host and guest apps for Windows and Linux in general, not only the Deck.
Any of them can host (Deck plugin or a desktop host app) and any can join (desktop guest app).
New host-side work (direct mode first) should keep that in mind: invite format, pairing rules and the
connection modes must not depend on Decky, so a desktop host app can share them.

## Background (stage 0 findings, validated on a real Deck)

- Sunshine + Moonlight + Tailscale meets the goal: no perceptible input latency for the guest,
  host processing ~4.6 ms, direct Tailscale link ~30 ms RTT.
- Required Sunshine settings on the Deck: `system_tray = disabled` (Qt tray crashes without a display),
  `encoder = vaapi` (the Vulkan encoder produced black frames), and
  `GAMESCOPE_COMPOSITE_FORCE=1` while hosting (Sunshine >= 2026.906 KMS plane bug,
  LizardByte/Sunshine#5839), set with
  `DISPLAY=:0 xprop -root -f GAMESCOPE_COMPOSITE_FORCE 32c -set GAMESCOPE_COMPOSITE_FORCE 1`.
- Guest side: Moonlight "Play audio on host PC" keeps sound on the Deck too;
  player order is set in the Deck's QAM (Rearrange controller order).
- decky-prysm (GPL-3.0) and decky-sunshine (license not asserted) are not forked; our code is MIT.

## Architecture

- `plugin/`: Decky plugin. React/TS frontend (`@decky/ui`), Python backend (Python 3.11 compatible,
  no third-party deps). Testable logic lives in `plugin/py_modules/playtogedeck/`.
- Sunshine ships as a pinned AppImage in the plugin folder (extracted with `--appimage-extract`,
  no FUSE), runs as root with the plugin's own `sunshine.conf`, credentials and paired clients.
- Tailscale: reuse an existing install (`/opt/tailscale`) or ship official binaries in the plugin folder.
- `guest/`: Windows app (Go + `tsnet`): joins via an invite link carrying an ephemeral, pre-authorized,
  tagged Tailscale auth key; forwards Moonlight ports to localhost; launches a bundled portable Moonlight.

## Stages (each ends with a test on the real Deck)

1. **Skeleton + hosting start/stop.** — DONE (passed on the Deck 2026-12-05: H.264 VAAPI 1080p60,
   ~5.7 ms host processing, audio on both sides, both pads, full cleanup on stop). Manual spike first: run the Sunshine AppImage as root on the Deck
   with our config and connect from Moonlight in the LAN (picture, audio, gamepad, VAAPI).
   Then: plugin skeleton, binary download with SHA256 check, `sunshine.conf` management, own credentials,
   start/stop + supervision, Force Composite on/off, full cleanup on stop/unload. Tests for config
   management and the start/stop state machine.
2. **Pairing and guest status.** PIN entry in QAM via the Sunshine API (DONE, pulled into stage 1:
   Sunshine 2026.9 needs `pairing_id` from `GET /api/pin`), separate engine download button and
   custom login (DONE). Then DONE on the Deck 2026-12-05: recovery from a stuck pairing
   session (409), paired clients list + unpair, live status from the Sunshine log. Tests: API client, log parser.
3. **Tailscale on the Deck.** — DONE (passed on the Deck 2026-12-05: system deck-tailscale reused read-only;
   managed download + QR/code login + start/stop with hosting; leftover processes from a plugin restart
   are stopped on start. Still to see in a real session: the friend's peer shows "Direct"). Detect or ship, QR login in QAM, `100.x` address, direct vs DERP indicator.
   Tests: `tailscale status --json` parsing.
4. **Guest app.** Decided 2026-12-05:
   - Invites: the plugin mints a single-use, pre-authorized, ephemeral Tailscale auth key tagged
     `tag:playtogedeck-guest` (Tailscale OAuth client, scope `auth_keys`), bundles it with the Deck's
     100.x address and a random pairing PIN into an invite link, shown as a QR code in the QAM.
   - Access: the host pastes a policy snippet once (the plugin never edits the tailnet policy):
     guests may only reach Sunshine's ports on the Deck.
   - OAuth client ID/secret are entered once through a temporary setup page the plugin serves on the
     LAN (address + one-time code shown in the QAM).
   - Guest app: Go + `tsnet` (userspace, no admin rights or driver), forwards Moonlight's ports from
     127.0.0.1 to the Deck, bundles portable Moonlight, pairs with `moonlight pair 127.0.0.1 --pin <PIN>`
     (the plugin auto-approves that one pending pairing), then starts the stream. Small native window
     (Wails, WebView2), must run on Windows 10 and 11.
   - Order: 4a tunnel spike (CLI, measure added latency) -> 4b invites in the plugin -> 4c guest app.
   - 4a DONE 2026-12-06 (+3 ms over the LAN path). 4b DONE 2026-12-06 on the Deck: setup page, invite QR,
     auto-pairing via `Moonlight.exe pair --pin`, reconnect without invite, removed guest cannot rejoin
     (the guest must never show Tailscale's interactive login URL - fails with "ask for a new invite").
   - 4c DONE 2026-12-06 on the Deck + laptop: `guest/cmd/playtogedeck` (Wails window, paste or click
     a `playtogedeck://` link, Play = pair once + stream, saved host reconnects at start, removed guest gets
     "ask for a new invite"), `scripts/build_guest.py` packages it with the pinned Moonlight portable 6.2.0.
     Moonlight's CLI `pair` waits for OK on its result dialog and always exits 0: the window stays visible
     and `Moonlight.exe list <host>` (exit 0 only when paired) verifies the result.
   - Stale Sunshine pairings block re-pairing ("Not authorized" in Moonlight): auto-pairing now names the
     Sunshine device after the guest's Tailscale name and removes older pairings with that name first;
     "Remove" of a guest also unpairs it (verified on the Deck 2026-12-06). Short codes via magic-wormhole: rejected, invites stay link + QR.
   - Possible later alternative (remembered, not planned yet): direct mode without Tailscale for hosts
     with a public IP - Sunshine UPnP opens the ports while hosting, invite = public IP + PIN.
     UPnP mapping verified on the dev router 2026-12-06.
5. **Polish.** Sleep/resume and Game/Desktop Mode switches, host bitrate cap, README for host and guest,
   GitHub Actions release zip. Decisions 2026-12-06: Game Mode only (no Desktop Mode support); no sleep
   option: a logind block inhibitor leaves the Deck half-asleep on a power press, the guest's input counts as
   activity (Deck dims/sleeps only when both players are idle; dimming is not visible in the stream), sleep drops the stream and hosting works again after wake (guest presses Play);
   host bitrate cap in the QAM; README.md (host + guest sections) + README.txt in the guest zip.
   - DONE: host bitrate cap (Sunshine `max_bitrate`, Kbps, min(Moonlight request, cap)). Measured on the laptop's
     Wi-Fi: cap 5 Mbps -> ~10 Mb/s on the wire, no cap (Moonlight asks ~20) -> ~24 Mb/s. Changing it while hosting
     restarts Sunshine, the guest presses Play again.
   - DONE: Moonlight runs with its working directory in %AppData%\PlayTogedeck\moonlight holding portable.dat
     (Moonlight looks for portable.dat in the cwd, not next to the exe; without it settings go to the
     registry shared with an installed Moonlight). Pairing survives replacing the app folder.
   - DONE 2026-12-08, verified on the Deck + laptop: renamed to PlayTogedeck (tag `tag:playtogedeck-guest`,
     links `playtogedeck://`); invite links valid 15 minutes (auto-pairing still answered for 1 hour after);
     the plugin only unpairs Sunshine pairings it made for guests (`guest-pairings.json`); Moonlight streams
     with `--audio-on-host --no-mute-on-focus-loss` (sound on both sides); in-window "Use a different invite"
     confirmation.
6. **Direct mode (public IP, no Tailscale).** Planned 2026-12-08. Sunshine opens its ports on the router with
   UPnP while hosting; the invite carries the Deck's public IP + PIN; Tailscale stays for hosts without a public
   IP (CGNAT) or UPnP.
   - D1 manual test, no code: `upnp = on`, plain Moonlight over a phone hotspot to the public IP; check latency,
     which ports Sunshine maps (47990 must not be mapped) and that the mappings go away on Stop hosting.
     DONE 2026-12-12: laptop on a phone hotspot -> public IP, 1080p60 H.264, network latency 31 ms (variance 7),
     host processing 5.8 ms, 0 % network drops, 0.83 % jitter drops. Sunshine maps TCP 47984/47989/48010 and
     UDP 47998/47999/48000 only (no 47990: the web UI stayed unreachable from outside) and removes them all on
     Stop hosting. Manual pairing via Enter PIN worked over the public IP.
   - D2 plugin: Connection setting (Tailscale / Direct); `upnp = on`; WAN IP from the router via UPnP vs public
     IP to detect CGNAT; invite `v=2&mode=direct`; anyone on the internet can start a pairing, so auto-approval
     stops after 3 failed attempts per invite and only within the 15 minutes of the link (no grace hour).
   - D3 guest app: one connection interface for Tailscale and direct sessions; reachability check before Play;
     "ask for a new invite" when the host's IP changed.
   - D4 README (which mode when) and a test over the internet.
   - D2-D4 code done 2026-12-12 (default stays Tailscale, chosen by the user): Connection dropdown, `upnp.py` +
     `direct.py` (router WAN IP, CGNAT check, Sunshine mappings to the Deck), v2 links, guest app direct
     sessions. Verified 2026-12-12 on the Deck + laptop on a phone hotspot: direct invite, join, auto-pairing
     without PIN, stream; ports closed again after Stop hosting. The home router has no hairpin NAT: the public
     IP is not reachable from inside the home network (test from another network).
7. **Linux guest.** Planned 2026-12-08; variant A chosen 2026-12-12 and built (to verify on a Linux PC):
   - A desktop app: the Wails app built for Linux on Ubuntu 22.04 in CI (WebKitGTK 4.1, `webkit2_41` tag, glibc
     2.35+), the pinned Moonlight AppImage unpacked at build time (no FUSE needed), started through its AppRun
     (which execs Moonlight, so SIGTERM ends the stream cleanly). Moonlight settings stay separate through
     portable.dat in ~/.config/PlayTogedeck/moonlight (Moonlight honours it on Linux too). First start writes
     ~/.local/share/applications/playtogedeck.desktop and registers `playtogedeck://` with xdg-mime.
     Package: PlayTogedeck-Guest-<version>-linux-x64.tar.gz; the Windows zip is now ...-windows-x64.zip.
   - B (not now) guest mode in the plugin for a friend with a Deck: link pasted through a LAN page, ptd-tunnel (tsnet) run
     by the plugin, Moonlight Flatpak launched as a Steam shortcut in Game Mode. Much more work than A.
