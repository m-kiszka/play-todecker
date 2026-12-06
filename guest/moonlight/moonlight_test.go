package moonlight

import (
	"os"
	"path/filepath"
	"testing"
)

func TestCommandRunsInPortableDataDir(t *testing.T) {
	old := DataDir
	defer func() { DataDir = old }()
	DataDir = filepath.Join(t.TempDir(), "PlayTodecker", "moonlight")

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
