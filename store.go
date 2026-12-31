package main

import (
	"database/sql"
	"errors"
	"fmt"
	"math"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

const mib = 1 << 20
const schema = `
CREATE TABLE IF NOT EXISTS activity(profile TEXT,node TEXT,minute INTEGER,up REAL,down REAL,PRIMARY KEY(profile,node,minute));
CREATE INDEX IF NOT EXISTS recent ON activity(minute);
CREATE TABLE IF NOT EXISTS probes(profile TEXT,node TEXT,ts INTEGER,up REAL,down REAL);
CREATE INDEX IF NOT EXISTS probe_lookup ON probes(profile,node,ts DESC);`
const healthSchema = `
CREATE TABLE IF NOT EXISTS policy(k TEXT PRIMARY KEY,v);
CREATE TABLE IF NOT EXISTS ledger(ts INTEGER,bytes INTEGER,kind TEXT);
CREATE INDEX IF NOT EXISTS ledger_ts ON ledger(ts);
CREATE TABLE IF NOT EXISTS observations(ts INTEGER,p TEXT,n TEXT,delay REAL,ok INTEGER);
CREATE INDEX IF NOT EXISTS metric_ts ON observations(ts);
CREATE TABLE IF NOT EXISTS events(ts INTEGER,message TEXT);`
const historySchema = `
CREATE TABLE IF NOT EXISTS tests(profile INTEGER,node TEXT,ts REAL,up REAL,down REAL,ms REAL,payload INTEGER,economy INTEGER);
CREATE INDEX IF NOT EXISTS lookup ON tests(profile,node,ts DESC);
CREATE TABLE IF NOT EXISTS peaks(profile INTEGER,node TEXT,pu REAL,pd REAL,tu REAL,td REAL,PRIMARY KEY(profile,node));`

type Store struct{ db, health, hist *sql.DB }

func (s *Store) close() {
	for _, d := range []*sql.DB{s.db, s.health, s.hist} {
		if d != nil {
			d.Close()
		}
	}
}
func openStore(root string, fl bool) (*Store, error) {
	s := &Store{}
	create := func(path, schema string) (*sql.DB, error) {
		if e := os.MkdirAll(filepath.Dir(path), 0700); e != nil {
			return nil, e
		}
		d, e := sql.Open("sqlite", path+"?_pragma=busy_timeout(10000)&_txlock=immediate")
		if e != nil {
			return nil, e
		}
		d.SetMaxOpenConns(1)
		_, e = d.Exec(schema)
		return d, e
	}
	var e error
	s.db, e = create(filepath.Join(root, "proxyscope/samples.sqlite"), schema)
	if e == nil {
		s.health, e = create(filepath.Join(root, "proxyscope/health.sqlite"), healthSchema)
	}
	if e == nil && fl {
		s.hist, e = create(filepath.Join(root, "flclashctl/history.sqlite3"), historySchema)
		for _, col := range []string{"payload", "economy"} {
			if e != nil {
				break
			}
			var n int
			e = s.hist.QueryRow("SELECT count(*) FROM pragma_table_info('tests') WHERE name=?", col).Scan(&n)
			if e == nil && n == 0 {
				_, e = s.hist.Exec("ALTER TABLE tests ADD COLUMN " + col + " INTEGER")
			}
		}
	}
	if e != nil {
		s.close()
		return nil, e
	}
	return s, nil
}

type queryer interface {
	Query(string, ...any) (*sql.Rows, error)
}

func query(db queryer, q string, args ...any) ([]M, error) {
	rows, e := db.Query(q, args...)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	cols, e := rows.Columns()
	if e != nil {
		return nil, e
	}
	out := []M{}
	v := make([]any, len(cols))
	ptr := make([]any, len(cols))
	for i := range v {
		ptr[i] = &v[i]
	}
	for rows.Next() {
		if e = rows.Scan(ptr...); e != nil {
			return nil, e
		}
		r := M{}
		for i, k := range cols {
			r[k] = v[i]
		}
		out = append(out, r)
	}
	return out, rows.Err()
}
func profiles() map[string]string {
	labels := map[string]string{}
	path := filepath.Join(appDir, "database.sqlite")
	if _, e := os.Stat(path); e != nil {
		return labels
	}
	path, _ = filepath.Abs(path)
	uriPath := filepath.ToSlash(path)
	if filepath.VolumeName(path) != "" {
		uriPath = "/" + uriPath
	}
	u := url.URL{Scheme: "file", Path: uriPath, RawQuery: "mode=ro"}
	db, e := sql.Open("sqlite", u.String())
	if e != nil {
		return labels
	}
	defer db.Close()
	rows, _ := query(db, "SELECT id,label FROM profiles ORDER BY id")
	for _, r := range rows {
		labels[str(r["id"])] = str(r["label"])
	}
	return labels
}

var hosts = map[string]string{"default": "www.cloudflare.com", "ai": "chatgpt.com", "claude": "claude.ai", "gemini": "gemini.google.com", "copilot": "api.githubcopilot.com"}
var limits = map[string][2]int{"day": {1, 100000}, "month": {1, 1000000}, "interval": {5, 1440}, "minimum": {1, 100000}, "consecutive": {2, 10}, "cooldown": {10, 1440}, "budget": {1, 256}}

func (s *Store) configure(v M) error {
	tx, e := s.health.Begin()
	if e != nil {
		return e
	}
	defer tx.Rollback()
	for k, x := range v {
		valid := false
		switch k {
		case "role":
			valid = hosts[str(x)] != ""
		case "enabled", "notify", "failover":
			_, valid = x.(bool)
		default:
			bounds, ok := limits[k]
			f, number := x.(float64)
			valid = ok && number && math.Trunc(f) == f && f >= float64(bounds[0]) && f <= float64(bounds[1])
			x = int(f)
		}
		if !valid {
			return fmt.Errorf("无效设置 %s", k)
		}
		if _, e = tx.Exec("INSERT OR REPLACE INTO policy VALUES(?,?)", k, x); e != nil {
			return e
		}
	}
	return tx.Commit()
}

type Policy struct {
	Settings M                `json:"settings"`
	Usage    map[string]int64 `json:"usage"`
	Events   [][]any          `json:"events"`
}

func policy(db queryer) (Policy, error) {
	p := Policy{M{"day": 500, "month": 5000, "interval": 30, "minimum": 128, "consecutive": 3, "cooldown": 60, "enabled": false, "notify": false, "failover": false, "role": "ai", "budget": 5}, map[string]int64{}, [][]any{}}
	data, e := query(db, "select k,v from policy")
	if e != nil {
		return p, e
	}
	for _, r := range data {
		k := str(r["k"])
		v := r["v"]
		if _, ok := p.Settings[k].(bool); ok {
			v = num(v) == 1
		}
		p.Settings[k] = v
	}
	now := time.Now()
	for k, d := range map[string]int{"day": now.Day(), "month": 1} {
		t := time.Date(now.Year(), now.Month(), d, 0, 0, 0, 0, now.Location())
		rows, e := query(db, "select coalesce(sum(bytes),0) as used from ledger where ts>=?", t.Unix())
		if e != nil {
			return p, e
		}
		p.Usage[k] = int64(num(rows[0]["used"]))
	}
	return p, nil
}
func (p Policy) remaining() int64 {
	return max(0, min(int64(num(p.Settings["day"]))*mib-p.Usage["day"], int64(num(p.Settings["month"]))*mib-p.Usage["month"]))
}
func (s *Store) status() (Policy, error) {
	p, e := policy(s.health)
	if e != nil {
		return p, e
	}
	rows, e := query(s.health, "select * from events order by rowid desc limit 10")
	for _, r := range rows {
		p.Events = append(p.Events, []any{r["ts"], r["message"]})
	}
	return p, e
}

var marker = regexp.MustCompile(`(?i)倍率\s*[:：]?\s*([0-9]+(?:\.[0-9]+)?)|(?:^|[^0-9.])([0-9]+(?:\.[0-9]+)?)\s*[x×]`)

func factor(name string) float64 {
	f := -1.0
	for _, m := range marker.FindAllStringSubmatch(name, -1) {
		n, e := strconv.ParseFloat(m[1]+m[2], 64)
		if e != nil {
			return math.MaxFloat64
		}
		f = max(f, n)
	}
	return f
}
func charge(name string, size int) int64 {
	if size == 0 {
		return 0
	}
	v := math.Ceil(float64(size) * max(1, factor(name)))
	if v >= math.MaxInt64 {
		return math.MaxInt64
	}
	return int64(v)
}

var errBudget = errors.New("日或月测速预算不足，已停止")

func (s *Store) reserve(n int64, kind string) error {
	// BEGIN IMMEDIATE serializes reservations with other CLI processes.
	tx, e := s.health.Begin()
	if e != nil {
		return e
	}
	defer tx.Rollback()
	p, e := policy(tx)
	if e != nil {
		return e
	}
	if n < 0 || n > p.remaining() {
		return errBudget
	}
	if _, e = tx.Exec("insert into ledger values(?,?,?)", time.Now().Unix(), n, kind); e != nil {
		return e
	}
	return tx.Commit()
}
func (s *Store) event(msg string) {
	s.health.Exec("insert into events values(?,?)", time.Now().Unix(), msg)
}
func (s *Store) observe(pid, n string, d any, ok bool) {
	now := time.Now().Unix()
	s.health.Exec("insert into observations values(?,?,?,?,?)", now, pid, n, d, ok)
	s.health.Exec("delete from observations where ts<?", now-30*86400)
}

type Key struct{ Profile, Name string }

func (s *Store) metrics() (map[Key]M, error) {
	rows, e := query(s.health, `select p,n,count(*) as total,avg(ok) as ok,avg(delay) as mean,avg(delay*delay) as sq,count(delay) as samples from observations where ts>=? group by p,n`, time.Now().Unix()-604800)
	out := map[Key]M{}
	for _, r := range rows {
		mean := num(r["mean"])
		var jitter any
		if num(r["samples"]) > 1 {
			jitter = math.Round(math.Sqrt(max(0, num(r["sq"])-mean*mean)))
		}
		out[Key{str(r["p"]), str(r["n"])}] = M{"count": r["total"], "available": math.Round(num(r["ok"])*1000) / 10, "latency": math.Round(mean), "jitter": jitter}
	}
	return out, e
}
func median(v []float64) any {
	if len(v) == 0 {
		return nil
	}
	slices.Sort(v)
	return math.Round((v[len(v)/2] + v[(len(v)-1)/2]) / 2)
}
func stats(v []float64) (float64, float64) {
	var sum, sq float64
	for _, x := range v {
		sum += x
		sq += x * x
	}
	n := float64(len(v))
	mean := sum / n
	return mean, math.Sqrt(max(0, sq/n-mean*mean))
}

type Sample [4]any

func analyze(tests []Sample, network M) M {
	q := M{"network": network}
	var same []Sample
	for i := len(tests) - 1; i >= 0; i-- {
		r := tests[i]
		if num(r[0]) < float64(time.Now().Unix()-604800) || num(r[1]) <= 0 || num(r[2]) <= 0 {
			continue
		}
		if len(same) == 0 || r[3] == same[0][3] {
			same = append(same, r)
		}
	}
	if len(same) == 0 {
		return q
	}
	q["samples"] = len(same)
	q["stability"] = nil
	var score float64
	var evening, day []any
	for i := 1; i <= 2; i++ {
		var all, peak, other []float64
		for _, r := range same {
			v := num(r[i])
			all = append(all, v)
			h := time.Unix(int64(num(r[0])), 0).Hour()
			if h >= 19 && h < 23 {
				peak = append(peak, v)
			} else {
				other = append(other, v)
			}
		}
		mean, sd := stats(all)
		score += 50 * max(0, 1-sd/mean)
		evening = append(evening, median(peak))
		day = append(day, median(other))
	}
	if len(same) > 1 {
		q["stability"] = math.Round(score)
	}
	q["evening"] = evening
	q["daytime"] = day
	return q
}
func (s *Store) history(pid, node string) (any, error) {
	if node != "" {
		return query(s.hist, "select ts,up,down,ms,payload,economy from tests where profile=? and node=? order by ts desc,rowid desc limit 100", pid, node)
	}
	data := map[string]M{}
	rows, e := query(s.hist, "select * from peaks where profile=?", pid)
	if e != nil {
		return nil, e
	}
	for _, r := range rows {
		data[str(r["node"])] = r
	}
	rows, e = query(s.hist, `select node,ts,up,down,economy from tests where profile=? order by ts desc,rowid desc`, pid)
	for _, r := range rows {
		n := str(r["node"])
		if data[n] == nil {
			data[n] = M{}
		}
		item := data[n]
		if item["ts"] == nil {
			item["ts"] = r["ts"]
			item["sample"] = r["economy"]
		}
		item["count"] = num(item["count"]) + 1
		for _, k := range []string{"up", "down"} {
			if r[k] != nil && item[k] == nil {
				item[k] = r[k]
				item[k+"_ts"] = r["ts"]
				item[k+"_sample"] = r["economy"]
			}
		}
	}
	return data, e
}
func (s *Store) record(c Client, r M) error {
	if strings.HasPrefix(c.Profile, "client/") {
		_, e := s.db.Exec("insert into probes values(?,?,?,?,?)", c.Profile, r["node"], time.Now().Unix(), r["up_bps"], r["down_bps"])
		return e
	}
	_, e := s.hist.Exec("insert into tests(profile,node,ts,up,down,ms,payload,economy) values(?,?,?,?,?,?,?,?)", c.Profile, r["node"], float64(time.Now().UnixMilli())/1000, r["up_bps"], r["down_bps"], r["connect_ms"], r["payload_bytes"], r["economy"])
	return e
}
