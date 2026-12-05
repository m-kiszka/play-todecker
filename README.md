# PlayTodecker

Play a game running on your Steam Deck together with a friend somewhere else, Parsec-style:
you play on the Deck, your friend sees and hears the game on a Windows PC and plays with their own gamepad.
Works with non-Steam games (e.g. emulators).

> Status: early development. See [docs/PLAN.md](docs/PLAN.md).

## How it works

- **Host (Steam Deck):** a [Decky Loader](https://decky.xyz) plugin. It ships and supervises
  [Sunshine](https://github.com/LizardByte/Sunshine) (screen capture, VAAPI encoding, Opus audio,
  virtual gamepads) and [Tailscale](https://tailscale.com) (direct peer-to-peer connection over the internet),
  so the host installs nothing besides Decky and this plugin.
- **Guest (Windows):** a single app with embedded Tailscale and a bundled
  [Moonlight](https://moonlight-stream.org) client. The guest joins through an invite link, no accounts needed.

## License

PlayTodecker's own code is released under the [MIT License](LICENSE).
Bundled third-party programs (Sunshine, Moonlight, Tailscale) keep their own licenses;
their license texts and source links ship alongside the binaries.
