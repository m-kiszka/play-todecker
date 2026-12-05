# PlayTodecker plan

## Goal

Stream a (non-Steam) game from a Steam Deck in Game Mode to one friend on Windows over the internet,
so both play at once: the host on the Deck's own controls, the guest on their own gamepad.
Minimal installs: the host installs Decky Loader + this plugin; the guest installs one app.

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
  no third-party deps). Testable logic lives in `plugin/py_modules/playtodecker/`.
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
4. **Guest app.** Invite links (Tailscale OAuth client on the host account, ACL limiting guests to
   Moonlight ports on the Deck), `tsnet` port forwarding, bundled Moonlight. Measure added latency.
5. **Polish.** Sleep/resume and Game/Desktop Mode switches, host bitrate cap, README for host and guest,
   GitHub Actions release zip.
