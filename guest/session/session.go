// Package session is the guest's connection to the host. In Tailscale mode it is an embedded Tailscale
// node (tsnet) that joins the host's tailnet with an invite once, remembers it, and forwards Moonlight's
// ports to 127.0.0.1. In direct mode Moonlight talks to the host's public IP and the session only
// remembers the host and checks that it answers.
package session

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"

	"tailscale.com/tsnet"

	"github.com/m-kiszka/play-togedeck/guest/invite"
	"github.com/m-kiszka/play-togedeck/guest/tunnel"
)

// ListenIP is where Moonlight connects; the forwarder relays it to the host.
const ListenIP = "127.0.0.1"

// ErrNeedsInvite means the saved node is gone (host removed it) or the invite key was already spent.
var ErrNeedsInvite = errors.New("The host removed this PC or the invite was already used: ask your friend for a new invite")

// ErrUnreachable means a direct-mode host did not answer (not hosting, or its public IP changed).
var ErrUnreachable = errors.New("Could not reach your friend's Steam Deck. Make sure they are hosting; if it keeps failing, their internet address may have changed: ask for a new invite")

// probe checks that Sunshine answers at addr (host:port); replaced in tests.
var probe = func(ctx context.Context, addr string) error {
	var d net.Dialer
	c, err := d.DialContext(ctx, "tcp", addr)
	if err != nil {
		return err
	}
	return c.Close()
}

// Host is what we remember after the first successful join.
type Host struct {
	Mode   string `json:"mode,omitempty"` // invite.ModeDirect, or empty / invite.ModeTailscale
	IP     string `json:"host"`
	Name   string `json:"name"`
	Paired bool   `json:"paired"`
	PIN    string `json:"pin,omitempty"` // kept until Moonlight is paired, then dropped
}

// Session owns the tsnet node and the port forwarder.
type Session struct {
	Dir  string               // state folder (tsnet state + host.json)
	Logf func(string, ...any) // diagnostics; never receives Tailscale's interactive login URLs

	mu     sync.Mutex
	srv    *tsnet.Server
	cancel context.CancelFunc
	done   chan error
	host   Host
	logF   *os.File // tailscale.log of the current node
	direct bool     // a direct-mode host answered
}

// Direct reports whether h is reached over its public IP instead of Tailscale.
func (h Host) Direct() bool { return h.Mode == invite.ModeDirect }

// MoonlightHost is the address Moonlight pairs and streams with.
func (s *Session) MoonlightHost() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.host.Direct() {
		return s.host.IP
	}
	return ListenIP
}

func DefaultDir() (string, error) {
	base, err := os.UserConfigDir()
	if err != nil {
		return "", err
	}
	return filepath.Join(base, "PlayTogedeck", "guest"), nil
}

func (s *Session) logf(format string, args ...any) {
	if s.Logf != nil {
		s.Logf(format, args...)
	}
}

// Saved returns the remembered host, if any.
func (s *Session) Saved() (Host, bool) {
	var h Host
	data, err := os.ReadFile(filepath.Join(s.Dir, "host.json"))
	if err != nil || json.Unmarshal(data, &h) != nil || h.IP == "" {
		return Host{}, false
	}
	return h, true
}

func (s *Session) save(h Host) error {
	if err := os.MkdirAll(s.Dir, 0o700); err != nil {
		return err
	}
	data, _ := json.Marshal(h)
	return os.WriteFile(filepath.Join(s.Dir, "host.json"), data, 0o600)
}

// MarkPaired records that Moonlight is paired with the host, so later sessions skip pairing.
func (s *Session) MarkPaired() error {
	s.mu.Lock()
	s.host.Paired = true
	s.host.PIN = ""
	h := s.host
	s.mu.Unlock()
	return s.save(h)
}

// Forget deletes the saved node and host (used after the host removed us, or to accept a new invite).
func (s *Session) Forget() error {
	s.Close()
	os.Remove(filepath.Join(s.Dir, "host.json"))
	return os.RemoveAll(filepath.Join(s.Dir, "tsnet")) // logs stay for diagnosis
}

