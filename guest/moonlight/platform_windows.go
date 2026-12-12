//go:build windows

package moonlight

import (
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"syscall"
)

// hideWindow keeps the CLI pairing run from flashing a console window.
func hideWindow(cmd *exec.Cmd) {
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000} // CREATE_NO_WINDOW
}

// requestClose sends WM_CLOSE to Moonlight's windows (taskkill without /F), like clicking their X.
func requestClose(cmd *exec.Cmd) {
	tk := exec.Command("taskkill", "/PID", strconv.Itoa(cmd.Process.Pid))
	hideWindow(tk)
	tk.Run()
}

// candidates: the portable copy in moonlight\, then a per-machine or per-user installation.
func candidates() []string {
	return []string{
		besideApp("moonlight/Moonlight.exe"),
		filepath.Join(os.Getenv("ProgramFiles"), "Moonlight Game Streaming", "Moonlight.exe"),
		filepath.Join(os.Getenv("LocalAppData"), "Programs", "Moonlight Game Streaming", "Moonlight.exe"),
	}
}
