package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/tls"
	"errors"
	"fmt"
	"io"
	"math"
	"net"
	"net/http"
	"regexp"
	"slices"
	"sort"
	"time"
)

type Size struct {
	Down, Up, Mode int
	Duration       float64
}

var quick = Size{512 << 10, 256 << 10, 1, 0}

func size(eco, up, down bool, duration float64) Size {
	if duration == 0 {
		duration = 3.5
	}
	x := Size{4 * mib, 4 * mib, 0, min(10, max(1.5, duration))}
	if eco {
		x = quick
	}
	if up {
		x.Down = 0
	}
	if down {
		x.Up = 0
	}
	return x
}
func (x Size) total() int {
	n := x.Down + x.Up
	if x.Duration > 0 && x.Up > 0 {
		n += 128 << 10
	}
	return n
}

type Tunnel struct {
	net.Conn
	host   string
	reader *bufio.Reader
	ms     float64
	stop   func() bool
}

func (t *Tunnel) close() { t.stop(); t.Close() }
func (c Client) tunnel(ctx context.Context, host string) (*Tunnel, error) {
	start := time.Now()
	raw, e := (&net.Dialer{Timeout: 6 * time.Second}).DialContext(ctx, "tcp", fmt.Sprintf("127.0.0.1:%d", c.Proxy))
	if e != nil {
		return nil, e
	}
	stop := context.AfterFunc(ctx, func() { raw.Close() })
	fail := func(e error) (*Tunnel, error) { stop(); raw.Close(); return nil, e }
	raw.SetDeadline(time.Now().Add(10 * time.Second))
	if _, e = fmt.Fprintf(raw, "CONNECT %s:443 HTTP/1.1\r\nHost: %s:443\r\n\r\n", host, host); e != nil {
		return fail(e)
	}
	res, e := http.ReadResponse(bufio.NewReader(raw), &http.Request{Method: "CONNECT"})
	if e != nil {
		return fail(e)
	}
	if res.StatusCode != 200 {
		return fail(errors.New("代理 CONNECT 失败"))
	}
	conn := tls.Client(raw, &tls.Config{ServerName: host, RootCAs: c.roots, MinVersion: tls.VersionTLS12})
	if e = conn.HandshakeContext(ctx); e != nil {
		return fail(e)
	}
	return &Tunnel{conn, host, bufio.NewReader(conn), math.Round(time.Since(start).Seconds() * 1000), stop}, nil
}
func (t *Tunnel) request(method, path string, n int) (*http.Response, error) {
	t.SetDeadline(time.Now().Add(30 * time.Second))
	req, e := http.NewRequest(method, "https://"+t.host+path, bytes.NewReader(make([]byte, n)))
	if e != nil {
		return nil, e
	}
	if e = req.Write(t.Conn); e != nil {
		return nil, e
	}
	return http.ReadResponse(t.reader, req)
}
func (c Client) route(ctx context.Context, t *Tunnel) ([]string, error) {
	port := str(t.LocalAddr().(*net.TCPAddr).Port)
	for i := 0; i < 4; i++ {
		var raw Connections
		if e := c.call(ctx, "GET", "/connections", nil, &raw); e != nil {
			return nil, e
		}
		var chain []string
		count := 0
		for _, r := range raw.Connections {
			if str(r.Metadata.SourcePort) == port && (r.Metadata.Host == t.host || r.Metadata.SniffHost == t.host) {
				chain = r.Chains
				count++
			}
		}
		if count == 1 && len(chain) > 0 {
			return chain, nil
		}
		if count > 1 || !pause(ctx, 80*time.Millisecond) {
			break
		}
	}
	return nil, fmt.Errorf("%w，未能核验代理连接", errRoute)
}
func (t *Tunnel) upload(n int) (float64, error) {
	start := time.Now()
	res, e := t.request("POST", "/__up", n)
	if e != nil {
		return 0, e
	}
	defer res.Body.Close()
	if res.StatusCode/100 != 2 {
		return 0, errors.New("上传失败")
	}
	_, e = io.Copy(io.Discard, io.LimitReader(res.Body, 1<<20))
	return time.Since(start).Seconds(), e
}

var errRoute = errors.New("实际出口与目标不符，已跳过测速")

