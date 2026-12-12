# Development

Requirements on the dev PC: Python 3.11+, Node.js (pnpm 9 is fetched through `npx`), OpenSSH client,
and Go 1.27+ for the guest app (`winget install GoLang.Go`).

## Plugin

```bash
python scripts/build_plugin.py          # unit tests + frontend build + out/PlayTogedeck-<version>.zip
python scripts/deploy.py <deck-ip>      # copy to ~/homebrew/plugins/PlayTogedeck and restart Decky
```

Backend tests only: `cd plugin && python -m unittest discover -s tests`.

## Guest app

```bash
python scripts/build_guest.py   # go vet + tests, app + Moonlight -> out/PlayTogedeck-Guest-<version>-<system>-x64.*
```

It builds for the system it runs on. On Windows it makes a zip with the portable Moonlight. The build embeds the icon, version info and DPI manifest with
[go-winres](https://github.com/tc-hib/go-winres) (pinned version, fetched by `go run`).
Close PlayTogedeck and Moonlight first: the script refuses to replace files that are in use.

On Linux it makes a tar.gz with the Moonlight AppImage already unpacked, so guests don't need FUSE.
It needs gcc and the GTK/WebKit headers, for example on Ubuntu 22.04 or newer:

```bash
sudo apt install build-essential pkg-config libgtk-3-dev libwebkit2gtk-4.1-dev
```

Command-line tunnel for testing:

```bash
cd guest
go build -o bin/ptd-tunnel.exe ./cmd/ptd-tunnel
```

## Releases

GitHub Actions builds the plugin and both guest packages (Windows and Linux) on every push. Pushing a tag `v<version>` that matches
`plugin/package.json` also publishes a GitHub release with the packages and `SHA256SUMS.txt`.
