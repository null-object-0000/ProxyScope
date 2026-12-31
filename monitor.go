package main

import (
	"context"
	"maps"
	"math"
	"slices"
	"strings"
	"time"
)

type Connection struct {
	ID, Rule, RulePayload, Start string
	Chains                       []string
	Upload, Download             float64
	Metadata                     struct {
		Host, SniffHost, DestinationIP, Network, Process string
		SourcePort, DestinationPort                      any
	}
}
type Connections struct {
	Connections                []Connection
	UploadTotal, DownloadTotal int64
}
type Pair [2]float64
type Rates map[string]Pair
type Counters map[[2]string]Pair
type State struct {
	Profile string `json:"profile"`
	Online  bool   `json:"online"`
	Live    Rates  `json:"live"`
	TS      int64  `json:"ts"`
}

func realRoute(n string) bool {
	return n != "" && !slices.Contains([]string{"DIRECT", "REJECT", "PASS", "COMPATIBLE", "REJECT-DROP"}, n)
}
func (raw Connections) sample(prev Counters, dt float64, details bool) (Counters, Rates, M) {
	cur := Counters{}
	totals := Rates{}
	items := []M{}
	for _, r := range raw.Connections {
		m := r.Metadata
		host := m.Host
		if host == "" {
			host = m.SniffHost
		}
		if host == "" {
			host = m.DestinationIP
		}
		node := ""
		if len(r.Chains) > 0 {
			node = r.Chains[0]
		}
		key := [2]string{r.ID, node}
		cur[key] = Pair{r.Upload, r.Download}
		var up, down float64
		if old, ok := prev[key]; ok && dt > 0 {
			up = max(0, (r.Upload-old[0])/dt)
			down = max(0, (r.Download-old[1])/dt)
		}
		if dt >= .5 && dt <= 4 && realRoute(node) && !strings.EqualFold(strings.TrimSuffix(host, "."), speedHost) && !slices.Contains(r.Chains, probeGroup) && up+down > 0 {
			v := totals[node]
			totals[node] = Pair{v[0] + up, v[1] + down}
		}
		if details {
			if r.Chains == nil {
				r.Chains = []string{}
			}
			items = append(items, M{"id": r.ID, "host": host, "port": str(m.DestinationPort), "network": m.Network, "source_port": str(m.SourcePort), "process": m.Process, "chains": r.Chains, "node": node, "rule": r.Rule, "rule_payload": r.RulePayload, "upload": r.Upload, "download": r.Download, "up_rate": up, "down_rate": down, "start": r.Start})
		}
	}
	return cur, totals, M{"active": len(items), "upload_total": raw.UploadTotal, "download_total": raw.DownloadTotal, "connections": items}
}
func (s *Store) save(pid string, values Rates, stamp int64, prune, peaks bool) error {
	tx, e := s.db.Begin()
	if e != nil {
		return e
	}
	defer tx.Rollback()
	if prune {
		if _, e = tx.Exec("delete from activity where minute<?", stamp/60-7*1440); e != nil {
			return e
		}
	}
	for n, v := range values {
		_, e = tx.Exec(`insert into activity values(?,?,?,?,?) on conflict(profile,node,minute) do update set up=max(up,excluded.up), down=max(down,excluded.down)`, pid, n, stamp/60, v[0], v[1])
		if e != nil {
			return e
		}
		if peaks {
			_, e = s.hist.Exec(`insert into peaks values(?,?,?,?,?,?) on conflict(profile,node) do update set
 tu=case when excluded.pu>pu then excluded.tu else tu end,td=case when excluded.pd>pd then excluded.td else td end,pu=max(pu,excluded.pu),pd=max(pd,excluded.pd)`, pid, n, v[0], v[1], stamp, stamp)
			if e != nil {
				return e
			}
		}
	}
	return tx.Commit()
}
func pause(ctx context.Context, d time.Duration) bool {
	select {
	case <-ctx.Done():
		return false
	case <-time.After(d):
		return true
	}
}
func (a *App) monitor(ctx context.Context, src Client) {
	var prev Counters
	var last time.Time
	var pid string
	for ctx.Err() == nil {
		c, e := src.resolve()
		var raw Connections
		if e == nil {
			e = c.call(ctx, "GET", "/connections", nil, &raw)
		}
		now := time.Now()
		state := State{Profile: pid, Live: Rates{}, TS: now.Unix()}
		if e == nil {
			if pid != c.Profile {
				prev = nil
			}
			pid = c.Profile
			prev, state.Live, _ = raw.sample(prev, now.Sub(last).Seconds(), false)
			e = a.save(pid, state.Live, now.Unix(), last.Unix()/60 != now.Unix()/60, a.tools && src.Fl)
			last = now
			state.Profile = pid
		}
		state.Online = e == nil
		delay := 2 * time.Second
		if e != nil {
			prev = nil
			delay = 10 * time.Second
		}
		a.mu.Lock()
		a.states[src.Name] = state
		a.mu.Unlock()
		pause(ctx, delay)
	}
}

