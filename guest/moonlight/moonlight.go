// Package moonlight drives the Moonlight client (bundled portable copy, or an installed one) via its CLI.
package moonlight

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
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

// Pair runs `Moonlight.exe pair <host> --pin <pin>`; the host's plugin approves that PIN automatically.
func Pair(ctx context.Context, exe, host, pin string) error {
	pctx, cancel := context.WithTimeout(ctx, 90*time.Second)
	defer cancel()
	cmd := exec.CommandContext(pctx, exe, "pair", host, "--pin", pin)
	hideWindow(cmd)
	out, err := cmd.CombinedOutput()
	if err != nil {
		msg := strings.TrimSpace(string(out))
		if msg == "" {
			msg = err.Error()
		}
		return errors.New("pairing failed: " + msg)
	}
	return nil
}

// Stream starts `Moonlight.exe stream <host> Desktop` and returns once Moonlight exits.
func Stream(ctx context.Context, exe, host string) error {
	cmd := exec.CommandContext(ctx, exe, "stream", host, App)
	return cmd.Run()
}

// Open shows Moonlight's own window (settings, gamepad mapping).
func Open(exe string) error {
	return exec.Command(exe).Start()
}