// Start joins the tailnet (with inv the first time, from saved state later) and starts forwarding.
func (s *Session) Start(ctx context.Context, inv *invite.Invite) (Host, error) {
	s.Close()
	var host Host
	authKey := ""
	if inv != nil {
		// A new invite replaces whatever we had (e.g. after the host removed this PC).
		os.RemoveAll(filepath.Join(s.Dir, "tsnet"))
		host = Host{Mode: inv.Mode, IP: inv.Host, Name: inv.Name, PIN: inv.PIN}
		authKey = inv.AuthKey
	} else {
		saved, ok := s.Saved()
		if !ok {
			return Host{}, errors.New("no invite yet")
		}
		host = saved
	}
	if err := os.MkdirAll(s.Dir, 0o700); err != nil {
		return Host{}, err
	}
	if host.Direct() {
		return s.startDirect(ctx, host, inv != nil)
	}

	backendLog := s.backendLog()
	srv := &tsnet.Server{
		Hostname:  NodeName(),
		Dir:       filepath.Join(s.Dir, "tsnet"),
		AuthKey:   authKey, // ignored once the state folder holds a logged-in node
		Ephemeral: false,   // stay in the host's tailnet so the next session needs no invite
		// Never surface Tailscale's interactive login link: logging in through it as the host's admin
		// would bring this device back untagged, i.e. with full access to the host's network.
		UserLogf: hideLoginURLs(s.logf),
		Logf:     hideLoginURLs(backendLog),
	}
	if _, err := join(ctx, srv); err != nil {
		srv.Close()
		s.logf("join failed: %v (details in %s)", err, filepath.Join(s.Dir, "tailscale.log"))
		return Host{}, err
	}
	if inv != nil {
		if err := s.save(host); err != nil {
			s.logf("could not remember the host: %v", err)
		}
	}

	runCtx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	fwd := &tunnel.Forwarder{Dialer: srv, HostIP: host.IP, ListenIP: ListenIP, Logf: quietUDPRefused(s.logf)}
	go func() { done <- fwd.Run(runCtx) }()

	s.mu.Lock()
	s.srv, s.cancel, s.done, s.host = srv, cancel, done, host
	s.mu.Unlock()

	// Surface an immediate listener failure (e.g. a port already in use).
	select {
	case err := <-done:
		s.Close()
		return Host{}, err
	case <-time.After(300 * time.Millisecond):
	}
	return host, nil
}

// startDirect remembers a direct-mode host and checks that its Sunshine answers on the public IP.
// The host is saved even when it does not answer yet, so Try again works without the invite.
func (s *Session) startDirect(ctx context.Context, host Host, fromInvite bool) (Host, error) {
	if fromInvite {
		if err := s.save(host); err != nil {
			s.logf("could not remember the host: %v", err)
		}
	}
	s.mu.Lock()
	s.host = host
	s.mu.Unlock()
	pctx, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	if err := probe(pctx, net.JoinHostPort(host.IP, "47989")); err != nil {
		s.logf("direct host %s does not answer: %v", host.IP, err)
		return host, ErrUnreachable
	}
	s.mu.Lock()
	s.direct = true
	s.mu.Unlock()
	return host, nil
}

// backendLog writes Tailscale's own diagnostics to tailscale.log (replaced on every start).
func (s *Session) backendLog() func(string, ...any) {
	f, err := os.Create(filepath.Join(s.Dir, "tailscale.log"))
	if err != nil {
		return func(string, ...any) {}
	}
	s.mu.Lock()
	s.logF = f
	s.mu.Unlock()
	var mu sync.Mutex
	return func(format string, args ...any) {
		mu.Lock()
		defer mu.Unlock()
		fmt.Fprintf(f, "%s %s\n", time.Now().Format("15:04:05.000"), fmt.Sprintf(format, args...))
	}
}

// Close stops forwarding and the node. Safe to call at any time.
func (s *Session) Close() {
	s.mu.Lock()
	srv, cancel, done := s.srv, s.cancel, s.done
	s.srv, s.cancel, s.done, s.direct = nil, nil, nil, false
	s.mu.Unlock()
	if cancel != nil {
		cancel()
		select {
		case <-done:
		case <-time.After(3 * time.Second):
		}
	}
	if srv != nil {
		srv.Close()
	}
	s.mu.Lock()
	if s.logF != nil && s.srv == nil {
		s.logF.Close()
		s.logF = nil
	}
	s.mu.Unlock()
}

