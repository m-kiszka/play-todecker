// ptd-tunnel is the command-line guest (for testing; friends use the PlayTogedeck app).
//
//	ptd-tunnel -invite "playtogedeck://join?..."   first time: joins with the invite's key, pairs Moonlight
//	ptd-tunnel                                     later: reconnects with the saved state
package main

import (
	"context"
	"errors"
	"flag"
	"log"
	"os"
	"os/signal"
	"time"

	"github.com/m-kiszka/play-togedeck/guest/invite"
	"github.com/m-kiszka/play-togedeck/guest/moonlight"
	"github.com/m-kiszka/play-togedeck/guest/session"
)

func main() {
	inviteLink := flag.String("invite", "", "invite link from the host (only needed the first time)")
	stateFlag := flag.String("state", "", "state folder (default: %AppData%\\PlayTogedeck\\guest)")
	flag.Parse()

	dir := *stateFlag
	if dir == "" {
		var err error
		if dir, err = session.DefaultDir(); err != nil {
			log.Fatal(err)
		}
	}
	s := &session.Session{Dir: dir, Logf: log.Printf}

	var inv *invite.Invite
	if *inviteLink != "" {
		parsed, err := invite.Parse(*inviteLink)
		if err != nil {
			log.Fatalf("invite: %v", err)
		}
		inv = &parsed
	} else if h, ok := s.Saved(); ok {
		log.Printf("reconnecting to %s (%s)", h.Name, h.IP)
	} else {
		log.Fatal("no invite yet: run with -invite \"<link from your friend>\"")
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()

	host, err := s.Start(ctx, inv)
	if errors.Is(err, session.ErrNeedsInvite) {
		s.Forget()
		log.Fatal(err)
	}
	if err != nil {
		log.Fatal(err)
	}
	defer s.Close()
	log.Printf("connected to %s; forwarding Moonlight's ports from %s", host.Name, session.ListenIP)

	if !host.Paired {
		if exe, err := moonlight.Locate(); err != nil {
			log.Printf("%v: pair by hand (add PC %q in Moonlight)", err, session.ListenIP)
		} else if host.PIN == "" {
			log.Printf("not paired yet: ask for a new invite")
		} else {
			log.Printf("pairing Moonlight with PIN %s (the Deck approves it automatically)…", host.PIN)
			if err := moonlight.Pair(ctx, exe, session.ListenIP, host.PIN); err != nil {
				log.Printf("%v", err)
			} else {
				s.MarkPaired()
				log.Printf("Moonlight paired")
			}
		}
	}

	log.Printf("in Moonlight open the PC %q; press Ctrl+C to stop", session.ListenIP)
	last := ""
	for {
		select {
		case <-ctx.Done():
			return
		case <-time.After(5 * time.Second):
		}
		kind, detail := s.Path(ctx)
		if path := kind + " " + detail; path != last {
			log.Printf("path to host: %s", path)
			last = path
		}
	}
}
