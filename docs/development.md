# Development

Requirements on the dev PC: Python 3.11+, Node.js (pnpm 9 is fetched through `npx`), OpenSSH client,
and Go 1.27+ for the guest app (`winget install GoLang.Go`).

## Plugin

```bash
python scripts/build_plugin.py          # unit tests + frontend build + out/PlayTodecker-<version>.zip
python scripts/deploy.py <deck-ip>      # copy to ~/homebrew/plugins/PlayTodecker and restart Decky
```

Backend tests only: `cd plugin && python -m unittest discover -s tests`.

## Guest app

```bash
python scripts/build_guest.py   # go vet + tests, app + portable Moonlight -> out/PlayTodecker-Guest-<version>.zip
```

The build embeds the icon, version info and DPI manifest with
[go-winres](https://github.com/tc-hib/go-winres) (pinned version, fetched by `go run`).
Close PlayTodecker and Moonlight first: the script refuses to replace files that are in use.

Command-line tunnel for testing:

```bash
cd guest
go build -o bin/ptd-tunnel.exe ./cmd/ptd-tunnel
```

## Releases

GitHub Actions builds both zips on every push. Pushing a tag `v<version>` that matches
`plugin/package.json` also publishes a GitHub release with the zips and `SHA256SUMS.txt`.
