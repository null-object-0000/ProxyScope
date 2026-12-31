package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os/exec"
	"regexp"
	"strings"
	"time"

	"github.com/gorilla/websocket"
)

func (c Client) fetch(ctx context.Context, host, path string, verify bool) (string, []string, error) {
	t, e := c.tunnel(ctx, host)
	if e != nil {
		return "", nil, e
	}
	defer t.close()
	var chain []string
	if verify {
		chain, e = c.route(ctx, t)
		if e != nil {
			return "", nil, e
		}
	}
	r, e := t.request("GET", path, 0)
	if e != nil {
		return "", nil, e
	}
	if r.StatusCode == 403 || r.StatusCode == 451 || r.StatusCode >= 500 || path == "/cdn-cgi/trace" && r.StatusCode != 200 {
		return "", nil, errors.New("站点不可用")
	}
	data, e := io.ReadAll(io.LimitReader(r.Body, 8192))
	return string(data), chain, e
}
func exits(ctx context.Context, c Client) M {
	out := M{}
	for _, role := range []string{"default", "ai"} {
		out[role] = M{"error": "出口检测失败，请重试"}
		raw, chain, e := c.fetch(ctx, hosts[role], "/cdn-cgi/trace", true)
		if e != nil {
			continue
		}
		fields := map[string]string{}
		for line := range strings.SplitSeq(raw, "\n") {
			k, v, _ := strings.Cut(line, "=")
			fields[k] = v
		}
		ip := net.ParseIP(fields["ip"])
		if !ip.IsGlobalUnicast() || ip.IsPrivate() {
			continue
		}
		data := M{"ip": ip.String(), "country": fields["loc"], "chain": chain, "ts": time.Now().Unix()}
		out[role] = data
		raw, _, e = c.fetch(ctx, "api.iplocation.net", "/?ip="+url.QueryEscape(ip.String()), false)
		var info struct{ IP, ISP string }
		if e == nil && json.Unmarshal([]byte(raw), &info) == nil && ip.Equal(net.ParseIP(info.IP)) {
			data["isp"] = info.ISP
		}
	}
	return out
}
func (a *App) diagnostic(ctx context.Context, c Client, role, kind string) (string, error) {
	host := hosts[role]
	if host == "" {
		return "", errors.New("无效线路")
	}
	switch kind {
	case "route":
		t, e := c.tunnel(ctx, host)
		if e != nil {
			return "", e
		}
		defer t.close()
		chain, e := c.route(ctx, t)
		if e != nil {
			return "", e
		}
		r, e := t.request("HEAD", "/", 0)
		if e != nil {
			return "", e
		}
		return fmt.Sprintf("%s · HTTP %d · TLS %.0f ms · %s", host, r.StatusCode, t.ms, strings.Join(chain, " → ")), nil
	case "upload":
		r, e := a.measure(ctx, c, "", Size{Up: 8 * mib}, false)
		if e != nil {
			return "", e
		}
		return fmt.Sprintf("%s · 8 MiB 上传 %.1f 秒 · %.0f KiB/s", r["node"], r["up_elapsed_s"], num(r["up_bps"])/1024), nil
	case "ping":
		ctx, cancel := context.WithTimeout(ctx, 18*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, "ping", "-n", "-c", "5", "-W", "2", "1.1.1.1")
		cmd.Env = []string{"LC_ALL=C", "PATH=/usr/bin:/bin"}
		b, _ := cmd.Output()
		m := regexp.MustCompile(`([0-9.]+)% packet loss`).FindSubmatch(b)
		if m == nil {
			return "", errors.New("系统 ICMP 不可用")
		}
		return "本机到 1.1.1.1 · 丢包 " + string(m[1]) + "% · 不能代表代理节点丢包", nil
	case "ws":
		d := websocket.Dialer{HandshakeTimeout: 8 * time.Second, Proxy: func(*http.Request) (*url.URL, error) { return url.Parse(fmt.Sprintf("http://127.0.0.1:%d", c.Proxy)) }}
		ws, _, e := d.DialContext(ctx, "wss://echo.websocket.org/", nil)
		if e != nil {
			return "", e
		}
		defer ws.Close()
		ws.SetReadLimit(8192)
		var times []float64
		for i := 0; i < 10; i++ {
			if i > 0 && !pause(ctx, 10*time.Second) {
				return "", ctx.Err()
			}
			start := time.Now()
			ws.SetReadDeadline(start.Add(8 * time.Second))
			ws.SetWriteDeadline(start.Add(8 * time.Second))
			msg := fmt.Sprintf("proxyscope-%d", i)
			if e = ws.WriteMessage(websocket.TextMessage, []byte(msg)); e != nil {
				return "", e
			}
			for j := 0; j < 3; j++ {
				_, b, e := ws.ReadMessage()
				if e != nil {
					return "", e
				}
				if string(b) == msg {
					times = append(times, time.Since(start).Seconds()*1000)
					break
				}
			}
			if len(times) != i+1 {
				return "", errors.New("回显不匹配")
			}
		}
		_, sd := stats(times)
		return fmt.Sprintf("90 秒 WebSocket · 10/10 回显 · 中位 %.0f ms · 抖动 %.0f ms", median(times), sd), nil
	}
	return "", errors.New("无效诊断")
}
