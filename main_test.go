package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func newApp(t *testing.T, tools bool) *App {
	t.Helper()
	root := t.TempDir()
	prev := appDir
	appDir = root
	t.Cleanup(func() { appDir = prev })
	s, e := openStore(root, tools)
	if e != nil {
		t.Fatal(e)
	}
	t.Cleanup(s.close)
	return &App{Store: s, ctx: t.Context(), port: "9109", tools: tools, states: map[string]State{}}
}
func TestLocal(t *testing.T) {
	for _, bad := range []string{"other.example:9090", "127.0.0.1:0", "127.0.0.1:65536", "https://localhost:9090", "localhost:9090@other:9090"} {
		if _, e := local(bad); e == nil {
			t.Error(bad)
		}
	}
	for _, good := range []string{"http://localhost:9000/", "0.0.0.0:9000", "127.0.0.1:9000"} {
		if v, e := local(good); e != nil || v != "127.0.0.1:9000" {
			t.Error(good)
		}
	}
}
func TestDiscovery(t *testing.T) {
	var hits atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		if r.Header.Get("Authorization") != "Bearer test" {
			w.WriteHeader(401)
			return
		}
		fmt.Fprint(w, map[string]string{"/version": `{"version":"v1"}`, "/connections": `{"connections":[]}`, "/configs": `{"mixed-port":7890}`}[r.URL.Path])
	}))
	defer srv.Close()
	dir := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", dir)
	t.Setenv("XDG_DATA_HOME", dir)
	t.Setenv("APPDATA", dir)
	os.MkdirAll(filepath.Join(dir, "mihomo"), 0700)
	os.WriteFile(filepath.Join(dir, "mihomo/config.yaml"), []byte("external-controller: "+srv.URL+"\nsecret: test"), 0600)
	var found []Client
	for _, src := range candidates() {
		if src.Controller == srv.URL {
			found = append(found, src, src)
		}
		if strings.HasPrefix(src.Name, "Clash API") && src.Token != "" {
			t.Fatal("secret on guessed port")
		}
	}
	got := discover(found)
	if len(got) != 1 || got[0].Proxy != 7890 || hits.Load() != 3 {
		t.Fatalf("discovery count %d, requests %d", len(got), hits.Load())
	}
}
func TestNoControllerRedirect(t *testing.T) {
	var leaked atomic.Bool
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/target" {
			leaked.Store(true)
		}
		http.Redirect(w, r, "/target", 302)
	}))
	defer srv.Close()
	c := Client{Controller: srv.URL, Token: "test"}
	if c.get("/version", &M{}) == nil || leaked.Load() {
		t.Fatal("redirect followed")
	}
}
func TestPanel(t *testing.T) {
	for _, tools := range []bool{false, true} {
		a := newApp(t, tools)
		request := func(method, path, origin string) *httptest.ResponseRecorder {
			w := httptest.NewRecorder()
			r := httptest.NewRequest(method, "http://127.0.0.1:9109"+path, strings.NewReader("{}"))
			r.Header.Set("Origin", origin)
			a.ServeHTTP(w, r)
			return w
		}
		body := request("GET", "/", "").Body.String()
		if strings.Count(body, "<quality-panel ") != 1 || strings.Contains(body, `id="controls"`) != tools || strings.Contains(body, `id="nodes"`) != tools || strings.Contains(body, "<!--QUALITY_PANEL-->") {
			t.Fatal("shell mismatch")
		}
		for _, path := range []string{"/panel.js", "/console.js", "/quality.js", "/data"} {
			w := request("GET", path, "")
			if w.Code != 200 || w.Body.Len() == 0 {
				t.Error(path, w.Code)
			}
		}
		if request("POST", "/policy", "http://other").Code != 403 || request("POST", "/policy", "").Code != 403 {
			t.Error("origin check")
		}
		if !tools && request("POST", "/policy", "http://127.0.0.1:9109").Code != 404 {
			t.Error("read-only policy")
		}
		if tools && request("GET", "/api/speed/batch/stream", "").Code != 403 {
			t.Error("batch header")
		}
		w := httptest.NewRecorder()
		a.ServeHTTP(w, httptest.NewRequest("GET", "http://other:9109/data", nil))
		if w.Code != 403 {
			t.Fatal("host check")
		}
	}
}
func TestCounters(t *testing.T) {
	raw := Connections{}
	prev := Counters{}
	for i := 0; i < 3; i++ {
		r := Connection{ID: str(i), Chains: []string{"node"}, Upload: 200, Download: 60}
		if i == 2 {
			r.Metadata.Host = speedHost
		}
		raw.Connections = append(raw.Connections, r)
		prev[[2]string{str(i), "node"}] = Pair{100, 0}
	}
	_, live, _ := raw.sample(prev, 2, false)
	if live["node"] != (Pair{100, 60}) {
		t.Fatal(live)
	}
	for _, dt := range []float64{0, 10} {
		if _, v, _ := raw.sample(prev, dt, false); len(v) > 0 {
			t.Error(v)
		}
	}
}
func TestHistoryAndMetrics(t *testing.T) {
	a := newApp(t, true)
	now := time.Now().Unix()
	for _, pid := range []string{"client/A", "client/B", "42"} {
		for i := 0; i < 101; i++ {
			if e := a.record(Client{Profile: pid}, M{"node": "same", "up_bps": 200, "down_bps": 300, "economy": 1}); e != nil {
				t.Fatal(e)
			}
		}
		if e := a.save(pid, Rates{"same": {100, 200}}, now, true, pid == "42"); e != nil {
			t.Fatal(e)
		}
		if e := a.save(pid, Rates{"same": {10, 300}}, now, false, pid == "42"); e != nil {
			t.Fatal(e)
		}
	}
	a.observe("42", "same", 100, true)
	a.observe("42", "same", 200, true)
	a.observe("42", "same", nil, false)
	snap, e := a.snapshot(false)
	if e != nil {
		t.Fatal(e)
	}
	nodes := snap["nodes"].([]*Node)
	if len(nodes) != 3 {
		t.Fatal(len(nodes))
	}
	for _, n := range nodes {
		if len(n.Tests) != 100 || n.Activity[0][1] != 100 || n.Activity[0][2] != 300 || num(n.Quality["stability"]) != 100 {
			t.Error(n.Profile)
		}
		if n.Profile == "42" {
			net := n.Quality["network"].(M)
			if num(net["available"]) != 66.7 || num(net["jitter"]) != 50 {
				t.Error(net)
			}
		}
	}
}
func TestHistoryIndependentDirections(t *testing.T) {
	a := newApp(t, true)
	_, err := a.hist.Exec(`insert into tests(profile,node,ts,up,down,economy) values
    (42,'a',1,10,20,0), (42,'a',2,30,null,1), (42,'a',3,null,40,2),
    (42,'a',3,null,50,2), (43,'a',4,12,99,0)`)
	if err != nil {
		t.Fatal(err)
	}
	data, err := a.history("42", "")
	if err != nil {
		t.Fatal(err)
	}
	row := data.(map[string]M)["a"]
	for key, want := range map[string]float64{"up": 30, "down": 50, "up_ts": 2, "down_ts": 3, "up_sample": 1, "down_sample": 2, "ts": 3} {
		if num(row[key]) != want {
			t.Errorf("%s = %v, want %v", key, row[key], want)
		}
	}
}

