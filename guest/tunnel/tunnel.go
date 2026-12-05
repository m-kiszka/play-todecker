// Package tunnel forwards Moonlight's ports from 127.0.0.1 to the host's Sunshine over an embedded,
// userspace Tailscale node (tsnet): no admin rights, no network driver on the guest's PC.
package tunnel

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"sync"
	"time"
)

// Sunshine's GameStream ports (https://docs.lizardbyte.dev/projects/sunshine/latest/md_docs_2getting__started.html).
var (
	TCPPorts = []int{47984, 47989, 48010}
	UDPPorts = []int{47998, 47999, 48000, 48002, 48010}
)

// UDPIdleTimeout drops a UDP mapping after this long without traffic in either direction.
const UDPIdleTimeout = 2 * time.Minute

// Dialer opens connections to the host through the tailnet (tsnet.Server.Dial satisfies it).
type Dialer interface {
	Dial(ctx context.Context, network, address string) (net.Conn, error)
}

// Forwarder listens on ListenIP and relays every Sunshine port to HostIP through Dialer.
type Forwarder struct {
	Dialer   Dialer
	HostIP   string
	ListenIP string // usually 127.0.0.1
	Logf     func(format string, args ...any)

	TCP []int // defaults to TCPPorts
	UDP []int // defaults to UDPPorts
}

func (f *Forwarder) logf(format string, args ...any) {
	if f.Logf != nil {
		f.Logf(format, args...)
	}
}

// Run starts all listeners and blocks until ctx is cancelled or a listener cannot be opened.
func (f *Forwarder) Run(ctx context.Context) error {
	tcpPorts, udpPorts := f.TCP, f.UDP
	if tcpPorts == nil {
		tcpPorts = TCPPorts
	}
	if udpPorts == nil {
		udpPorts = UDPPorts
	}

	var closers []io.Closer
	defer func() {
		for _, c := range closers {
			c.Close()
		}
	}()

	var wg sync.WaitGroup
	for _, port := range tcpPorts {
		ln, err := net.Listen("tcp", net.JoinHostPort(f.ListenIP, fmt.Sprint(port)))
		if err != nil {
			return fmt.Errorf("listen tcp %d: %w (is another Moonlight host or Sunshine using it?)", port, err)
		}
		closers = append(closers, ln)
		wg.Add(1)
		go func(port int) {
			defer wg.Done()
			f.serveTCP(ctx, ln, port)
		}(port)
	}
	for _, port := range udpPorts {
		addr := &net.UDPAddr{IP: net.ParseIP(f.ListenIP), Port: port}
		pc, err := net.ListenUDP("udp", addr)
		if err != nil {
			return fmt.Errorf("listen udp %d: %w", port, err)
		}
		closers = append(closers, pc)
		wg.Add(1)
		go func(port int) {
			defer wg.Done()
			f.serveUDP(ctx, pc, port)
		}(port)
	}
	f.logf("forwarding %v/tcp and %v/udp from %s to %s", tcpPorts, udpPorts, f.ListenIP, f.HostIP)

	<-ctx.Done()
	for _, c := range closers {
		c.Close()
	}
	closers = nil
	wg.Wait()
	return ctx.Err()
}

func (f *Forwarder) serveTCP(ctx context.Context, ln net.Listener, port int) {
	target := net.JoinHostPort(f.HostIP, fmt.Sprint(port))
	for {
		local, err := ln.Accept()
		if err != nil {
			return // listener closed
		}
		go func() {
			defer local.Close()
			remote, err := f.Dialer.Dial(ctx, "tcp", target)
			if err != nil {
				f.logf("tcp %d: dial host: %v", port, err)
				return
			}
			defer remote.Close()
			pipe(local, remote)
		}()
	}
}

// pipe copies both ways and returns when either side is done.
func pipe(a, b net.Conn) {
	done := make(chan struct{}, 2)
	cp := func(dst, src net.Conn) {
		io.Copy(dst, src)
		if cw, ok := dst.(interface{ CloseWrite() error }); ok {
			cw.CloseWrite()
		}
		done <- struct{}{}
	}
	go cp(a, b)
	go cp(b, a)
	<-done
}

type udpMapping struct {
	remote   net.Conn
	lastSeen time.Time
}

// serveUDP keeps one tailnet "connection" per local client address, so Sunshine sees a stable
// source port for each Moonlight socket (video, audio and control use separate ports).
func (f *Forwarder) serveUDP(ctx context.Context, pc *net.UDPConn, port int) {
	target := net.JoinHostPort(f.HostIP, fmt.Sprint(port))
	var mu sync.Mutex
	mappings := map[string]*udpMapping{}

	// Reap idle mappings.
	go func() {
		ticker := time.NewTicker(30 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-ticker.C:
				mu.Lock()
				for key, m := range mappings {
					if time.Since(m.lastSeen) > UDPIdleTimeout {
						m.remote.Close()
						delete(mappings, key)
					}
				}
				mu.Unlock()
			}
		}
	}()
	defer func() {
		mu.Lock()
		for _, m := range mappings {
			m.remote.Close()
		}
		mu.Unlock()
	}()

	buf := make([]byte, 64*1024)
	for {
		n, client, err := pc.ReadFromUDP(buf)
		if err != nil {
			if errors.Is(err, net.ErrClosed) {
				return
			}
			continue
		}
		key := client.String()
		mu.Lock()
		m := mappings[key]
		if m == nil {
			remote, err := f.Dialer.Dial(ctx, "udp", target)
			if err != nil {
				mu.Unlock()
				f.logf("udp %d: dial host: %v", port, err)
				continue
			}
			m = &udpMapping{remote: remote}
			mappings[key] = m
			go f.udpReturn(pc, client, m, &mu)
		}
		m.lastSeen = time.Now()
		remote := m.remote
		mu.Unlock()
		if _, err := remote.Write(buf[:n]); err != nil {
			f.logf("udp %d: write to host: %v", port, err)
		}
	}
}

func (f *Forwarder) udpReturn(pc *net.UDPConn, client *net.UDPAddr, m *udpMapping, mu *sync.Mutex) {
	buf := make([]byte, 64*1024)
	for {
		n, err := m.remote.Read(buf)
		if err != nil {
			return
		}
		mu.Lock()
		m.lastSeen = time.Now()
		mu.Unlock()
		if _, err := pc.WriteToUDP(buf[:n], client); err != nil {
			return
		}
	}
}

// StdLogf is a convenience logger for command-line tools.
func StdLogf(format string, args ...any) { log.Printf(format, args...) }
