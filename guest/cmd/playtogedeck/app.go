package main

import (
	"context"
	"errors"
	"log"
	"os/exec"
	"strings"
	"sync"
	"time"

	"github.com/wailsapp/wails/v2/pkg/runtime"

	"github.com/m-kiszka/play-togedeck/guest/invite"
	"github.com/m-kiszka/play-togedeck/guest/moonlight"
	"github.com/m-kiszka/play-togedeck/guest/session"
)

// Phases shown by the UI.
const (
	PhaseInvite     = "invite"     // no host yet: paste an invite
	PhaseConnecting = "connecting" // joining the host's network
	PhaseConnected  = "connected"  // tunnel up; Play is available
	PhasePairing    = "pairing"    // first time: Moonlight pairs with the invite's PIN
	PhasePlaying    = "playing"    // Moonlight stream window is open
	PhaseOffline    = "offline"    // could not connect (retry possible)
)

// State is what the UI renders.
type State struct {
	Phase   string `json:"phase"`
	Host    string `json:"host"`
	Path    string `json:"path"` // direct / peer-relay / relay / connecting / public-ip / ""
	Message string `json:"message"`
	Error   string `json:"error"`
}

// App is bound to the frontend (window.go.main.App).
type App struct {
	ctx     context.Context
	session *session.Session

	mu    sync.Mutex
	state State

	stream     *exec.Cmd     // running Moonlight stream, nil otherwise
	streamDone chan struct{} // closed when the stream process exits
	stopping   bool          // the user pressed End stream
}

func NewApp(s *session.Session) *App {
	return &App{session: s, state: State{Phase: PhaseInvite}}
}

func (a *App) startup(ctx context.Context) {
	a.ctx = ctx
	if h, ok := a.session.Saved(); ok {
		a.set(func(st *State) { st.Host = h.Name })
		go a.connect(nil)
	}
}

func (a *App) shutdown(context.Context) { a.session.Close() }

// focus brings the window to the front (e.g. when an invite link is clicked while the app runs).
func (a *App) focus() {
	if a.ctx == nil {
		return
	}
	runtime.WindowUnminimise(a.ctx)
	runtime.WindowShow(a.ctx)
}

func (a *App) set(update func(*State)) {
	a.mu.Lock()
	update(&a.state)
	a.mu.Unlock()
}

func (a *App) phase() string {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.state.Phase
}

// GetState is polled by the UI.
func (a *App) GetState() State {
	a.mu.Lock()
	st := a.state
	a.mu.Unlock()
	if st.Phase == PhaseConnected || st.Phase == PhasePlaying || st.Phase == PhasePairing {
		ctx, cancel := context.WithTimeout(a.ctx, time.Second)
		st.Path, _ = a.session.Path(ctx)
		cancel()
	}
	return st
}

// SubmitInvite accepts a pasted (or clicked) invite link.
func (a *App) SubmitInvite(link string) string {
	inv, err := invite.Parse(link)
	if err != nil {
		return err.Error()
	}
	switch a.phase() {
	case PhaseConnecting, PhasePairing, PhasePlaying:
		return "Busy - Close the stream first."
	}
	go a.connect(&inv)
	return ""
}

// HandleLink is used for links that open the app (command line / second instance).
func (a *App) HandleLink(args []string) {
	for _, arg := range args {
		if strings.HasPrefix(strings.ToLower(strings.Trim(arg, `"`)), "playtogedeck:") {
			if msg := a.SubmitInvite(arg); msg != "" {
				a.set(func(st *State) { st.Error = msg })
			}
			return
		}
	}
}

func (a *App) connect(inv *invite.Invite) {
	a.set(func(st *State) {
		st.Phase, st.Error, st.Message = PhaseConnecting, "", "Connecting to your friend's Steam Deck…"
		if inv != nil {
			st.Host = inv.Name
		}
	})
	host, err := a.session.Start(a.ctx, inv)
	if err != nil {
		log.Printf("connect: %v", err)
		if errors.Is(err, session.ErrNeedsInvite) || (inv != nil && !errors.Is(err, session.ErrUnreachable)) {
			// Removed by the host, or the first join with this invite failed: back to the invite screen.
			if inv == nil {
				a.session.Forget()
			}
			a.set(func(st *State) { st.Phase, st.Host, st.Message, st.Error = PhaseInvite, "", "", err.Error() })
			return
		}
		a.set(func(st *State) { st.Phase, st.Message, st.Error = PhaseOffline, "", err.Error() })
		return
	}
	a.set(func(st *State) {
		st.Phase, st.Host, st.Message = PhaseConnected, host.Name, ""
	})
	// Kick off Tailscale's direct-path discovery so Play is ready sooner.
	go a.session.Ping(a.ctx)
}

// Reconnect retries after a failure.
func (a *App) Reconnect() {
	if a.phase() == PhaseOffline {
		go a.connect(nil)
	}
}

// Play pairs Moonlight the first time, then opens the stream.
func (a *App) Play() string {
	if a.phase() != PhaseConnected {
		return "Not connected yet."
	}
	exe, err := moonlight.Locate()
	if err != nil {
		return err.Error()
	}
	host, _ := a.session.Saved()
	go func() {
		if !host.Paired {
			if host.PIN == "" {
				a.set(func(st *State) { st.Error = "Not paired and no PIN left: ask your friend for a new invite." })
				return
			}
			a.set(func(st *State) {
				st.Phase, st.Error, st.Message = PhasePairing, "", "Pairing with the Steam Deck. Click OK in the Moonlight window when it says pairing completed."
			})
			if err := moonlight.Pair(a.ctx, exe, a.session.MoonlightHost(), host.PIN); err != nil {
				a.set(func(st *State) { st.Phase, st.Message, st.Error = PhaseConnected, "", err.Error() })
				return
			}
			a.session.MarkPaired()
		}
		cmd, err := moonlight.StartStream(exe, a.session.MoonlightHost())
		if err != nil {
			a.set(func(st *State) { st.Error = "Could not start Moonlight: " + err.Error() })
			return
		}
		done := make(chan struct{})
		a.set(func(st *State) {
			st.Phase, st.Error, st.Message = PhasePlaying, "", "Streaming. Press End stream or Ctrl+Alt+Shift+Q to stop."
			a.stream, a.streamDone, a.stopping = cmd, done, false
		})
		runtime.WindowMinimise(a.ctx)
		err = cmd.Wait()
		close(done)
		runtime.WindowUnminimise(a.ctx)
		a.set(func(st *State) {
			st.Phase, st.Message = PhaseConnected, ""
			if err != nil && !a.stopping {
				st.Error = "Moonlight closed with an error: " + err.Error()
			}
			a.stream, a.streamDone = nil, nil
		})
	}()
	return ""
}

// StopStream ends the running stream (the window is minimised while playing; it is reached from the taskbar).
func (a *App) StopStream() string {
	a.mu.Lock()
	cmd, done := a.stream, a.streamDone
	if cmd != nil {
		a.stopping = true
	}
	a.mu.Unlock()
	if cmd == nil {
		return "Not playing."
	}
	go moonlight.Stop(cmd, done, 5*time.Second)
	return ""
}

// OpenMoonlight shows Moonlight's own window (settings, controller mapping).
func (a *App) OpenMoonlight() string {
	exe, err := moonlight.Locate()
	if err != nil {
		return err.Error()
	}
	if err := moonlight.Open(exe); err != nil {
		return err.Error()
	}
	return ""
}

// ForgetHost removes the saved connection so a different invite can be used.
func (a *App) ForgetHost() {
	a.session.Forget()
	a.set(func(st *State) { *st = State{Phase: PhaseInvite} })
}