type Node struct {
	Profile  string       `json:"profile"`
	Name     string       `json:"name"`
	Label    string       `json:"label"`
	Tests    []Sample     `json:"tests"`
	Activity [][3]float64 `json:"activity"`
	Live     *Pair        `json:"live,omitempty"`
	Quality  M            `json:"quality"`
}

func (a *App) snapshot(onlyTests bool) (M, error) {
	a.mu.Lock()
	states := maps.Clone(a.states)
	a.mu.Unlock()
	labels := map[string]string{}
	if a.hist != nil {
		labels = profiles()
	}
	index := map[Key]*Node{}
	nodes := []*Node{}
	node := func(k Key) *Node {
		if index[k] == nil {
			if strings.HasPrefix(k.Profile, "client/") {
				labels[k.Profile] = strings.TrimPrefix(k.Profile, "client/")
			}
			label := labels[k.Profile]
			if label == "" {
				label = k.Profile
			}
			n := &Node{Profile: k.Profile, Name: k.Name, Label: label, Tests: []Sample{}, Activity: [][3]float64{}}
			nodes = append(nodes, n)
			index[k] = n
		}
		return index[k]
	}
	for _, table := range []string{"tests", "probes"} {
		db := a.db
		col := "1 as economy"
		if table == "tests" {
			if a.hist == nil {
				continue
			}
			db = a.hist
			col = "coalesce(economy,0) as economy"
		}
		if onlyTests && table == "probes" {
			continue
		}
		q := "select profile,node,ts,up,down," + col + " from (select *,row_number() over(partition by profile,node order by ts desc,rowid desc) as rn from " + table + ") where rn<=100 order by ts,rn desc"
		if onlyTests {
			q = "select profile,node,ts,up,down," + col + " from tests where ts>=unixepoch()-691200 order by ts"
		}
		rows, e := query(db, q)
		if e != nil {
			return nil, e
		}
		for _, r := range rows {
			n := node(Key{str(r["profile"]), str(r["node"])})
			n.Tests = append(n.Tests, Sample{r["ts"], r["up"], r["down"], r["economy"]})
		}
	}
	if onlyTests {
		return M{"nodes": nodes}, nil
	}
	rows, e := query(a.db, "select * from activity where minute>=? order by minute", time.Now().Unix()/60-60)
	if e != nil {
		return nil, e
	}
	for _, r := range rows {
		n := node(Key{str(r["profile"]), str(r["node"])})
		n.Activity = append(n.Activity, [3]float64{num(r["minute"]) * 60, math.Round(num(r["up"])), math.Round(num(r["down"]))})
	}
	for _, s := range states {
		for n, v := range s.Live {
			node(Key{s.Profile, n}).Live = &v
		}
	}
	metrics, e := a.metrics()
	if e != nil {
		return nil, e
	}
	if a.hist != nil {
		for k := range metrics {
			if !strings.HasPrefix(k.Profile, "client/") {
				node(k)
			}
		}
	}
	for k, n := range index {
		n.Quality = analyze(n.Tests, metrics[k])
	}
	health, e := a.status()
	return M{"profiles": labels, "nodes": nodes, "status": states, "health": health}, e
}
