//go:build linux

package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
)

// registerLinkHandler adds the app to the menu and makes playtogedeck:// links open this executable
// (per user: ~/.local/share/applications). It writes and re-registers only when something changed,
// for example after the folder was moved.
func registerLinkHandler() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	data := os.Getenv("XDG_DATA_HOME")
	if data == "" {
		home, err := os.UserHomeDir()
		if err != nil {
			return err
		}
		data = filepath.Join(home, ".local", "share")
	}
	iconPath := filepath.Join(data, "PlayTogedeck", "playtogedeck.png")
	if _, err := writeIfChanged(iconPath, appIcon); err != nil {
		return err
	}
	apps := filepath.Join(data, "applications")
	changed, err := writeIfChanged(filepath.Join(apps, "playtogedeck.desktop"), []byte(desktopEntry(exe, iconPath)))
	if err != nil || !changed {
		return err
	}
	if p, err := exec.LookPath("update-desktop-database"); err == nil {
		exec.Command(p, apps).Run()
	}
	if p, err := exec.LookPath("xdg-mime"); err == nil {
		return exec.Command(p, "default", "playtogedeck.desktop", "x-scheme-handler/playtogedeck").Run()
	}
	return nil
}

// writeIfChanged writes content to path unless it already holds exactly that; it reports whether it wrote.
func writeIfChanged(path string, content []byte) (bool, error) {
	if old, err := os.ReadFile(path); err == nil && bytes.Equal(old, content) {
		return false, nil
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return false, err
	}
	return true, os.WriteFile(path, content, 0o644)
}
