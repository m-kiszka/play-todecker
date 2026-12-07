//go:build !windows

package moonlight

import (
	"os"
	"os/exec"
)

func hideWindow(cmd *exec.Cmd) {}

func requestClose(cmd *exec.Cmd) { cmd.Process.Signal(os.Interrupt) }
