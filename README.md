# PlayTogedeck

<img src="guest/cmd/playtogedeck/frontend/icon.png" alt="" width="96" align="right">

Parsec alternative for Steam Deck, since hosting from Linux is not available there.
Stream a game from your Steam Deck to a friend's Windows or Linux PC over the internet, so you can play
together.
Works for non-Steam games and emulators too.

It has two parts:

- a [Decky Loader](https://decky.xyz) plugin for the Deck. It runs [Sunshine](https://github.com/LizardByte/Sunshine)
  for streaming and [Tailscale](https://tailscale.com) for the connection.
- an app for your friend (Windows or Linux), with [Moonlight](https://moonlight-stream.org) included. Your friend
  doesn't need a Tailscale account. You send them an invite link and they paste it into the app.

This project heavily utilized AI assistance: much of the code and documentation was written with an
AI coding assistant, then tested by hand on a real Steam Deck and Windows PCs.

## Hosting on the Deck

You need [Decky Loader](https://decky.xyz) and a free [Tailscale](https://tailscale.com) account.
The plugin works in Game Mode only.

1. Download `PlayTogedeck-<version>.zip` from [Releases](../../releases) and install it in Decky
   (Decky settings, Developer, install plugin from ZIP).
2. Open PlayTogedeck in the Quick Access menu, press **Download Sunshine (~40 MB)**, then **Start hosting**.
3. Under **Internet (Tailscale)** log in to your Tailscale account. Scanning the QR code with your phone
   is the easiest way. If the Deck already has Tailscale installed, the plugin uses that one.
4. The first time, press **Set up invites** and follow [docs/host.md](docs/host.md). It takes a few
   minutes in the Tailscale admin console and you only do it once.
5. Press **Invite a guest**, scan the QR code with your phone and send the link to your friend
   over any messenger. A link is valid for 15 minutes and works once.

After that your friend can reconnect whenever you're hosting, no new invite needed.
**Remove** next to their name cuts them off for good.

### Without Tailscale: direct connection

If your internet connection has a public IP address and your router has UPnP turned on, you can skip
Tailscale: set **Connection** to **Direct (public IP)** and press **Invite a guest**. While you host, your
router opens the streaming ports (not Sunshine's settings page) and closes them when you stop. The plugin
tells you if your router doesn't allow it or your provider gives you no public IP (CGNAT); then stay with
Tailscale.

A direct invite also works for 15 minutes and once. After three wrong pairing attempts it is cancelled.
To cut a direct guest off, remove them under **Paired devices**. Your friend sees your public IP address.

Worth knowing:

- **Max bitrate** limits the stream. Over the internet, set it to about half of your upload speed.
  Changing it while your friend plays restarts the stream, and they have to press **Play** again.
- The Deck doesn't dim or sleep while your friend is playing, because their input counts as activity.
  If the Deck goes to sleep anyway, the stream stops: wake the Deck and your friend presses **Play**.
- Player order is set in the Deck's Quick Access menu (Rearrange controller order).

## Joining as the guest (Windows)

1. Download `PlayTogedeck-Guest-<version>-windows-x64.zip` from [Releases](../../releases), unzip it anywhere and
   run `PlayTogedeck.exe`. Windows may show a SmartScreen warning because the app isn't signed:
   click **More info**, then **Run anyway**.
2. Paste the invite link and press **Join**. Once the app has run, clicking a link opens it too.
3. Wait for the green dot and press **Play**. The first time takes a few seconds longer while the app
   pairs with the Deck.
4. To stop, press **End stream**, or Ctrl+Alt+Shift+Q in the stream window.

Plug in your gamepad before you press **Play**. **Moonlight settings** opens Moonlight's own options
(resolution, frame rate, gamepad). Settings live in `%AppData%\PlayTogedeck`, so you can replace the
app folder with a newer version without pairing again.

Runs on Windows 10 and 11. It needs the WebView2 runtime, which Windows 11 and an up-to-date
Windows 10 already have.

## Joining as the guest (Linux)

Download `PlayTogedeck-Guest-<version>-linux-x64.tar.gz` from [Releases](../../releases), unpack it
anywhere and run `./playtogedeck` in the `PlayTogedeck-Guest` folder. The first start adds the app to
your menu and makes invite links open it. From there it works like on Windows. Settings live in
`~/.config/PlayTogedeck`.

It needs an x86-64 desktop with GTK 3 and WebKitGTK 4.1 (`sudo apt install libwebkit2gtk-4.1-0` on
Ubuntu and Debian, `webkit2gtk4.1` on Fedora, `webkit2gtk-4.1` on Arch).

## Building

See [docs/development.md](docs/development.md). [docs/PLAN.md](docs/PLAN.md) has the plan and the
measurements from the real Deck.

## License

PlayTogedeck is [MIT](LICENSE). Sunshine, Moonlight and Tailscale are separate programs under their own
licenses. Their license texts and source links ship with the binaries.
