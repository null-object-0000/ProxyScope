package main

import (
	"context"
	"crypto/rand"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"time"
)

func sandbox(ctx context.Context, p Pool) (Client, func(), error) {
	var c Client
	data, e := exec.CommandContext(ctx, "ip", "-j", "route", "show", "default").Output()
	var routes []struct{ Dev string }
	if e != nil || json.Unmarshal(data, &routes) != nil || len(routes) == 0 || routes[0].Dev == "" {
		return c, nil, errors.New("未找到默认网卡")
	}
	api, e := net.Listen("tcp4", "127.0.0.1:0")
	if e != nil {
		return c, nil, e
	}
	proxy, e := net.Listen("tcp4", "127.0.0.1:0")
	api.Close()
	if e != nil {
		return c, nil, e
	}
	proxy.Close()
	c = Client{Controller: api.Addr().String(), Proxy: proxy.Addr().(*net.TCPAddr).Port, Profile: p.ID, Token: rand.Text()}
	configs := []M{}
	for _, n := range p.Nodes {
		configs = append(configs, n.Config)
	}
	cfg := M{"mixed-port": c.Proxy, "allow-lan": false, "interface-name": routes[0].Dev, "external-controller": c.Controller, "secret": c.Token, "log-level": "error", "proxies": configs, "proxy-groups": []M{{"name": "Probe", "type": "select", "proxies": p.names()}}, "rules": []string{"MATCH,Probe"}, "dns": M{"enable": true, "ipv6": false, "nameserver": []string{"https://223.5.5.5/dns-query"}, "enhanced-mode": "redir-host"}}
	data, e = json.Marshal(cfg)
	if e != nil {
		return c, nil, e
	}
	dir, e := os.MkdirTemp("", "proxyscope-")
	if e != nil {
		return c, nil, e
	}
	cmd := exec.CommandContext(ctx, filepath.Join(home, ".local/lib/proxyscope/mihomo"), "-d", dir)
	cmd.Env = []string{"HOME=" + dir, "PATH=/usr/bin:/bin"}
	if e = os.WriteFile(filepath.Join(dir, "config.yaml"), data, 0600); e == nil {
		e = cmd.Start()
	}
	if e != nil {
		os.RemoveAll(dir)
		return c, nil, e
	}
	done := make(chan struct{})
	go func() { cmd.Wait(); close(done) }()
	cleanup := func() { cmd.Process.Kill(); <-done; os.RemoveAll(dir) }
	for i := 0; i < 60 && ctx.Err() == nil; i++ {
		select {
		case <-done:
			cleanup()
			return c, nil, errors.New("独立内核加载失败")
		default:
		}
		var v struct{ Version string }
		if c.call(ctx, "GET", "/version", nil, &v) == nil && v.Version != "" {
			return c, cleanup, nil
		}
		pause(ctx, 50*time.Millisecond)
	}
	cleanup()
	return c, nil, errors.New("独立内核启动超时")
}
func (a *App) bestRequest(path string, b M) (any, error) {
	if path == "/inventory" {
		role := str(b["role"])
		if hosts[role] == "" {
			return nil, errors.New("无效线路")
		}
		items := []M{}
		for _, p := range a.plan(Options{Role: role}) {
			items = append(items, M{"id": p.ID, "label": p.Label, "nodes": p.names()})
		}
		return items, nil
	}
	o, e := a.options(b)
	if e != nil {
		return nil, e
	}
	if path == "/api/best/preview" {
		pools := a.plan(o)
		stage, chosen, full := firstRound(pools, o)
		counts := map[string]int{}
		unknown := 0
		var reserved int64
		for _, n := range chosen {
			counts[n.Profile]++
			reserved += charge(n.Name, stages[stage].total())
			if factor(n.Name) < 0 {
				unknown++
			}
		}
		groups := []M{}
		for _, p := range pools {
			groups = append(groups, M{"label": p.Label, "count": counts[p.ID]})
		}
		return M{"limit": o.Limit, "count": len(chosen), "reserved": reserved, "full": full, "unknown": unknown, "probes": len(rounds(pools)), "groups": groups}, nil
	}
	if !a.speed.TryLock() {
		return nil, errBusy
	}
	ctx := a.newJob()
	a.mu.Lock()
	job := maps.Clone(a.job)
	a.mu.Unlock()
	go func() { defer a.speed.Unlock(); a.compare(ctx, o) }()
	return job, nil
}
func (a *App) newJob() context.Context {
	a.mu.Lock()
	defer a.mu.Unlock()
	ctx, cancel := context.WithCancel(a.ctx)
	a.stop = cancel
	a.job = M{"running": true, "id": rand.Text(), "message": "正在读取本地配置", "results": []M{}, "skipped": []string{}}
	return ctx
}
func (a *App) update(v M) { a.mu.Lock(); maps.Copy(a.job, v); a.mu.Unlock() }
func (a *App) compare(ctx context.Context, o Options) {
	msg, e := a.work(ctx, o)
	if e != nil {
		msg = e.Error()
		if ctx.Err() != nil && errors.Is(e, context.Canceled) {
			msg = "已停止，未应用线路"
		}
	}
	a.event(msg)
	a.mu.Lock()
	defer a.mu.Unlock()
	a.stop()
	a.stop = nil
	a.job["running"] = false
	a.job["message"] = msg
	a.job["error"] = e != nil
}
func (a *App) work(ctx context.Context, o Options) (string, error) {
	old, e := flClient()
	if e != nil {
		return "", e
	}
	rt, e := old.routing()
	if e != nil {
		return "", e
	}
	if rt.Mode != "rule" {
		return "", errors.New("请在规则模式下选优")
	}
	pools := a.plan(o)
	engines := map[string]Client{}
	skipped := []string{}
	var charged int64
	attempts := 0
	a.update(M{"limit": o.Limit, "charged": charged, "attempts": 0})
	metrics, e := a.metrics()
	if e != nil {
		return "", e
	}
	for i, p := range pools {
		if ctx.Err() != nil {
			return "", ctx.Err()
		}
		pools[i].Nodes = nil
		if len(p.Nodes) == 0 {
			skipped = append(skipped, p.Label+"（无候选）")
			continue
		}
		a.update(M{"message": "延迟预筛 · " + p.Label})
		c, cleanup, e := sandbox(ctx, p)
		if e != nil {
			skipped = append(skipped, p.Label+"（临时内核未就绪）")
			continue
		}
		defer cleanup()
		engines[p.ID] = c
		delays := c.delays(ctx, p.names(), 3000)
		if ctx.Err() != nil {
			return "", ctx.Err()
		}
		for _, n := range p.Nodes {
			attempts++
			n.Delay = delays[n.Name]
			if n.Delay == 0 {
				a.observe(p.ID, n.Name, nil, false)
				continue
			}
			a.observe(p.ID, n.Name, n.Delay, true)
			pools[i].Nodes = append(pools[i].Nodes, n)
		}
		list := pools[i].Nodes
		sort.SliceStable(list, func(i, j int) bool { return list[i].Delay < list[j].Delay })
		if len(list) == 0 {
			skipped = append(skipped, p.Label+"（延迟检测均失败）")
		}
	}
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	all := rounds(pools)
	a.update(M{"skipped": skipped})
	if o.Mode == "latency" {
		sort.SliceStable(all, func(i, j int) bool { return all[i].Delay < all[j].Delay })
		rows := []M{}
		for _, n := range all {
			rows = append(rows, M{"node": n.Name, "label": n.Label, "delay": n.Delay, "stage": "latency", "rounds": 1})
		}
		a.update(M{"results": rows, "attempts": attempts})
		return fmt.Sprintf("延迟检测完成 · %d/%d 个可用，未修改线路", len(rows), attempts), nil
	}
	attempts = 0
	stage, chosen, _ := firstRound(pools, o)
	steps := []string{stage}
	if o.Mode == "smart" {
		steps = append(steps, "full", "repeat")
	}
	var ranked []*Candidate
	precise := false
	for _, step := range steps {
		if step != stage {
			chosen = refine(ranked, step, o.Limit-charged)
		}
		for i, n := range chosen {
			if ctx.Err() != nil {
				return "", ctx.Err()
			}
			x := stages[step]
			cost := charge(n.Name, x.total())
			if cost > o.Limit-charged {
				continue
			}
			if step == "full" {
				precise = true
			}
			if e = a.reserve(cost, "选优 "+step); e != nil {
				return "", e
			}
			attempts++
			charged += cost
			a.update(M{"message": fmt.Sprintf("%s %d/%d · %s / %s", step, i+1, len(chosen), n.Label, n.Name), "charged": charged, "attempts": attempts})
			if n.Quality == nil {
				rows, _ := query(a.hist, "select ts,up,down,economy from tests where profile=? and node=? order by ts desc limit 100", n.Profile, n.Name)
				var past []Sample
				for _, r := range rows {
					past = append(past, Sample{r["ts"], r["up"], r["down"], r["economy"]})
				}
				slices.Reverse(past)
				n.Quality = analyze(past, metrics[n.Key])
			}
			c := engines[n.Profile]
			var row M
			e = c.put("Probe", n.Name)
			if e == nil && o.Role != "default" {
				path := "/"
				if o.Role == "ai" {
					path = "/cdn-cgi/trace"
				}
				var data string
				data, _, e = c.fetch(ctx, hosts[o.Role], path, false)
				if o.Role == "ai" && !strings.Contains(data, "ip=") {
					e = errors.New("站点不可用")
				}
			}
			if e == nil {
				row, e = a.measure(ctx, c, n.Name, x, true)
			}
			if step == "full" || e != nil {
				n.Samples = nil
			}
			if e != nil {
				if ctx.Err() != nil {
					return "", ctx.Err()
				}
				a.observe(n.Profile, n.Name, nil, false)
			} else {
				f := factor(n.Name)
				if f < 0 {
					f = 1
				}
				maps.Copy(row, M{"stage": step, "delay": n.Delay, "factor": f, "profile": n.Profile, "label": n.Label})
				n.Samples = append(n.Samples, row)
			}
			var rows []M
			ranked, rows = rank(all, o.Metric)
			a.update(M{"results": rows})
		}
	}
	if ctx.Err() != nil {
		return "", ctx.Err()
	}
	if len(ranked) == 0 {
		return "", errors.New("无可用候选，未修改线路")
	}
	if !o.Auto {
		return "比较完成，未修改当前线路", nil
	}
	best := ranked[0]
	if precise && best.Result["stage"] == "light" {
		return "", errors.New("精测未通过，取消应用")
	}
	if o.guard != nil {
		p, e := policy(a.health)
		if e != nil || !maps.Equal(p.Settings, o.guard) || num(best.Result["up_bps"]) < num(o.guard["minimum"])*1024 {
			return "", errors.New("巡检策略已变或候选未达标")
		}
	}
	a.update(M{"message": "应用并核验出口中"})
	return apply(ctx, old, rt.Groups.selectors(), best, o.Role)
}
