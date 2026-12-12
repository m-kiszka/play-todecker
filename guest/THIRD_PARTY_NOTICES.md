# Third-party software

The PlayTogedeck guest app is MIT-licensed. It ships with, or is built from, the following
third-party software, which keeps its own license.

## Moonlight (bundled program, folder `moonlight`)

- Project: https://github.com/moonlight-stream/moonlight-qt
- License: GPL-3.0 (https://github.com/moonlight-stream/moonlight-qt/blob/master/LICENSE)
- Version shipped: 6.2.0, the unmodified official `MoonlightPortable-x64-6.2.0.zip` (Windows) or
  `Moonlight-6.2.0-x86_64.AppImage` (Linux, unpacked), verified by SHA-256 when the package is built.
  The AppImage bundles the libraries Moonlight needs, such as Qt, FFmpeg and SDL, under their own
  licenses.
- Source code for this exact version: https://github.com/moonlight-stream/moonlight-qt/tree/v6.2.0
- Moonlight runs as a separate program. PlayTogedeck starts it with its command-line interface
  (`pair` and `stream`) and is not linked with it.

## Tailscale (compiled into the PlayTogedeck program)

- Project: https://github.com/tailscale/tailscale
- License: BSD-3-Clause (https://github.com/tailscale/tailscale/blob/main/LICENSE)
- Version: 1.106.4 (`tailscale.com/tsnet`)
- Copyright (c) 2020 Tailscale Inc & AUTHORS.

## Wails (compiled into the PlayTogedeck program)

- Project: https://github.com/wailsapp/wails
- License: MIT (https://github.com/wailsapp/wails/blob/master/LICENSE)
- Version: 2.17.1
- Copyright (c) 2018-Present Lea Anthony

Other Go modules compiled into the app are listed in `guest/go.mod` in the source repository.
Each keeps its own license.
