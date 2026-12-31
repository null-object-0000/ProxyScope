package main

import (
	"errors"
	"maps"
	"math"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strconv"
	"strings"

	"go.yaml.in/yaml/v3"
)

var stages = map[string]Size{"latency": {}, "quick": quick, "light": {128 << 10, 64 << 10, 2, 0}, "full": {Down: 4 * mib, Up: 4 * mib}, "repeat": {Down: 4 * mib, Up: 4 * mib}}

type Options struct {
	Role, Mode, Metric, Profile, Node string
	Limit                             int64
	Auto                              bool
	guard                             M
}

func (a *App) options(b M) (Options, error) {
	o := Options{Role: str(b["role"]), Mode: str(b["mode"]), Metric: str(b["metric"]), Profile: str(b["profile"]), Node: str(b["node"]), Auto: b["auto"] == true}
	budget, ok := b["budget"].(float64)
	if !ok || budget < .125 || budget > 16384 || hosts[o.Role] == "" || !slices.Contains([]string{"latency", "quick", "smart", "deep"}, o.Mode) || !slices.Contains([]string{"up", "down", "delay", "coding", "video", "game", "web", "file", "value"}, o.Metric) || o.Auto && o.Mode == "latency" || o.Profile == "" && o.Node != "" {
		return o, errors.New("选优参数无效")
	}
	p, e := policy(a.health)
	o.Limit = min(int64(budget*mib), p.remaining())
	return o, e
}

type Candidate struct {
	Key
	Label   string
	Config  M
	Delay   int
	Quality M
	Samples []M
	Result  M
}
type Pool struct {
	ID, Label string
	Nodes     []*Candidate
}

func (p Pool) names() []string {
	out := []string{}
	for _, n := range p.Nodes {
		out = append(out, n.Name)
	}
	return out
}

type groupConfig struct {
	Name, Type string
	Proxies    []string
}
type profileConfig struct {
	Proxies []M
	Groups  []groupConfig `yaml:"proxy-groups"`
	Rules   []string
}

