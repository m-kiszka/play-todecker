PlayTogedeck - play on your friend's Steam Deck (Linux)
=======================================================

1. Unpack the archive anywhere and run ./playtogedeck from the PlayTogedeck-Guest folder.
   The first start adds PlayTogedeck to your app menu and makes invite links open it.
2. Paste the invite link your friend sent you and press "Join".
3. Wait for the green dot, plug in your gamepad and press "Play".
   The first time takes a few seconds longer.
4. To stop, press "End stream", or Ctrl+Alt+Shift+Q in the stream window.

Your friend has to be hosting on the Deck. You don't need a new invite next time:
just start the app and press "Play".

"Moonlight settings" opens Moonlight's options (resolution, frame rate, gamepad).
Settings are kept in ~/.config/PlayTogedeck, so a newer version can simply replace this folder
(start it once afterwards, so the menu entry points to the new place).

Needs a 64-bit (x86-64) desktop with GTK 3 and WebKitGTK 4.1. Most desktops have them; if the app
does not start, install them, for example:
    Ubuntu / Debian:  sudo apt install libwebkit2gtk-4.1-0
    Fedora:           sudo dnf install webkit2gtk4.1
    Arch:             sudo pacman -S webkit2gtk-4.1

More: https://github.com/m-kiszka/play-togedeck
