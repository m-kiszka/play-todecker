package main

import (
	"strings"
	"testing"
)

func TestDesktopEntryQuotesExec(t *testing.T) {
	entry := desktopEntry(`/home/a b/Play$Togedeck/100%/x"y\z`, "/home/a b/icon.png")
	want := `Exec="/home/a b/Play\\$Togedeck/100%%/x\\"y\\\\z" %u`
	if !strings.Contains(entry, want+"\n") {
		t.Fatalf("Exec line not found, want %s in:\n%s", want, entry)
	}
	if !strings.Contains(entry, "Icon=/home/a b/icon.png\n") {
		t.Fatalf("Icon line wrong:\n%s", entry)
	}
	if !strings.Contains(entry, "MimeType=x-scheme-handler/playtogedeck;\n") {
		t.Fatalf("MimeType missing:\n%s", entry)
	}
}
