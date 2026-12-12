// Package invite parses PlayTogedeck invite links:
//
//	playtogedeck://join?v=1&host=100.71.149.85&pin=1234&name=steamdeck&key=tskey-auth-...   (Tailscale)
//	playtogedeck://join?v=2&mode=direct&host=185.131.163.4&pin=1234&name=steamdeck          (direct)
package invite

import (
	"errors"
	"fmt"
	"net/netip"
	"net/url"
	"regexp"
	"strings"
)

// Connection modes.
const (
	ModeTailscale = "tailscale" // join the host's tailnet with the auth key, Moonlight goes through the tunnel
	ModeDirect    = "direct"    // Moonlight connects straight to the host's public IP (ports opened with UPnP)
)

// Invite is what the host's plugin put into the link.
type Invite struct {
	Mode    string
	Host    string // the Deck's Tailscale IPv4 address, or its public IPv4 address in direct mode
	PIN     string // 4-digit Moonlight pairing PIN the plugin auto-approves
	Name    string // the Deck's name, for display
	AuthKey string // single-use Tailscale auth key that tags this device as a guest (Tailscale mode only)
}

var pinRE = regexp.MustCompile(`^\d{4}$`)

// Parse accepts the link as pasted (surrounding spaces/quotes and line breaks from chat apps are ignored).
func Parse(link string) (Invite, error) {
	link = strings.Join(strings.Fields(link), "")
	link = strings.Trim(link, `"'<>`)
	u, err := url.Parse(link)
	if err != nil || u.Scheme != "playtogedeck" || (u.Host != "join" && u.Opaque != "join") {
		return Invite{}, errors.New("This is not a PlayTogedeck invite link")
	}
	q := u.Query()
	inv := Invite{Host: q.Get("host"), PIN: q.Get("pin"), Name: q.Get("name"), AuthKey: q.Get("key")}
	switch v := q.Get("v"); {
	case v == "1":
		inv.Mode = ModeTailscale
	case v == "2" && q.Get("mode") == ModeDirect:
		inv.Mode, inv.AuthKey = ModeDirect, ""
	default:
		return Invite{}, fmt.Errorf("Unsupported invite version %q, update the app", v)
	}
	if addr, err := netip.ParseAddr(inv.Host); err != nil || !addr.Is4() {
		return Invite{}, errors.New("The invite has no valid host address")
	}
	if !pinRE.MatchString(inv.PIN) {
		return Invite{}, errors.New("The invite has no valid PIN")
	}
	if inv.Mode == ModeTailscale && !strings.HasPrefix(inv.AuthKey, "tskey-") {
		return Invite{}, errors.New("The invite has no valid key")
	}
	if inv.Name == "" {
		inv.Name = "Steam Deck"
	}
	return inv, nil
}
