# Third-party software

PlayTodecker downloads and runs the following programs as separate processes.
They are not part of PlayTodecker's MIT-licensed code and keep their own licenses.

## Sunshine

- Project: https://github.com/LizardByte/Sunshine
- License: GPL-3.0 (https://github.com/LizardByte/Sunshine/blob/master/LICENSE)
- Version used: 2026.914.233613 (official `x86_64` AppImage, verified by SHA-256 before use)
- Source code for this exact version:
  https://github.com/LizardByte/Sunshine/tree/v2026.914.233613
- Downloaded with the "Download Sunshine" button into the plugin's runtime folder
  (`~/homebrew/data/PlayTodecker/engine`); removed when the plugin is uninstalled.

## Tailscale

- Project: https://github.com/tailscale/tailscale
- License: BSD-3-Clause (https://github.com/tailscale/tailscale/blob/main/LICENSE)
- Version used: 1.106.4 (official static `amd64` build from https://pkgs.tailscale.com/stable/,
  verified by SHA-256 before use; only the `tailscale` and `tailscaled` binaries are kept)
- Source code for this exact version: https://github.com/tailscale/tailscale/tree/v1.106.4
- Downloaded only when no Tailscale is installed on the Deck, with the "Download Tailscale" button,
  into `~/homebrew/data/PlayTodecker/engine`; removed when the plugin is uninstalled.
  Login state is kept in `~/homebrew/settings/PlayTodecker/tailscale`.

## qrcode-generator (bundled in the frontend)

- Project: https://github.com/kazuhikoarase/qrcode-generator
- License: MIT, Copyright (c) 2009 Kazuhiko Arase
- Used to draw invite QR codes in the Quick Access Menu.
