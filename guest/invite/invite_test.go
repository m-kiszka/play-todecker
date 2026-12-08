package invite

import "testing"

const good = "playtogedeck://join?v=1&host=100.71.149.85&pin=0042&name=steamdeck&key=tskey-auth-kAbC-123"

func TestParse(t *testing.T) {
	inv, err := Parse(good)
	if err != nil {
		t.Fatal(err)
	}
	want := Invite{Host: "100.71.149.85", PIN: "0042", Name: "steamdeck", AuthKey: "tskey-auth-kAbC-123"}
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
		"playtogedeck://join?v=1&host=not-an-ip&pin=0042&key=tskey-a",
		"playtogedeck://join?v=1&host=100.71.149.85&pin=42&key=tskey-a",
		"playtogedeck://join?v=1&host=100.71.149.85&pin=0042&key=nope",
	} {
		if _, err := Parse(link); err == nil {
			t.Errorf("expected an error for %q", link)
		}
	}
}
