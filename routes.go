package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"maps"
	"net/http"
	"net/url"
	"regexp"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

type Proxy struct {
	Type, Now string
	All       []string
	History   []struct{ Delay int }
}
type Proxies map[string]Proxy
type Rule struct {
	Type, Payload, Proxy string
	Extra                struct{ Disabled bool }
}
type Routing struct {
	Groups Proxies
	Rules  []Rule
	Mode   string
}

var infoNode = regexp.MustCompile("(?i)剩余流量|套餐到期|距离下次重置|官网|过滤掉|过期时间|重置剩余|到期时间|Traffic|Expire")

func escape(n string) string { return url.PathEscape(n) }
func (p Proxy) group() bool {
	return slices.Contains([]string{"Selector", "URLTest", "Fallback", "LoadBalance", "Relay"}, p.Type)
}
func (p Proxy) delay() any {
	if len(p.History) == 0 {
		return nil
	}
	return p.History[len(p.History)-1].Delay
}
func (p Proxies) real(n string) bool {
	x, ok := p[n]
	return ok && realRoute(n) && !infoNode.MatchString(n) && !x.group() && !slices.Contains([]string{"Direct", "Pass", "Reject", "RejectDrop", "Compatible"}, x.Type)
}
func (p Proxies) chain(n string) []string {
	out := []string{}
	for n != "" && !slices.Contains(out, n) {
		out = append(out, n)
		if !p[n].group() {
			break
		}
		n = p[n].Now
	}
	return out
}
func (p Proxies) leaf(n string) string {
	path := p.chain(n)
	if len(path) == 0 {
		return ""
	}
	return path[len(path)-1]
}
func (p Proxies) selectors() map[string]string {
	m := map[string]string{}
	for n, g := range p {
		if g.Type == "Selector" && g.Now != "" {
			m[n] = g.Now
		}
	}
	return m
}
func (c Client) proxies() (Proxies, error) {
	var res struct{ Proxies Proxies }
	e := c.get("/proxies", &res)
	return res.Proxies, e
}
func (c Client) routing() (Routing, error) {
	var rt Routing
	var e error
	if rt.Groups, e = c.proxies(); e != nil {
		return rt, e
	}
	var rules struct{ Rules []Rule }
	if e = c.get("/rules", &rules); e != nil {
		return rt, e
	}
	rt.Rules = rules.Rules
	var cfg struct{ Mode string }
	e = c.get("/configs", &cfg)
	rt.Mode = strings.ToLower(cfg.Mode)
	return rt, e
}
func matches(kind, val, host string) bool {
	val = strings.Trim(strings.ToLower(val), ".")
	if val == "" {
		return false
	}
	switch strings.ReplaceAll(strings.ToLower(kind), "-", "") {
	case "domain":
		return host == val
	case "domainsuffix":
		return host == val || strings.HasSuffix(host, "."+val)
	case "domainkeyword":
		return strings.Contains(host, val)
	}
	return false
}
func (rt Routing) scopes(host string) map[string]string {
	def, ai := "", ""
	for _, r := range rt.Rules {
		if r.Extra.Disabled {
			continue
		}
		if r.Type == "Match" {
			def = r.Proxy
			break
		}
		if ai == "" && matches(r.Type, r.Payload, host) {
			ai = r.Proxy
		}
	}
	child := rt.Groups[def].Now
	fallback := def
	if child != ai && rt.Groups[child].Type == "Selector" {
		def = child
	}
	return map[string]string{"default": def, "ai": ai, "catchAll": fallback}
}
func (rt Routing) target(role string) string {
	s := rt.scopes(hosts[role])
	if role == "default" {
		return s["default"]
	}
	if s["ai"] == s["default"] || s["ai"] == s["catchAll"] {
		return ""
	}
	return s["ai"]
}
func (rt Routing) ready() bool {
	return rt.Mode == "rule" && rt.Groups[probeGroup].Type == "Selector" && rt.scopes(speedHost)["ai"] == probeGroup
}
func (a *App) groupInfo(c Client, status bool) (M, error) {
	rt, e := c.routing()
	if e != nil {
		return nil, e
	}
	p := rt.Groups
	if status {
		g := p[probeGroup]
		labels := profiles()
		a.mu.Lock()
		running := a.batch != nil
		a.mu.Unlock()
		return M{"profile": M{"id": c.Profile, "label": labels[c.Profile]}, "profile_count": len(labels), "proxy_port": c.Proxy, "external_controller": M{"base": "http://" + c.Controller, "auth_configured": c.Token != "", "reachable": true}, "speedtest_probe": M{"ready": rt.ready(), "group": probeGroup, "exists": g.Type == "Selector", "rule_matched": rt.scopes(speedHost)["ai"] == probeGroup, "now": g.Now, "members_count": len(g.All)}, "economy": true, "batch_running": running}, nil
	}
	scopes := rt.scopes(hosts["ai"])
	groups := []M{}
	names := slices.Sorted(maps.Keys(p))
	priority := func(n string) int {
		switch n {
		case scopes["default"]:
			return 0
		case scopes["ai"]:
			return 1
		case "GLOBAL":
			return 3
		}
		return 2
	}
	sort.SliceStable(names, func(i, j int) bool { return priority(names[i]) < priority(names[j]) })
	for _, name := range names {
		g := p[name]
		if !g.group() {
			continue
		}
		leaf := p.leaf(name)
		nodes := []M{}
		count := 0
		for _, n := range g.All {
			real := p.real(n)
			if real {
				count++
			}
			member := M{"name": n, "type": p[n].Type, "delay": p[n].delay(), "is_real": real}
			if f := factor(n); f >= 0 {
				member["factor"] = f
			}
			nodes = append(nodes, member)
		}
		groups = append(groups, M{"name": name, "type": g.Type, "now": g.Now, "leaf": leaf, "leaf_delay": p[leaf].delay(), "chain": p.chain(name), "nodes": nodes, "real_count": count, "total_count": len(nodes)})
	}
	return M{"groups": groups, "scopes": scopes, "profile": c.Profile, "mode": rt.Mode}, nil
}
func (c Client) put(group, node string) error {
	if group == "" || group == "." || group == ".." {
		return errors.New("无效策略组")
	}
	return c.call(context.Background(), "PUT", "/proxies/"+escape(group), M{"name": node}, nil)
}
func (c Client) same() bool {
	if !c.Fl {
		return true
	}
	now, e := flClient()
	return e == nil && now.Profile == c.Profile && now.Controller == c.Controller
}
func (c Client) change(b M) (M, error) {
	names := []string{str(b["group"])}
	if list, ok := b["groups"].([]any); ok {
		names = nil
		for _, n := range list {
			if !slices.Contains(names, str(n)) {
				names = append(names, str(n))
			}
		}
	}
	node, _ := b["node"].(string)
	expected, _ := b["expected"].(M)
	if len(names) < 1 || len(names) > 3 || node == "" {
		return nil, errors.New("无效选择")
	}
	if id := str(b["profile"]); id != "" && id != c.Profile {
		return nil, errors.New("订阅已变化")
	}
	before, e := c.proxies()
	if e != nil {
		return nil, e
	}
	plan := maps.Clone(before)
	for _, n := range names {
		g := before[n]
		old, check := expected[n]
		if g.Type != "Selector" || g.Now == "" || !slices.Contains(g.All, node) || check && old != g.Now {
			return nil, errors.New("策略组已变化或节点无效")
		}
		g.Now = node
		plan[n] = g
	}
	for _, n := range names {
		if slices.Contains(plan.chain(n), plan[plan.leaf(n)].Now) {
			return nil, errors.New("策略组循环引用")
		}
	}
	changed, related := []string{}, []string{}
	for _, n := range names {
		if before[n].Now == node {
			continue
		}
		if !c.same() {
			e = errors.New("订阅已变化")
			break
		}
		changed = append(changed, n)
		if e = c.put(n, node); e != nil {
			break
		}
	}
	var after Proxies
	if e == nil {
		after, e = c.proxies()
		for _, n := range names {
			if after[n].Now != node {
				e = errors.New("切换回读失败")
			}
		}
	}
	if e != nil {
		for _, n := range changed {
			if err := c.restore(n, node, before[n].Now); err != nil {
				return nil, err
			}
		}
		return nil, e
	}
	for n, g := range after {
		if g.group() && n != probeGroup && !slices.Contains(names, n) && before.leaf(n) != after.leaf(n) {
			related = append(related, n)
		}
	}
	return M{"ok": true, "now": node, "group": names[0], "groups": names, "changed": changed, "related": related, "leaf": after.leaf(names[0])}, nil
}

