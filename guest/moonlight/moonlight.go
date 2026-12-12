// Package moonlight drives the Moonlight client (bundled portable copy, or an installed one) via its CLI.
package moonlight

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"time"
)

// App is the Sunshine application the plugin configures (apps.json).
const App = "Desktop"

// DataDir holds Moonlight's settings, including its pairing (%AppData%\PlayTogedeck\moonlight on Windows,
// ~/.config/PlayTogedeck/moonlight on Linux).
//
// Moonlight switches to portable mode when portable.dat is in its *working directory* (not next to the
// exe) and then keeps Moonlight.ini there, on every system; otherwise it uses the registry (or ~/.config),
// shared with an installed Moonlight. Running it from DataDir with a portable.dat keeps our settings separate and lets them
// survive replacing the app folder on update.
var DataDir = defaultDataDir()

func defaultDataDir() string {
	base, err := os.UserConfigDir()
	if err != nil {
		return ""
	}
	return filepath.Join(base, "PlayTogedeck", "moonlight")
}

// prepareDataDir creates DataDir with portable.dat; "" means it could not (Moonlight then uses the registry).
func prepareDataDir() string {
	if DataDir == "" || os.MkdirAll(DataDir, 0o700) != nil {
		return ""
	}
	marker := filepath.Join(DataDir, "portable.dat")
	if _, err := os.Stat(marker); err != nil {
		if os.WriteFile(marker, []byte("\r\n"), 0o600) != nil {
			return ""
		}
	}
	return DataDir
}

func command(ctx context.Context, exe string, args ...string) *exec.Cmd {
	var cmd *exec.Cmd
	if ctx != nil {
		cmd = exec.CommandContext(ctx, exe, args...)
	} else {
		cmd = exec.Command(exe, args...)
	}
	cmd.Dir = prepareDataDir()
	return cmd
}

// Locate returns the first Moonlight from candidates (see locate_*.go) that exists: the copy shipped next
// to our executable first, then an installed one.
func Locate() (string, error) {
	for _, p := range candidates() {
		if p == "" {
			continue
		}
		if info, err := os.Stat(p); err == nil && !info.IsDir() {
			return p, nil
		}
	}
	return "", errors.New("Moonlight was not found next to the app")
}

// besideApp is path (slash-separated) under the folder our executable is in, or "" if that is unknown.
func besideApp(path string) string {
	exe, err := os.Executable()
	if err != nil {
		return ""
	}
	return filepath.Join(filepath.Dir(exe), filepath.FromSlash(path))
}

// Paired reports whether Moonlight is paired with host: `Moonlight.exe list <host>` exits 0 only when
// it could fetch the app list, which needs a pairing (not paired or unreachable exit -1).
func Paired(ctx context.Context, exe, host string) bool {
	lctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	cmd := command(lctx, exe, "list", host)
	hideWindow(cmd)
	return cmd.Run() == nil
}

// Pair runs `Moonlight.exe pair <host> --pin <pin>`; the host's plugin approves that PIN automatically.
// Moonlight shows its own window and waits for OK on its result dialog (and exits 0 either way), so the
// window stays visible and the outcome is checked afterwards with Paired.
func Pair(ctx context.Context, exe, host, pin string) error {
	if Paired(ctx, exe, host) {
		return nil
	}
	pctx, cancel := context.WithTimeout(ctx, 5*time.Minute)
	defer cancel()
	if err := command(pctx, exe, "pair", host, "--pin", pin).Run(); err != nil && pctx.Err() != nil {
		return errors.New("Pairing timed out")
	}
	if !Paired(ctx, exe, host) {
		return errors.New("Pairing did not complete - Press Play to try again, or ask your friend for a new invite")
	}
	return nil
}

// StreamArgs are Moonlight's arguments for a stream. Sound always plays on both sides, whatever the guest
// set in Moonlight's settings: on the Deck (audio on host) and on the PC (not muted when the window
// loses focus).
func StreamArgs(host string) []string {
	return []string{"stream", "--audio-on-host", "--no-mute-on-focus-loss", host, App}
}

// StartStream starts `Moonlight.exe stream ... <host> Desktop`; the caller waits on the returned command.
// It is not tied to a context: killing Moonlight loses its unsaved settings, so stopping goes through Stop.
func StartStream(exe, host string) (*exec.Cmd, error) {
	cmd := command(nil, exe, StreamArgs(host)...)
	return cmd, cmd.Start()
}

// Stop closes a running Moonlight like the X on its window, so it ends the stream cleanly and saves its
// settings. It kills the process only if it has not exited (done closed) within grace.
func Stop(cmd *exec.Cmd, done <-chan struct{}, grace time.Duration) {
	if cmd == nil || cmd.Process == nil {
		return
	}
	requestClose(cmd)
	select {
	case <-done:
	case <-time.After(grace):
		cmd.Process.Kill()
	}
}

// Open shows Moonlight's own window (settings, gamepad mapping).
func Open(exe string) error {
	return command(nil, exe).Start()
}
