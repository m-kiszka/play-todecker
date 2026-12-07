// Package invite parses PlayTodecker invite links:
//
//	playtodecker://join?v=1&host=100.71.149.85&pin=1234&name=steamdeck&key=tskey-auth-...
package invite

import (
	"errors"
	"fmt"
	"net/netip"
	"net/url"
	"regexp"
	"strings"
)

// Invite is what the host's plugin put into the link.
type Invite struct {
	Host    string // the Deck's Tailscale IPv4 address
	PIN     string // 4-digit Moonlight pairing PIN the plugin auto-approves
	Name    string // the Deck's name, for display
	AuthKey string // single-use Tailscale auth key that tags this device as a guest
}

var pinRE = regexp.MustCompile(`^\d{4}$`)

// Parse accepts the link as pasted (surrounding spaces/quotes and line breaks from chat apps are ignored).
func Parse(link string) (Invite, error) {
	link = strings.Join(strings.Fields(link), "")
	link = strings.Trim(link, `"'<>`)
	u, err := url.Parse(link)
	if err != nil || u.Scheme != "playtodecker" || (u.Host != "join" && u.Opaque != "join") {
		return Invite{}, errors.New("This is not a PlayTodecker invite link")
	}
	q := u.Query()
	if v := q.Get("v"); v != "1" {
		return Invite{}, fmt.Errorf("Unsupported invite version %q, update the app", v)
	}
	inv := Invite{Host: q.Get("host"), PIN: q.Get("pin"), Name: q.Get("name"), AuthKey: q.Get("key")}
	if addr, err := netip.ParseAddr(inv.Host); err != nil || !addr.Is4() {
		return Invite{}, errors.New("The invite has no valid host address")
	}
	if !pinRE.MatchString(inv.PIN) {
		return Invite{}, errors.New("The invite has no valid PIN")
	}
	if !strings.HasPrefix(inv.AuthKey, "tskey-") {
		return Invite{}, errors.New("The invite has no valid key")
	}
	if inv.Name == "" {
		inv.Name = "Steam Deck"
	}
	return inv, nil
}