var errRestore = errors.New("无法确认恢复状态")

func (c Client) restore(group, temporary, old string) error {
	p, e := c.proxies()
	if e == nil && c.same() {
		if p[group].Now == old {
			return nil
		}
		if p[group].Now == temporary && c.put(group, old) == nil {
			p, e = c.proxies()
			if e == nil && p[group].Now == old {
				return nil
			}
		}
	}
	return fmt.Errorf("%w，请核对策略组 %s", errRestore, group)
}
func (c Client) delays(ctx context.Context, names []string, timeout int) map[string]int {
	result := map[string]int{}
	var mu sync.Mutex
	var wg sync.WaitGroup
	sem := make(chan struct{}, 10)
	for _, n := range names {
		if ctx.Err() != nil {
			break
		}
		sem <- struct{}{}
		wg.Go(func() {
			defer func() { <-sem }()
			var v struct{ Delay int }
			path := fmt.Sprintf("/proxies/%s/delay?url=https%%3A%%2F%%2Fwww.gstatic.com%%2Fgenerate_204&timeout=%d", escape(n), timeout)
			if c.call(ctx, "GET", path, nil, &v) == nil && v.Delay > 0 {
				mu.Lock()
				result[n] = v.Delay
				mu.Unlock()
			}
		})
	}
	wg.Wait()
	return result
}
func (a *App) delayGroup(ctx context.Context, c Client, b M) (M, error) {
	p, e := c.proxies()
	if e != nil {
		return nil, e
	}
	g := str(b["group"])
	var names []string
	for _, n := range p[g].All {
		if p.real(n) {
			names = append(names, n)
		}
	}
	timeout := int(num(b["timeout"]))
	if timeout < 1 || timeout > 10000 {
		timeout = 4000
	}
	d := c.delays(ctx, names, timeout)
	values := M{}
	if c.same() && ctx.Err() == nil {
		for _, n := range names {
			x, ok := d[n]
			values[n] = nil
			if ok {
				values[n] = x
			}
			a.observe(c.Profile, n, values[n], ok)
		}
	}
	return M{"ok": true, "group": g, "total": len(names), "available": len(d), "delays": values}, nil
}
func send(w http.ResponseWriter, event string, data any) bool {
	w.Header().Set("Content-Type", "text/event-stream")
	b, e := json.Marshal(data)
	if e != nil {
		return false
	}
	_, e = fmt.Fprintf(w, "event: %s\ndata: %s\n\n", event, b)
	if f, ok := w.(http.Flusher); ok {
		f.Flush()
	}
	return e == nil
}
func (a *App) sampleTraffic() {
	for a.ctx.Err() == nil {
		if c, e := flClient(); e == nil {
			if r, e := c.request(a.ctx, "GET", "/traffic", nil, 2*time.Minute); e == nil {
				dec := json.NewDecoder(r.Body)
				for {
					var tick M
					if dec.Decode(&tick) != nil || tick == nil {
						break
					}
					tick["ts"] = float64(time.Now().UnixMilli()) / 1000
					a.mu.Lock()
					a.ticks = append(a.ticks, tick)
					if len(a.ticks) > 60 {
						a.ticks = a.ticks[1:]
					}
					a.mu.Unlock()
				}
				r.Body.Close()
			}
		}
		pause(a.ctx, 2*time.Second)
	}
}
func (a *App) traffic(w http.ResponseWriter, r *http.Request) {
	last := float64(0)
	start := time.Now()
	for r.Context().Err() == nil {
		a.mu.Lock()
		pending := slices.Clone(a.ticks)
		a.mu.Unlock()
		for _, tick := range pending {
			ts := num(tick["ts"])
			if ts > max(last, float64(time.Now().Unix()-60)) {
				if !send(w, "traffic", tick) {
					return
				}
				last = ts
				start = time.Now()
			}
		}
		if time.Since(start) > 5*time.Second {
			send(w, "error", M{"error": "无法读取实时流量"})
			return
		}
		pause(r.Context(), 300*time.Millisecond)
	}
}
