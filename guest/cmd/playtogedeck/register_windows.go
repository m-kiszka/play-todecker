//go:build windows

package main

import (
	"os"

	"golang.org/x/sys/windows/registry"
)

// registerLinkHandler makes playtogedeck:// links open this executable (per user, no admin rights).
func registerLinkHandler() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	root, _, err := registry.CreateKey(registry.CURRENT_USER, `Software\Classes\playtogedeck`, registry.SET_VALUE)
	if err != nil {
		return err
	}
	defer root.Close()
	if err := root.SetStringValue("", "URL:PlayTogedeck invite"); err != nil {
		return err
	}
	if err := root.SetStringValue("URL Protocol", ""); err != nil {
		return err
	}
	cmd, _, err := registry.CreateKey(registry.CURRENT_USER, `Software\Classes\playtogedeck\shell\open\command`, registry.SET_VALUE)
	if err != nil {
		return err
	}
	defer cmd.Close()
	return cmd.SetStringValue("", `"`+exe+`" "%1"`)
}
