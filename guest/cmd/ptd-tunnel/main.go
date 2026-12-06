// ptd-tunnel is the stage 4 command-line guest: join the host's tailnet (embedded Tailscale, no install)
// and forward Sunshine's ports to 127.0.0.1 so Moonlight on this PC can use "127.0.0.1".
//
//	ptd-tunnel -invite "playtodecker://join?..."   first time: joins with the invite's key, pairs Moonlight
//	ptd-tunnel                                     later: reconnects with the saved state, no invite needed
package main

import (
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"tailscale.com/tsnet"

	"github.com/m-kiszka/play-todecker/guest/invite"
	"github.com/m-kiszka/play-todecker/guest/tunnel"
)

// saved is what we remember after the first successful join.
type saved struct {
	Host string `json:"host"`
	Name string `json:"name"`
}

func main() {
	inviteLink := flag.String("invite", "", "invite link from the host (only needed the first time)")
	authKey := flag.String("authkey", "", "Tailscale auth key (testing without an invite)")
	hostFlag := flag.String("host", "", "the Deck's Tailscale address (testing without an invite)")
	moonlight := flag.String("moonlight", defaultMoonlight(), "path to Moonlight.exe, used to pair with the invite's PIN")
	listen := flag.String("listen", "127.0.0.1", "local address Moonlight connects to")
	stateFlag := flag.String("state", "", "state folder (default: %AppData%\\PlayTodecker\\guest)")
	verbose := flag.Bool("v", false, "show Tailscale's own logs")
	flag.Parse()

	stateDir := *stateFlag
	if stateDir == "" {
		base, err := os.UserConfigDir()
		if err != nil {
			log.Fatal(err)
		}
		stateDir = filepath.Join(base, "PlayTodecker", "guest")
	}
	if err := os.MkdirAll(stateDir, 0o700); err != nil {
		log.Fatal(err)
	}

	var inv *invite.Invite
	if *inviteLink != "" {
		parsed, err := invite.Parse(*inviteLink)
		if err != nil {
			log.Fatalf("invite: %v", err)
		}
		inv = &parsed
		*authKey, *hostFlag = parsed.AuthKey, parsed.Host
	}
	host := *hostFlag
	if host == "" {
		s, err := loadSaved(stateDir)
		if err != nil {
			log.Fatal("no invite yet: run with -invite \"<link from your friend>\"")
		}
		host = s.Host
		log.Printf("reconnecting to %s (%s)", s.Name, s.Host)
	}

	srv := &tsnet.Server{
		Hostname:  nodeName(),
		Dir:       filepath.Join(stateDir, "tsnet"),
		AuthKey:   *authKey, // ignored once the state folder holds a logged-in node
		Ephemeral: false,    // stay in the host's tailnet so the next session needs no invite
		// Never show Tailscale's interactive login link: logging in through it as the host's admin
		// would bring this device back untagged, i.e. with full access to the host's network.
		UserLogf: hideLoginURLs(log.Printf),
		Logf:     func(string, ...any) {},
	}
	if *verbose {
		srv.Logf = log.Printf
	}
	defer srv.Close()

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()

	ips, err := join(ctx, srv)
	if err != nil {
		log.Fatal(err)
	}
	log.Printf("joined as %s (%v)", srv.Hostname, ips)
	if inv != nil {
		if err := writeSaved(stateDir, saved{Host: inv.Host, Name: inv.Name}); err != nil {
			log.Printf("could not remember the host: %v", err)
		}
	}

	go reportPath(ctx, srv, host)

	fwd := &tunnel.Forwarder{Dialer: srv, HostIP: host, ListenIP: *listen, Logf: quietUDPRefused(log.Printf)}
	errs := make(chan error, 1)
	go func() { errs <- fwd.Run(ctx) }()

	if inv != nil {
		time.Sleep(500 * time.Millisecond) // let the listeners come up
		pairMoonlight(ctx, *moonlight, *listen, inv.PIN)
	}
	log.Printf("in Moonlight open the PC %q; press Ctrl+C to stop", *listen)
	if err := <-errs; err != nil && ctx.Err() == nil {
		log.Fatal(err)
	}
}