// Path describes how traffic reaches the host: "direct", "peer-relay", "relay", "connecting" or "".
func (s *Session) Path(ctx context.Context) (kind, detail string) {
	s.mu.Lock()
	srv, host, direct := s.srv, s.host, s.direct
	s.mu.Unlock()
	if host.Direct() {
		if direct {
			return "public-ip", host.IP
		}
		return "", ""
	}
	if srv == nil {
		return "", ""
	}
	lc, err := srv.LocalClient()
	if err != nil {
		return "connecting", ""
	}
	st, err := lc.Status(ctx)
	if err != nil {
		return "connecting", ""
	}
	for _, peer := range st.Peer {
		for _, ip := range peer.TailscaleIPs {
			if ip.String() != host.IP {
				continue
			}
			switch {
			case peer.CurAddr != "":
				return "direct", peer.CurAddr
			case peer.PeerRelay != "":
				return "peer-relay", peer.PeerRelay
			case peer.Relay != "":
				return "relay", peer.Relay
			}
			return "connecting", ""
		}
	}
	return "connecting", ""
}

// Ping sends traffic to the host so Tailscale starts its direct-path discovery right away.
func (s *Session) Ping(ctx context.Context) {
	s.mu.Lock()
	srv, host := s.srv, s.host
	s.mu.Unlock()
	if srv == nil {
		return
	}
	pctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	if c, err := srv.Dial(pctx, "tcp", fmt.Sprintf("%s:47989", host.IP)); err == nil {
		c.Close()
	}
}

// join starts the node and waits until it is online. It fails fast instead of waiting for an
// interactive login when the saved node was removed by the host or the invite key is spent.
func join(ctx context.Context, srv *tsnet.Server) ([]string, error) {
	if err := srv.Start(); err != nil {
		return nil, err
	}
	lc, err := srv.LocalClient()
	if err != nil {
		return nil, err
	}
	deadline := time.Now().Add(60 * time.Second)
	var health []string
	for time.Now().Before(deadline) {
		st, err := lc.Status(ctx)
		if err == nil {
			health = st.Health
			for _, h := range st.Health {
				if l := strings.ToLower(h); strings.Contains(l, "invalid key") || strings.Contains(l, "auth key") {
					return nil, fmt.Errorf("This invite is no longer valid (%s): ask your friend for a new invite", h)
				}
			}
			switch st.BackendState {
			case "Running":
				var ips []string
				for _, ip := range st.TailscaleIPs {
					ips = append(ips, ip.String())
				}
				return ips, nil
			case "NeedsLogin":
				if st.AuthURL != "" {
					return nil, ErrNeedsInvite
				}
			case "NeedsMachineAuth":
				return nil, errors.New("The host's Tailscale network wants this PC approved by an admin")
			}
		}
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(300 * time.Millisecond):
		}
	}
	if len(health) > 0 {
		return nil, fmt.Errorf("Could not join within 60 s: %s", strings.Join(health, "; "))
	}
	return nil, errors.New("Could not reach Tailscale's servers within 60 s: check the internet connection")
}

var nonName = regexp.MustCompile(`[^a-z0-9-]+`)

// NodeName gives the guest a recognizable name in the host's device list.
func NodeName() string {
	h, _ := os.Hostname()
	h = strings.Trim(nonName.ReplaceAllString(strings.ToLower(h), "-"), "-")
	if h == "" {
		h = "pc"
	}
	if len(h) > 40 {
		h = h[:40]
	}
	return "ptd-guest-" + h
}

func hideLoginURLs(logf func(string, ...any)) func(string, ...any) {
	return func(format string, args ...any) {
		if strings.Contains(fmt.Sprintf(format, args...), "login.tailscale.com") {
			return
		}
		logf(format, args...)
	}
}

// quietUDPRefused hides the harmless "connection refused" Sunshine causes when it closes a stream port.
func quietUDPRefused(logf func(string, ...any)) func(string, ...any) {
	return func(format string, args ...any) {
		if msg := fmt.Sprintf(format, args...); strings.Contains(msg, "write to host") && strings.Contains(msg, "refused") {
			return
		}
		logf(format, args...)
	}
}