func TestLegacyDB(t *testing.T) {
	root := t.TempDir()
	os.MkdirAll(filepath.Join(root, "flclashctl"), 0700)
	d, e := sql.Open("sqlite", filepath.Join(root, "flclashctl/history.sqlite3"))
	if e != nil {
		t.Fatal(e)
	}
	if _, e = d.Exec("create table tests(profile integer,node text,ts real,up real,down real,ms real);insert into tests values(1,'n',1,2,3,4)"); e != nil {
		t.Fatal(e)
	}
	d.Close()
	s, e := openStore(root, true)
	if e != nil {
		t.Fatal(e)
	}
	defer s.close()
	rows, e := s.history("1", "n")
	if e != nil || len(rows.([]M)) != 1 || num(rows.([]M)[0]["up"]) != 2 {
		t.Fatal(rows, e)
	}
}
func TestBudget(t *testing.T) {
	for n, want := range map[string]float64{"Node丨3x HK": 3, "Node[倍率:0.6]": 1, "倍率：2": 2, "未知": 1, "2.5×": 2.5, "3x 5x": 5} {
		if charge(n, quick.total()) != int64(want*768*1024) {
			t.Error(n)
		}
	}
	root := t.TempDir()
	s, e := openStore(root, false)
	if e != nil {
		t.Fatal(e)
	}
	defer s.close()
	other, e := openStore(root, false)
	if e != nil {
		t.Fatal(e)
	}
	defer other.close()
	for _, b := range []M{{"failover": 1.0}, {"role": "?"}, {"interval": 0.0}, {"consecutive": 1.0}, {"day": 2.5}} {
		if s.configure(b) == nil {
			t.Error(b)
		}
	}
	if e = s.configure(M{"day": 10.0, "month": 2.0, "enabled": true}); e != nil {
		t.Fatal(e)
	}
	var wg sync.WaitGroup
	var ok atomic.Int32
	for i := range 8 {
		wg.Go(func() {
			db := []*Store{s, other}[i%2]
			if e := db.reserve(mib, "test"); e == nil {
				ok.Add(1)
			} else if !errors.Is(e, errBudget) {
				t.Error(e)
			}
		})
	}
	wg.Wait()
	p, e := s.status()
	if ok.Load() != 2 || e != nil || p.remaining() != 0 || p.Settings["enabled"] != true {
		t.Fatal(ok.Load(), p, e)
	}
}
func TestComparePlan(t *testing.T) {
	var pools []Pool
	for i := range 3 {
		p := Pool{ID: str(i)}
		for j := range 30 {
			p.Nodes = append(p.Nodes, &Candidate{Key: Key{p.ID, fmt.Sprintf("node %d %dx", j, 1+j%3)}})
		}
		pools = append(pools, p)
	}
	for _, mode := range []string{"quick", "deep", "smart"} {
		for i := 1; i < 120; i++ {
			o := Options{Mode: mode, Limit: int64(i * mib)}
			stage, selected, _ := firstRound(pools, o)
			var used int64
			for _, n := range selected {
				used += charge(n.Name, stages[stage].total())
			}
			if used > o.Limit {
				t.Fatal(mode, i)
			}
		}
	}
	all := rounds(pools)
	for _, n := range all {
		n.Samples = []M{{"stage": "full", "up_bps": 100, "down_bps": 200}, {"stage": "repeat", "up_bps": 200, "down_bps": 400}}
	}
	ranked, rows := rank(all, "up")
	if num(rows[0]["up_bps"]) != 150 || len(refine(ranked, "full", 500*mib)) != 15 {
		t.Fatal("rank")
	}
	for _, n := range ranked {
		n.Result["stage"] = "full"
	}
	if len(refine(ranked, "repeat", 500*mib)) != 5 {
		t.Fatal("repeat cap")
	}
}
func TestSelectorRollback(t *testing.T) {
	var mu sync.Mutex
	chosen := map[string]string{"a": "old", "b": "old"}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		if r.Method == "GET" {
			p := Proxies{}
			for k, n := range chosen {
				p[k] = Proxy{Type: "Selector", Now: n, All: []string{"old", "new"}}
			}
			respond(w, 200, M{"proxies": p})
			return
		}
		if r.URL.Path == "/proxies/b" {
			http.Error(w, "failed", 500)
			return
		}
		var b M
		json.NewDecoder(r.Body).Decode(&b)
		chosen["a"] = str(b["name"])
		w.WriteHeader(204)
	}))
	defer srv.Close()
	c := Client{Controller: srv.URL}
	if _, e := c.change(M{"groups": []any{"a", "b"}, "node": "new"}); e == nil {
		t.Fatal("expected failure")
	}
	mu.Lock()
	defer mu.Unlock()
	if chosen["a"] != "old" {
		t.Fatal("rollback failed")
	}
}
func TestProfileCandidates(t *testing.T) {
	a := newApp(t, true)
	d, e := sql.Open("sqlite", filepath.Join(appDir, "database.sqlite"))
	if e != nil {
		t.Fatal(e)
	}
	_, e = d.Exec("create table profiles(id integer,label text);insert into profiles values(42,'Test')")
	if e != nil {
		t.Fatal(e)
	}
	d.Close()
	os.MkdirAll(filepath.Join(appDir, "profiles"), 0700)
	os.WriteFile(filepath.Join(appDir, "profiles", "42.yaml"), []byte(`proxies: [{name: n}, {name: chained, dialer-proxy: n}]
proxy-groups: [{name: G, type: select, proxies: [n,chained]}]
rules: ['DOMAIN-SUFFIX,chatgpt.com,G','MATCH,DIRECT']`), 0600)
	got, e := a.bestRequest("/inventory", M{"role": "ai"})
	b, _ := json.Marshal(got)
	if e != nil || !bytes.Contains(b, []byte(`"nodes":["n"]`)) {
		t.Fatal(string(b), e)
	}
	if _, e = a.options(M{"role": "ai", "mode": "latency", "metric": "up", "budget": 2.0, "auto": true}); e == nil {
		t.Error("auto latency")
	}
	ctx := a.newJob()
	a.stop()
	if ctx.Err() != context.Canceled {
		t.Fatal("cancel")
	}
}