var errNeedsInvite = errors.New("the host removed this PC or the invite was already used: ask your friend for a new invite")

// join starts the node and waits until it is online. It fails fast instead of waiting for an
// interactive login when the saved node was removed by the host (or the invite key is spent).
func join(ctx context.Context, srv *tsnet.Server) ([]string, error) {
	if err := srv.Start(); err != nil {
		return nil, err
	}
	lc, err := srv.LocalClient()
	if err != nil {
		return nil, err
	}
	deadline := time.Now().Add(60 * time.Second)
	for time.Now().Before(deadline) {
		st, err := lc.Status(ctx)
		if err == nil {
			switch st.BackendState {
			case "Running":
				var ips []string
				for _, ip := range st.TailscaleIPs {
					ips = append(ips, ip.String())
				}
				return ips, nil
			case "NeedsLogin":
				if st.AuthURL != "" {
					return nil, errNeedsInvite
				}
			case "NeedsMachineAuth":
				return nil, errors.New("the host's Tailscale network wants this PC approved by an admin")
			}
		}
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(300 * time.Millisecond):
		}
	}
	return nil, errors.New("could not reach Tailscale's servers within 60 s: check the internet connection")
}

func hideLoginURLs(logf func(string, ...any)) func(string, ...any) {
	return func(format string, args ...any) {
		if strings.Contains(fmt.Sprintf(format, args...), "login.tailscale.com") {
			return
		}
		logf(format, args...)
	}
}

func pairMoonlight(ctx context.Context, moonlight, host, pin string) {
	if _, err := os.Stat(moonlight); err != nil {
		log.Printf("Moonlight not found at %q: pair by hand (add PC %q in Moonlight) or pass -moonlight", moonlight, host)
		return
	}
	log.Printf("pairing Moonlight with PIN %s (the Deck approves it automatically)…", pin)
	pairCtx, cancel := context.WithTimeout(ctx, 90*time.Second)
	defer cancel()
	out, err := exec.CommandContext(pairCtx, moonlight, "pair", host, "--pin", pin).CombinedOutput()
	text := strings.TrimSpace(string(out))
	if err != nil {
		log.Printf("Moonlight pairing failed: %v %s", err, text)
		return
	}
	log.Printf("Moonlight paired. %s", text)
}

func defaultMoonlight() string {
	for _, p := range []string{
		filepath.Join(os.Getenv("ProgramFiles"), "Moonlight Game Streaming", "Moonlight.exe"),
		filepath.Join(os.Getenv("LocalAppData"), "Programs", "Moonlight Game Streaming", "Moonlight.exe"),
	} {
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	return "Moonlight.exe"
}

var nonName = regexp.MustCompile(`[^a-z0-9-]+`)

// nodeName gives the guest a recognizable name in the host's device list.
func nodeName() string {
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

func loadSaved(dir string) (saved, error) {
	var s saved
	data, err := os.ReadFile(filepath.Join(dir, "host.json"))
	if err != nil {
		return s, err
	}
	if err := json.Unmarshal(data, &s); err != nil || s.Host == "" {
		return s, errors.New("bad host.json")
	}
	return s, nil
}

func writeSaved(dir string, s saved) error {
	data, _ := json.Marshal(s)
	return os.WriteFile(filepath.Join(dir, "host.json"), data, 0o600)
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

// reportPath prints whether traffic to the host goes direct or through a DERP relay.
func reportPath(ctx context.Context, srv *tsnet.Server, host string) {
	lc, err := srv.LocalClient()
	if err != nil {
		return
	}
	last := ""
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(5 * time.Second):
		}
		st, err := lc.Status(ctx)
		if err != nil {
			continue
		}
		for _, peer := range st.Peer {
			for _, ip := range peer.TailscaleIPs {
				if ip.String() != host {
					continue
				}
				path := "idle"
				switch {
				case peer.CurAddr != "":
					path = "direct via " + peer.CurAddr
				case peer.PeerRelay != "":
					path = "peer relay " + peer.PeerRelay
				case peer.Relay != "":
					path = "DERP relay " + peer.Relay
				}
				if path != last {
					log.Printf("path to host: %s", path)
					last = path
				}
			}
		}
	}
}
