//go:build !windows

package moonlight

import (
	"os/exec"
	"syscall"
)

func hideWindow(cmd *exec.Cmd) {}

// requestClose sends SIGTERM: Moonlight ends the stream cleanly, then quits and saves its settings.
// The bundled AppRun execs Moonlight, so the signal reaches it directly.
func requestClose(cmd *exec.Cmd) { cmd.Process.Signal(syscall.SIGTERM) }

// candidates: the extracted AppImage in moonlight/ (its AppRun picks the right libva), then a Moonlight
// installed from the distribution's packages.
func candidates() []string {
	list := []string{besideApp("moonlight/AppRun")}
	if p, err := exec.LookPath("moonlight"); err == nil {
		list = append(list, p)
	}
	return list
}
