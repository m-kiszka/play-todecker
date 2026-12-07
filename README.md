# PlayTodecker

<img src="guest/cmd/playtodecker/frontend/icon.png" alt="" width="96" align="right">

Stream a game from your Steam Deck to a friend's Windows PC over the internet, so you can play
together. You play on the Deck, your friend plays on the PC with their own gamepad.
Non-Steam games work too.

It has two parts:

- a [Decky Loader](https://decky.xyz) plugin for the Deck. It runs [Sunshine](https://github.com/LizardByte/Sunshine)
  for streaming and [Tailscale](https://tailscale.com) for the connection.
- a Windows app for your friend, with [Moonlight](https://moonlight-stream.org) included. Your friend
  doesn't need a Tailscale account. You send them an invite link and they paste it into the app.

Status: 0.1, tested on one Deck and a couple of Windows PCs. Expect rough edges.

This project heavily utilized AI assistance: much of the code and documentation was written with an
AI coding assistant, then tested by hand on a real Steam Deck and Windows PCs.

## Hosting on the Deck

You need [Decky Loader](https://decky.xyz) and a free [Tailscale](https://tailscale.com) account.
The plugin works in Game Mode only.

1. Download `PlayTodecker-<version>.zip` from [Releases](../../releases) and install it in Decky
   (Decky settings, Developer, install plugin from ZIP).
2. Open PlayTodecker in the Quick Access menu, press **Download Sunshine (~40 MB)**, then **Start hosting**.
3. Under **Internet (Tailscale)** log in to your Tailscale account. Scanning the QR code with your phone
   is the easiest way. If the Deck already has Tailscale installed, the plugin uses that one.
4. The first time, press **Set up invites** and follow [docs/host.md](docs/host.md). It takes a few
   minutes in the Tailscale admin console and you only do it once.
5. Press **Invite a guest**, scan the QR code with your phone and send the link to your friend
   over any messenger. A link is valid for 24 hours and works once.

After that your friend can reconnect whenever you're hosting, no new invite needed.
**Remove** next to their name cuts them off for good.

Worth knowing:

- **Max bitrate** limits the stream. Over the internet, set it to about half of your upload speed.
  Changing it while your friend plays restarts the stream, and they have to press **Play** again.
- The Deck doesn't dim or sleep while your friend is playing, because their input counts as activity.
  If the Deck goes to sleep anyway, the stream stops: wake the Deck and your friend presses **Play**.
- Player order is set in the Deck's Quick Access menu (Rearrange controller order).

## Joining as the guest (Windows)

1. Download `PlayTodecker-Guest-<version>.zip` from [Releases](../../releases), unzip it anywhere and
   run `PlayTodecker.exe`. Windows may show a SmartScreen warning because the app isn't signed:
   click **More info**, then **Run anyway**.
2. Paste the invite link and press **Join**. Once the app has run, clicking a link opens it too.
3. Wait for the green dot and press **Play**. The first time takes a few seconds longer while the app
   pairs with the Deck.
4. To stop, press **End stream**, or Ctrl+Alt+Shift+Q in the stream window.

Plug in your gamepad before you press **Play**. **Moonlight settings** opens Moonlight's own options
(resolution, frame rate, gamepad). Settings live in `%AppData%\PlayTodecker`, so you can replace the
app folder with a newer version without pairing again.

Runs on Windows 10 and 11. It needs the WebView2 runtime, which Windows 11 and an up-to-date
Windows 10 already have.

## Building

See [docs/development.md](docs/development.md). [docs/PLAN.md](docs/PLAN.md) has the plan and the
measurements from the real Deck.

## License

PlayTodecker is [MIT](LICENSE). Sunshine, Moonlight and Tailscale are separate programs under their own
licenses. Their license texts and source links ship with the binaries.