func (s *Store) measure(ctx context.Context, c Client, want string, x Size, paid bool) (M, error) {
	if x.total() == 0 {
		return nil, errors.New("请选择测速方向")
	}
	t, e := c.tunnel(ctx, speedHost)
	if e != nil {
		return nil, e
	}
	defer func() { t.close() }()
	chain, e := c.route(ctx, t)
	if e != nil {
		return nil, e
	}
	n := chain[0]
	if !realRoute(n) || want != "" && want != n || !c.same() {
		return nil, errRoute
	}
	if !paid {
		if e = s.reserve(charge(n, x.total()), "测速"); e != nil {
			return nil, e
		}
	}
	r := M{"node": n, "chains": chain, "connect_ms": t.ms, "economy": x.Mode, "ok": true, "host": speedHost, "proxy_port": c.Proxy}
	payload := 0
	if x.Down > 0 {
		start := time.Now()
		resp, e := t.request("GET", fmt.Sprintf("/__down?bytes=%d", x.Down), 0)
		if e != nil {
			return nil, e
		}
		r["ttfb_ms"] = time.Since(start).Seconds() * 1000
		if resp.StatusCode != 200 {
			return nil, errors.New("下载失败")
		}
		if x.Duration > 0 {
			start = time.Now()
		}
		buf := make([]byte, 64<<10)
		partial := false
		for payload <= x.Down {
			nread, err := resp.Body.Read(buf)
			payload += nread
			if err == io.EOF {
				break
			}
			if err != nil {
				return nil, err
			}
			if x.Duration > 0 && time.Since(start).Seconds() >= x.Duration && payload < x.Down {
				partial = true
				break
			}
		}
		elapsed := time.Since(start).Seconds()
		if !partial && payload != x.Down || payload == 0 || elapsed <= 0 {
			return nil, errors.New("下载不完整")
		}
		r["down_bps"] = math.Round(float64(payload) / elapsed)
		r["down_bytes"] = payload
		r["down_elapsed_s"] = elapsed
		if partial || resp.Close {
			t.close()
			if x.Up > 0 {
				next, err := c.tunnel(ctx, speedHost)
				if err != nil {
					return nil, err
				}
				t = next
				verified, err := c.route(ctx, t)
				if err != nil || verified[0] != n {
					return nil, errRoute
				}
			}
		} else {
			resp.Body.Close()
		}
	}
	if x.Up > 0 {
		sent := x.Up
		if x.Duration > 0 {
			sent = 128 << 10
		}
		elapsed, err := t.upload(sent)
		if err != nil {
			return nil, err
		}
		payload += sent
		if x.Duration > 0 && elapsed > 0 && elapsed < 1.5 {
			r["probe_bytes"] = sent
			sent = min(x.Up, max(256<<10, int(float64(sent)*min(2.5, x.Duration)/elapsed/65536)*65536))
			elapsed, err = t.upload(sent)
			if err != nil {
				return nil, err
			}
			payload += sent
		}
		if elapsed <= 0 {
			return nil, errors.New("上传计时失败")
		}
		r["up_bps"] = math.Round(float64(sent) / elapsed)
		r["up_bytes"] = sent
		r["up_elapsed_s"] = elapsed
	}
	r["payload_bytes"] = payload
	if !c.same() {
		return nil, errRoute
	}
	if e = s.record(c, r); e != nil {
		return nil, e
	}
	r["saved"] = true
	return r, nil
}
func (a *App) via(ctx context.Context, c Client, g, old, target, want string, x Size) (result M, err error) {
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	if g != "" && old != target {
		p, e := c.proxies()
		if e != nil {
			return nil, e
		}
		if !c.same() || old == "" || p[g].Now != old || p[g].Type != "Selector" || !slices.Contains(p[g].All, target) {
			return nil, errRoute
		}
		defer func() {
			if e := c.restore(g, target, old); e != nil {
				err = e
			}
		}()
		if e = c.put(g, target); e != nil {
			return nil, e
		}
	}
	return a.measure(ctx, c, want, x, false)
}
func (a *App) current(ctx context.Context, c Client, b M) (M, error) {
	x := size(b["economy"] == true, b["up_only"] == true, b["down_only"] == true, num(b["duration"]))
	g := str(b["group"])
	if g == "" {
		return a.measure(ctx, c, "", x, false)
	}
	rt, e := c.routing()
	if e != nil {
		return nil, e
	}
	leaf := rt.Groups.leaf(g)
	if !rt.Groups.real(leaf) {
		return nil, errRoute
	}
	if rt.ready() {
		pg := rt.Groups[probeGroup]
		target := leaf
		if !slices.Contains(pg.All, leaf) {
			target = g
		}
		return a.via(ctx, c, probeGroup, pg.Now, target, leaf, x)
	}
	return a.measure(ctx, c, leaf, x, false)
}
func (a *App) batchStream(w http.ResponseWriter, r *http.Request, c Client) {
	ctx, cancel := context.WithCancel(r.Context())
	a.mu.Lock()
	a.batch = cancel
	a.mu.Unlock()
	defer func() { cancel(); a.mu.Lock(); a.batch = nil; a.mu.Unlock() }()
	fail := func(e error) { send(w, "error", M{"error": e.Error()}) }
	q := r.URL.Query()
	rt, e := c.routing()
	if e != nil {
		fail(e)
		return
	}
	group := q.Get("group")
	via := probeGroup
	if !rt.ready() {
		if q.Get("allow_live") != "1" {
			fail(errors.New("未启用独立测速组，请先确认临时切换"))
			return
		}
		t, err := c.tunnel(ctx, speedHost)
		if err != nil {
			fail(err)
			return
		}
		chain, err := c.route(ctx, t)
		t.close()
		if err != nil {
			fail(err)
			return
		}
		via = ""
		for _, n := range chain {
			if rt.Groups[n].Type == "Selector" {
				via = n
				break
			}
		}
	}
	pg := rt.Groups[via]
	if via == "" || pg.Now == "" {
		fail(errRoute)
		return
	}
	rx, e := regexp.Compile("(?i)" + q.Get("filter"))
	if e != nil {
		fail(e)
		return
	}
	list := rt.Groups[group].All
	explicit := len(q["node"]) > 0
	if explicit {
		list = q["node"][:min(30, len(q["node"]))]
	}
	cap := num(q.Get("max_factor"))
	names := []string{}
	for _, n := range list {
		f := factor(n)
		if rt.Groups.real(n) && slices.Contains(pg.All, n) && rx.MatchString(n) && (cap <= 0 || f >= 0 && f <= cap) && !slices.Contains(names, n) {
			names = append(names, n)
		}
	}
	if len(names) == 0 {
		fail(errors.New("筛选后没有可测速节点"))
		return
	}
	send(w, "stage", M{"stage": "delay", "total_candidates": len(names), "switch_group": via})
	d := c.delays(ctx, names, 4000)
	if !explicit {
		names = slices.DeleteFunc(names, func(n string) bool { return d[n] == 0 })
		sort.SliceStable(names, func(i, j int) bool { return d[names[i]] < d[names[j]] })
		top := int(num(q.Get("top")))
		if top == 0 {
			top = 5
		}
		names = names[:min(len(names), max(1, min(30, top)))]
	}
	if len(names) == 0 && ctx.Err() == nil {
		fail(errors.New("延迟检测均失败"))
		return
	}
	x := size(q.Get("economy") == "1", q.Get("up_only") == "1", q.Get("down_only") == "1", num(q.Get("duration")))
	results := []M{}
	for i, n := range names {
		if ctx.Err() != nil || !send(w, "testing", M{"index": i + 1, "total": len(names), "node": n, "delay_ms": d[n]}) {
			break
		}
		v, err := a.via(ctx, c, via, pg.Now, n, n, x)
		if err != nil {
			if ctx.Err() != nil {
				break
			}
			if errors.Is(err, errBudget) || errors.Is(err, errRoute) || !c.same() || errors.Is(err, errRestore) {
				fail(err)
				return
			}
			v = M{"ok": false, "error": err.Error()}
		}
		v["requested_node"] = n
		v["delay_ms"] = d[n]
		results = append(results, v)
		if !send(w, "result", M{"item": v, "index": i + 1, "total": len(names)}) {
			break
		}
	}
	key := "up_bps"
	if q.Get("sort") == "down" {
		key = "down_bps"
	}
	sort.SliceStable(results, func(i, j int) bool { return num(results[i][key]) > num(results[j][key]) })
	var best M
	if len(results) > 0 && results[0]["ok"] == true {
		best = results[0]
	}
	send(w, "done", M{"results": results, "best": best, "cancelled": ctx.Err() != nil, "tested": len(results), "delay_ok": len(d), "switch_group": via})
}
