package invite

import "testing"

const good = "playtogedeck://join?v=1&host=100.71.149.85&pin=0042&name=steamdeck&key=tskey-auth-kAbC-123"

func TestParse(t *testing.T) {
	inv, err := Parse(good)
	if err != nil {
		t.Fatal(err)
	}
	want := Invite{Mode: ModeTailscale, Host: "100.71.149.85", PIN: "0042", Name: "steamdeck", AuthKey: "tskey-auth-kAbC-123"}
	if inv != want {
		t.Fatalf("got %+v, want %+v", inv, want)
	}
}

func TestParseToleratesPastingNoise(t *testing.T) {
	inv, err := Parse("  \"playtogedeck://join?v=1&host=100.71.149.85&pin=0042\n&name=steamdeck&key=tskey-auth-kAbC-123\"  ")
	if err != nil || inv.AuthKey != "tskey-auth-kAbC-123" {
		t.Fatalf("got %+v, %v", inv, err)
	}
}

func TestParseRejectsBadLinks(t *testing.T) {
	for _, link := range []string{
		"",
		"https://example.com/join?v=1",
		"playtogedeck://other?v=1&host=100.71.149.85&pin=0042&key=tskey-a",
		"playtogedeck://join?v=2&host=100.71.149.85&pin=0042&key=tskey-a",
		"playtogedeck://join?v=3&mode=direct&host=185.131.163.4&pin=0042",
		"playtogedeck://join?v=2&mode=direct&host=example.com&pin=0042",
		"playtogedeck://join?v=2&mode=direct&host=185.131.163.4&pin=12345",
		"playtogedeck://join?v=1&host=not-an-ip&pin=0042&key=tskey-a",
		"playtogedeck://join?v=1&host=100.71.149.85&pin=42&key=tskey-a",
		"playtogedeck://join?v=1&host=100.71.149.85&pin=0042&key=nope",
	} {
		if _, err := Parse(link); err == nil {
			t.Errorf("expected an error for %q", link)
		}
	}
}

func TestParseDirect(t *testing.T) {
	inv, err := Parse("playtogedeck://join?v=2&mode=direct&host=185.131.163.4&pin=0042&name=steamdeck")
	if err != nil {
		t.Fatal(err)
	}
	want := Invite{Mode: ModeDirect, Host: "185.131.163.4", PIN: "0042", Name: "steamdeck"}
	if inv != want {
		t.Fatalf("got %+v, want %+v", inv, want)
	}
}