func TestToolsHandler(t *testing.T) {
	a := newApp(t, true)
	t.Setenv("FLCLASH_API", "")
	t.Setenv("FLCLASH_SECRET", "")
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer fake" {
			http.Error(w, "denied", 401)
			return
		}
		switch r.URL.Path {
		case "/proxies":
			respond(w, 200, M{"proxies": Proxies{"AI": {Type: "Selector", All: []string{"n"}, Now: "n"}, probeGroup: {Type: "Selector", All: []string{"n"}, Now: "n"}, "n": {Type: "Socks5"}}})
		case "/configs":
			respond(w, 200, M{"mode": "rule"})
		case "/rules":
			respond(w, 200, M{"rules": []Rule{{Type: "Domain", Payload: speedHost, Proxy: probeGroup}, {Type: "DomainSuffix", Payload: "chatgpt.com", Proxy: "AI"}}})
		case "/connections":
			respond(w, 200, M{"connections": []Connection{{ID: "ID", Chains: []string{"n", "AI"}}}})
		case "/proxies/n/delay":
			respond(w, 200, M{"delay": 42})
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()
	patch, _ := json.Marshal(M{"currentProfileId": 1, "patchClashConfig": M{"external-controller": srv.URL, "secret": "fake"}})
	config, _ := json.Marshal(M{"flutter.config": string(patch)})
	if e := os.WriteFile(filepath.Join(appDir, "shared_preferences.json"), config, 0600); e != nil {
		t.Fatal(e)
	}
	for path, check := range map[string]string{"status": `"ready":true`, "proxies": `"ai":"AI"`, "connections": `"active":1`, "history": `"data":{}`, "quality": `"nodes":[]`, "proxies/delay": `"available":1`} {
		method := "GET"
		if path == "proxies/delay" {
			method = "POST"
		}
		req := httptest.NewRequest(method, "http://localhost:9109/api/"+path, strings.NewReader(`{"group":"AI"}`))
		req.Header.Set("Origin", "http://localhost:9109")
		w := httptest.NewRecorder()
		a.ServeHTTP(w, req)
		if w.Code != 200 || !strings.Contains(w.Body.String(), check) || strings.Contains(w.Body.String(), "fake") {
			t.Error(path, w.Code, w.Body.String())
		}
	}
}