func (doc profileConfig) candidates(role string) []M {
	groups := map[string]groupConfig{}
	for _, g := range doc.Groups {
		groups[g.Name] = g
	}
	name := ""
	for _, r := range doc.Rules {
		parts := strings.Split(r, ",")
		for i := range parts {
			parts[i] = strings.TrimSpace(parts[i])
		}
		if len(parts) < 2 {
			continue
		}
		if parts[0] == "MATCH" || parts[0] == "FINAL" {
			if role == "default" {
				name = parts[1]
			}
			break
		}
		if role != "default" && len(parts) >= 3 && matches(parts[0], parts[1], hosts[role]) {
			name = parts[2]
			break
		}
	}
	g := groups[name]
	if role == "default" && !slices.ContainsFunc(doc.Proxies, func(n M) bool { return slices.Contains(g.Proxies, str(n["name"])) }) {
		for _, child := range g.Proxies {
			if groups[child].Type == "select" {
				g = groups[child]
				break
			}
		}
	}
	if g.Type != "select" {
		return nil
	}
	var nodes []M
	seen := map[string]bool{}
	for _, n := range doc.Proxies {
		key, _ := n["name"].(string)
		_, dialer := n["dialer-proxy"]
		if !seen[key] && key != "Probe" && realRoute(key) && !dialer && !infoNode.MatchString(key) && slices.Contains(g.Proxies, key) {
			nodes = append(nodes, n)
			seen[key] = true
		}
	}
	return nodes
}
func (a *App) plan(o Options) []Pool {
	labels := profiles()
	var pools []Pool
	for _, pid := range slices.Sorted(maps.Keys(labels)) {
		if _, err := strconv.ParseInt(pid, 10, 64); err != nil || o.Profile != "" && o.Profile != pid {
			continue
		}
		pool := Pool{ID: pid, Label: labels[pid]}
		data, err := os.ReadFile(filepath.Join(appDir, "profiles", pid+".yaml"))
		var doc profileConfig
		if err == nil && yaml.Unmarshal(data, &doc) == nil {
			for _, node := range doc.candidates(o.Role) {
				name := str(node["name"])
				if o.Node == "" || name == o.Node {
					pool.Nodes = append(pool.Nodes, &Candidate{Key: Key{pid, name}, Label: pool.Label, Config: node})
				}
			}
			saved, _ := a.history(pid, "")
			history, _ := saved.(map[string]M)
			key := "up"
			if o.Metric == "video" || o.Metric == "down" {
				key = "down"
			}
			sort.SliceStable(pool.Nodes, func(i, j int) bool {
				return num(history[pool.Nodes[i].Name][key]) > num(history[pool.Nodes[j].Name][key])
			})
		}
		pools = append(pools, pool)
	}
	if o.Mode == "quick" {
		// Reserve a cheap first slot per subscription before adding historical favorites.
		first := slices.Clone(pools)
		for i, p := range first {
			first[i].Nodes = slices.Clone(p.Nodes)
			for j, n := range p.Nodes {
				if charge(n.Name, quick.total()) < charge(first[i].Nodes[0].Name, quick.total()) {
					first[i].Nodes[0], first[i].Nodes[j] = n, first[i].Nodes[0]
				}
			}
		}
		selected := pick(rounds(first), "quick", o.Limit, 0)
		for i, p := range pools {
			var nodes []*Candidate
			for _, n := range selected {
				if n.Profile == p.ID {
					nodes = append(nodes, n)
				}
			}
			for _, n := range p.Nodes[:min(len(p.Nodes), 12, 3*len(nodes))] {
				if !slices.Contains(nodes, n) {
					nodes = append(nodes, n)
				}
			}
			pools[i].Nodes = nodes
		}
	}
	return pools
}
func rounds(pools []Pool) []*Candidate {
	var order []*Candidate
	for i := 0; ; i++ {
		prev := len(order)
		for _, p := range pools {
			if i < len(p.Nodes) {
				order = append(order, p.Nodes[i])
			}
		}
		if len(order) == prev {
			return order
		}
	}
}
func pick(order []*Candidate, stage string, limit int64, maximum int) []*Candidate {
	var selected []*Candidate
	for _, n := range order {
		cost := charge(n.Name, stages[stage].total())
		if cost <= limit {
			selected = append(selected, n)
			limit -= cost
			if len(selected) == maximum {
				break
			}
		}
	}
	return selected
}
func firstRound(pools []Pool, o Options) (string, []*Candidate, int64) {
	stage := map[string]string{"latency": "latency", "smart": "light", "quick": "quick", "deep": "full"}[o.Mode]
	all := rounds(pools)
	var full int64
	for _, n := range all {
		full += min(math.MaxInt64-full, charge(n.Name, stages[stage].total()))
	}
	cap := o.Limit
	if stage == "light" && full > cap && cap >= 9*mib {
		cap = max(cap/2, cap-160*mib)
	}
	return stage, pick(all, stage, cap, 0), full
}
func refine(order []*Candidate, stage string, remaining int64) []*Candidate {
	cap, maximum := remaining, 5
	if stage == "full" {
		maximum = 15
		if cap >= 16*mib {
			cap = cap * 3 / 4
		}
	} else {
		order = slices.DeleteFunc(slices.Clone(order), func(n *Candidate) bool { return n.Result["stage"] != "full" })
	}
	selected := pick(order, stage, cap, maximum)
	if len(selected) == 0 {
		return pick(order, stage, remaining, 1)
	}
	return selected
}
func score(r M, metric string, q M) float64 {
	up, down, delay := num(r["up_bps"]), num(r["down_bps"]), num(r["delay"])
	switch metric {
	case "up":
		return up
	case "down":
		return down
	case "delay":
		return -delay
	}
	net, _ := q["network"].(M)
	reliability, stable := 1., 65.
	if net != nil {
		reliability = num(net["available"]) / 100
	}
	if q["stability"] != nil {
		stable = num(q["stability"])
	}
	raw := map[string]float64{"coding": up / (1 + delay/1000), "video": down, "game": 1e6 / (delay + 2*num(net["jitter"]) + 1), "web": 1e6 / (delay + num(r["connect_ms"]) + 1), "file": 2 * up * down / max(1, up+down), "value": (up + down) / max(.01, num(r["factor"]))}
	return raw[metric] * reliability * (.7 + .003*stable)
}
func rank(all []*Candidate, metric string) ([]*Candidate, []M) {
	order := []*Candidate{}
	for _, n := range all {
		if len(n.Samples) == 0 {
			continue
		}
		r := maps.Clone(n.Samples[len(n.Samples)-1])
		r["rounds"] = len(n.Samples)
		for _, k := range []string{"up_bps", "down_bps"} {
			var v []float64
			for _, s := range n.Samples {
				v = append(v, num(s[k]))
			}
			r[k] = median(v)
		}
		r["score"] = score(r, metric, n.Quality)
		n.Result = r
		order = append(order, n)
	}
	sort.SliceStable(order, func(i, j int) bool {
		x, y := order[i].Result, order[j].Result
		if (x["stage"] == "light") != (y["stage"] == "light") {
			return y["stage"] == "light"
		}
		return num(x["score"]) > num(y["score"])
	})
	rows := []M{}
	for _, n := range order {
		rows = append(rows, n.Result)
	}
	return order, rows
}
