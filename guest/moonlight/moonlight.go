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

// Locate prefers the portable Moonlight shipped next to our executable (moonlight\Moonlight.exe),
// then a normal installation.
func Locate() (string, error) {
	var candidates []string
	if exe, err := os.Executable(); err == nil {
		candidates = append(candidates, filepath.Join(filepath.Dir(exe), "moonlight", "Moonlight.exe"))
	}
	candidates = append(candidates,
		filepath.Join(os.Getenv("ProgramFiles"), "Moonlight Game Streaming", "Moonlight.exe"),
		filepath.Join(os.Getenv("LocalAppData"), "Programs", "Moonlight Game Streaming", "Moonlight.exe"),
	)
	for _, p := range candidates {
		if _, err := os.Stat(p); err == nil {
			return p, nil
		}
	}
	return "", errors.New("Moonlight was not found next to the app")
}

// Paired reports whether Moonlight is paired with host: `Moonlight.exe list <host>` exits 0 only when
// it could fetch the app list, which needs a pairing (not paired or unreachable exit -1).
func Paired(ctx context.Context, exe, host string) bool {
	lctx, cancel := context.WithTimeout(ctx, 45*time.Second)
	defer cancel()
	cmd := exec.CommandContext(lctx, exe, "list", host)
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
	if err := exec.CommandContext(pctx, exe, "pair", host, "--pin", pin).Run(); err != nil && pctx.Err() != nil {
		return errors.New("pairing timed out")
	}
	if !Paired(ctx, exe, host) {
		return errors.New("pairing did not complete: press Play to try again, or ask your friend for a new invite")
	}
	return nil
}

// Stream starts `Moonlight.exe stream <host> Desktop` and returns once Moonlight exits.
func Stream(ctx context.Context, exe, host string) error {
	// Not tied to ctx: killing Moonlight (e.g. when our window closes) loses its unsaved settings and pairing.
	return exec.Command(exe, "stream", host, App).Run()
}

// Open shows Moonlight's own window (settings, gamepad mapping).
func Open(exe string) error {
	return exec.Command(exe).Start()
}
