package main

import (
	"bufio"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
	"time"
)

// Terminate CONNECT locally, so route verification and byte counts are tested
// without sending any traffic or credentials to a real proxy.
func TestVerifiedProbe(t *testing.T) {
	a := newApp(t, false)
	key, e := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if e != nil {
		t.Fatal(e)
	}
	cert := &x509.Certificate{SerialNumber: big.NewInt(1), DNSNames: []string{speedHost}, NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(time.Hour)}
	der, e := x509.CreateCertificate(rand.Reader, cert, cert, &key.PublicKey, key)
	if e != nil {
		t.Fatal(e)
	}
	leaf, e := x509.ParseCertificate(der)
	if e != nil {
		t.Fatal(e)
	}
	roots := x509.NewCertPool()
	roots.AddCert(leaf)
	cfg := &tls.Config{Certificates: []tls.Certificate{{Certificate: [][]byte{der}, PrivateKey: key}}}
	var source, payload atomic.Int64
	proxy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "CONNECT" || r.Host != speedHost+":443" {
			t.Error(r.Method, r.Host)
			return
		}
		raw, bw, e := w.(http.Hijacker).Hijack()
		if e != nil {
			t.Error(e)
			return
		}
		defer raw.Close()
		source.Store(int64(raw.RemoteAddr().(*net.TCPAddr).Port))
		fmt.Fprint(bw, "HTTP/1.1 200 OK\r\n\r\n")
		bw.Flush()
		conn := tls.Server(raw, cfg)
		reader := bufio.NewReader(conn)
		conn.SetDeadline(time.Now().Add(5 * time.Second))
		for {
			req, e := http.ReadRequest(reader)
			if e != nil {
				return
			}
			// Keep loopback probes measurable even with coarse Windows timers.
			time.Sleep(20 * time.Millisecond)
			switch req.URL.Path {
			case "/__down":
				if req.URL.Query().Get("bytes") != "524288" {
					t.Error("size")
				}
				payload.Add(int64(quick.Down))
				fmt.Fprintf(conn, "HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n", quick.Down)
				conn.Write(make([]byte, quick.Down))
			case "/__up":
				n, e := io.Copy(io.Discard, req.Body)
				if e != nil || n != int64(quick.Up) {
					t.Error(n, e)
				}
				payload.Add(n)
				fmt.Fprint(conn, "HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
				return
			default:
				t.Error(req.URL)
				return
			}
		}
	}))
	defer proxy.Close()
	controller := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		respond(w, 200, M{"connections": []M{{"chains": []string{"sample 2x"}, "metadata": M{"host": speedHost, "sourcePort": source.Load()}}}})
	}))
	defer controller.Close()
	c := Client{roots: roots, Profile: "client/mock", Controller: controller.URL, Proxy: proxy.Listener.Addr().(*net.TCPAddr).Port}
	if _, e := a.measure(t.Context(), c, "other", quick, false); !errors.Is(e, errRoute) || payload.Load() != 0 {
		t.Fatal(e, payload.Load())
	}
	r, e := a.measure(t.Context(), c, "sample 2x", quick, false)
	if e != nil || payload.Load() != int64(quick.total()) || r["saved"] != true || num(r["up_bps"]) <= 0 || num(r["down_bps"]) <= 0 {
		t.Fatal(r, e)
	}
	p, e := a.status()
	if e != nil || p.Usage["day"] != 2*int64(quick.total()) {
		t.Fatal(p, e)
	}
}
