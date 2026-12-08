package moonlight

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCommandRunsInPortableDataDir(t *testing.T) {
	old := DataDir
	defer func() { DataDir = old }()
	DataDir = filepath.Join(t.TempDir(), "PlayTogedeck", "moonlight")

	cmd := command(nil, "Moonlight.exe", "list", "127.0.0.1")
	if cmd.Dir != DataDir {
		t.Fatalf("Dir = %q, want %q", cmd.Dir, DataDir)
	}
	if _, err := os.Stat(filepath.Join(DataDir, "portable.dat")); err != nil {
		t.Fatalf("portable.dat missing: %v", err)
	}
}

func TestCommandFallsBackWhenNoDataDir(t *testing.T) {
	old := DataDir
	defer func() { DataDir = old }()
	DataDir = ""
	if dir := command(nil, "Moonlight.exe").Dir; dir != "" {
		t.Fatalf("Dir = %q, want empty", dir)
	}
}

func TestStreamArgsForceSoundOnBothSides(t *testing.T) {
	got := StreamArgs("127.0.0.1")
	want := []string{"stream", "--audio-on-host", "--no-mute-on-focus-loss", "127.0.0.1", "Desktop"}
	if len(got) != len(want) {
		t.Fatalf("StreamArgs = %q, want %q", got, want)
	}
	for i := range want {
		if got[i] != want[i] {
			t.Fatalf("StreamArgs = %q, want %q", got, want)
		}
	}
}
