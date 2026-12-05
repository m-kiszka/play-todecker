package tunnel

import (
	"bufio"
	"context"
	"fmt"
	"net"
	"testing"
	"time"
)

// echoDialer sends every connection to local echo servers instead of the tailnet and records targets.
type echoDialer struct {
	tcp, udp string
	targets  chan string
}

func (d *echoDialer) Dial(ctx context.Context, network, address string) (net.Conn, error) {
	d.targets <- network + " " + address
	if network == "tcp" {
		return net.Dial("tcp", d.tcp)
	}
	return net.Dial("udp", d.udp)
}

func freePort(t *testing.T, network string) int {
	t.Helper()
	if network == "tcp" {
		ln, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		defer ln.Close()
		return ln.Addr().(*net.TCPAddr).Port
	}
	pc, err := net.ListenPacket("udp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer pc.Close()
	return pc.LocalAddr().(*net.UDPAddr).Port
}

func startEchoServers(t *testing.T) (tcpAddr, udpAddr string) {
	t.Helper()
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { ln.Close() })
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			go func() {
				defer c.Close()
				r := bufio.NewReader(c)
				for {
					line, err := r.ReadString('\n')
					if err != nil {
						return
					}
					c.Write([]byte("echo " + line))
				}
			}()
		}
	}()
	pc, err := net.ListenPacket("udp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { pc.Close() })
	go func() {
		buf := make([]byte, 2048)
		for {
			n, from, err := pc.ReadFrom(buf)
			if err != nil {
				return
			}
			pc.WriteTo(append([]byte("echo "), buf[:n]...), from)
		}
	}()
	return ln.Addr().String(), pc.LocalAddr().String()
}

func TestForwardsTCPAndUDPToHost(t *testing.T) {
	tcpEcho, udpEcho := startEchoServers(t)
	dialer := &echoDialer{tcp: tcpEcho, udp: udpEcho, targets: make(chan string, 10)}
	tcpPort, udpPort := freePort(t, "tcp"), freePort(t, "udp")
	fwd := &Forwarder{Dialer: dialer, HostIP: "100.71.149.85", ListenIP: "127.0.0.1", TCP: []int{tcpPort}, UDP: []int{udpPort}}

	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- fwd.Run(ctx) }()
	defer func() {
		cancel()
		<-done
	}()

	var conn net.Conn
	var err error
	for i := 0; i < 50; i++ { // wait for listeners
		if conn, err = net.Dial("tcp", fmt.Sprintf("127.0.0.1:%d", tcpPort)); err == nil {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	conn.SetDeadline(time.Now().Add(3 * time.Second))
	conn.Write([]byte("hello\n"))
	reply, err := bufio.NewReader(conn).ReadString('\n')
	if err != nil || reply != "echo hello\n" {
		t.Fatalf("tcp reply %q, %v", reply, err)
	}
	if got, want := <-dialer.targets, fmt.Sprintf("tcp 100.71.149.85:%d", tcpPort); got != want {
		t.Fatalf("dialed %q, want %q", got, want)
	}

	uc, err := net.Dial("udp", fmt.Sprintf("127.0.0.1:%d", udpPort))
	if err != nil {
		t.Fatal(err)
	}
	defer uc.Close()
	uc.SetDeadline(time.Now().Add(3 * time.Second))
	buf := make([]byte, 64)
	for i := 0; i < 2; i++ { // second datagram reuses the same mapping
		uc.Write([]byte("ping"))
		n, err := uc.Read(buf)
		if err != nil || string(buf[:n]) != "echo ping" {
			t.Fatalf("udp reply %q, %v", buf[:n], err)
		}
	}
	if got, want := <-dialer.targets, fmt.Sprintf("udp 100.71.149.85:%d", udpPort); got != want {
		t.Fatalf("dialed %q, want %q", got, want)
	}
	select {
	case extra := <-dialer.targets:
		t.Fatalf("unexpected extra dial %q (UDP mapping not reused)", extra)
	default:
	}
}

func TestPortInUseIsReported(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	port := ln.Addr().(*net.TCPAddr).Port
	fwd := &Forwarder{Dialer: &echoDialer{targets: make(chan string, 1)}, HostIP: "h", ListenIP: "127.0.0.1", TCP: []int{port}, UDP: []int{}}
	if err := fwd.Run(context.Background()); err == nil {
		t.Fatal("expected an error for a busy port")
	}
}
