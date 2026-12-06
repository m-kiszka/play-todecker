//go:build !windows

package moonlight

import "os/exec"

func hideWindow(cmd *exec.Cmd) {}
