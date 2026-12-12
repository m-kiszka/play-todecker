package session

import (
	"context"
	"errors"
	"testing"

	"github.com/m-kiszka/play-togedeck/guest/invite"
)

func fakeProbe(t *testing.T, answer error) *[]string {
	t.Helper()
	var dialed []string
	old := probe
	probe = func(_ context.Context, addr string) error {
		dialed = append(dialed, addr)
		return answer
	}
	t.Cleanup(func() { probe = old })
	return &dialed
}

var directInvite = invite.Invite{Mode: invite.ModeDirect, Host: "185.131.163.4", PIN: "0042", Name: "steamdeck"}

func TestDirectHostIsUsedAsIsByMoonlight(t *testing.T) {
	dialed := fakeProbe(t, nil)
	s := &Session{Dir: t.TempDir()}
	inv := directInvite
	host, err := s.Start(context.Background(), &inv)
	if err != nil {
		t.Fatal(err)
	}
	if !host.Direct() || host.PIN != "0042" {
		t.Fatalf("host = %+v", host)
	}
	if got := s.MoonlightHost(); got != "185.131.163.4" {
		t.Fatalf("MoonlightHost = %q", got)
	}
	if kind, _ := s.Path(context.Background()); kind != "public-ip" {
		t.Fatalf("Path = %q", kind)
	}
	if len(*dialed) != 1 || (*dialed)[0] != "185.131.163.4:47989" {
		t.Fatalf("dialed %v", *dialed)
	}
	if saved, ok := s.Saved(); !ok || saved != host {
		t.Fatalf("saved %+v, %v", saved, ok)
	}
}

func TestUnreachableDirectHostIsKeptForTryAgain(t *testing.T) {
	fakeProbe(t, errors.New("connection refused"))
	s := &Session{Dir: t.TempDir()}
	inv := directInvite
	if _, err := s.Start(context.Background(), &inv); !errors.Is(err, ErrUnreachable) {
		t.Fatalf("err = %v", err)
	}
	if kind, _ := s.Path(context.Background()); kind != "" {
		t.Fatalf("Path = %q while unreachable", kind)
	}
	fakeProbe(t, nil)
	if _, err := s.Start(context.Background(), nil); err != nil {
		t.Fatalf("retry from the saved host: %v", err)
	}
}

func TestTailscaleHostGoesThroughTheTunnel(t *testing.T) {
	s := &Session{host: Host{IP: "100.71.149.85"}}
	if got := s.MoonlightHost(); got != ListenIP {
		t.Fatalf("MoonlightHost = %q", got)
	}
}
