// PlayTogedeck guest app: paste the invite from your friend, press Play.
package main

import (
	"context"
	"embed"
	"io"
	"io/fs"
	"log"
	"os"
	"path/filepath"

	"github.com/wailsapp/wails/v2"
	"github.com/wailsapp/wails/v2/pkg/options"
	"github.com/wailsapp/wails/v2/pkg/options/assetserver"
	"github.com/wailsapp/wails/v2/pkg/options/linux"
	"github.com/wailsapp/wails/v2/pkg/options/windows"

	"github.com/m-kiszka/play-togedeck/guest/session"
)

//go:embed frontend
var assets embed.FS

// appIcon is the window icon on Linux and the menu icon there (Windows takes it from the resources).
//
//go:embed winres/icon.png
var appIcon []byte

func main() {
	dir, err := session.DefaultDir()
	if err != nil {
		log.Fatal(err)
	}
	os.MkdirAll(dir, 0o700)
	if f, err := os.OpenFile(filepath.Join(dir, "app.log"), os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o600); err == nil {
		log.SetOutput(io.MultiWriter(f, os.Stderr))
		defer f.Close()
	}

	if err := registerLinkHandler(); err != nil {
		log.Printf("could not register playtogedeck:// links: %v", err)
	}

	app := NewApp(&session.Session{Dir: dir, Logf: log.Printf})
	sub, _ := fs.Sub(assets, "frontend")

	err = wails.Run(&options.App{
		Title:            "PlayTogedeck",
		Width:            420,
		Height:           560,
		DisableResize:    true,
		BackgroundColour: &options.RGBA{R: 22, G: 24, B: 29, A: 255},
		AssetServer:      &assetserver.Options{Assets: sub},
		OnStartup: func(ctx context.Context) {
			app.startup(ctx)
			app.HandleLink(os.Args[1:])
		},
		OnShutdown: app.shutdown,
		SingleInstanceLock: &options.SingleInstanceLock{
			UniqueId: "playtogedeck-guest-4c1d",
			OnSecondInstanceLaunch: func(data options.SecondInstanceData) {
				app.HandleLink(data.Args)
				app.focus()
			},
		},
		Bind: []interface{}{app},
		Windows: &windows.Options{
			Theme: windows.Dark,
		},
		Linux: &linux.Options{
			Icon:        appIcon,
			ProgramName: "playtogedeck", // window class, matches StartupWMClass in the .desktop file
		},
	})
	if err != nil {
		log.Fatal(err)
	}
}
