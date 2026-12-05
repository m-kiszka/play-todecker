// ptd-tunnel is the stage 4a spike: join the host's tailnet with an auth key (embedded Tailscale, no
// install) and forward Sunshine's ports to 127.0.0.1, so Moonlight on this PC can add "127.0.0.1".
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"os"
	"os/signal"
	"path/filepath"
	"time"

	"tailscale.com/tsnet"

	"github.com/m-kiszka/play-todecker/guest/tunnel"
)

func main() {
	authKey := flag.String("authkey", os.Getenv("TS_AUTHKEY"), "Tailscale auth key (or TS_AUTHKEY)")
	host := flag.String("host", "", "the Deck's Tailscale address, e.g. 100.71.149.85")
	hostname := flag.String("hostname", "playtodecker-guest", "name of this node in the tailnet")
	listen := flag.String("listen", "127.0.0.1", "local address Moonlight connects to")
	verbose := flag.Bool("v", false, "show Tailscale's own logs")
	flag.Parse()
	if *host == "" {
		fmt.Fprintln(os.Stderr, "usage: ptd-tunnel -authkey tskey-auth-... -host 100.x.y.z")
		os.Exit(2)
	}

	stateDir, err := os.MkdirTemp("", "ptd-tunnel-*")
	if err != nil {
		log.Fatal(err)
	}
	defer os.RemoveAll(stateDir)

	srv := &tsnet.Server{
		Hostname:  *hostname,
		Dir:       filepath.Clean(stateDir),
		AuthKey:   *authKey,
		Ephemeral: true, // removed from the tailnet shortly after we disconnect
		UserLogf:  log.Printf,
	}
	if *verbose {
		srv.Logf = log.Printf
	} else {
		srv.Logf = func(string, ...any) {}
	}
	defer srv.Close()

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()

	upCtx, cancel := context.WithTimeout(ctx, 60*time.Second)
	status, err := srv.Up(upCtx)
	cancel()
	if err != nil {
		log.Fatalf("joining the tailnet failed: %v", err)
	}
	log.Printf("joined the tailnet as %s (%v)", *hostname, status.TailscaleIPs)

	go reportPath(ctx, srv, *host)

	fwd := &tunnel.Forwarder{Dialer: srv, HostIP: *host, ListenIP: *listen, Logf: log.Printf}
	log.Printf("in Moonlight add the PC %q; press Ctrl+C to stop", *listen)
	if err := fwd.Run(ctx); err != nil && ctx.Err() == nil {
		log.Fatal(err)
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
