package main

import (
	"bytes"
	"context"
	"embed"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"maps"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"runtime"
	"strconv"
	"sync"
	"syscall"
	"time"
)

//go:embed index.html quality-panel.html flclash_ui.html web/console.js web/quality.js web/dashboard.js web/panel.js package.json
var assets embed.FS

type App struct {
	*Store
	port        string
	tools       bool
	ctx         context.Context
	mu          sync.Mutex
	states      map[string]State
	job         M
	stop, batch context.CancelFunc
	speed       sync.Mutex
	connections sync.Mutex
	previous    Counters
	last        time.Time
	ticks       []M
}

func page(tools bool) []byte {
	file, mode, controls := "index.html", "", ""
	if tools {
		file, mode, controls = "flclash_ui.html", "integrated hidden", `<details id="controls"></details>`
	}
	shell, _ := assets.ReadFile(file)
	panel, _ := assets.ReadFile("quality-panel.html")
	panel = bytes.ReplaceAll(panel, []byte("data-panel-mode"), []byte(mode))
	panel = bytes.ReplaceAll(panel, []byte("<!--POLICY-->"), []byte(controls))
	return bytes.ReplaceAll(shell, []byte("<!--QUALITY_PANEL-->"), panel)
}
func respond(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(v)
}
func (a *App) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Frame-Options", "DENY")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	if (r.Host != "127.0.0.1:"+a.port && r.Host != "localhost:"+a.port) || (r.Method != "GET" && r.Header.Get("Origin") != "http://"+r.Host) {
		http.Error(w, "Forbidden", 403)
		return
	}
	path := r.URL.Path
	if r.Method == "GET" {
		switch path {
		case "/", "/index.html":
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			w.Write(page(a.tools))
			return
		case "/quality", "/nodes":
			http.Redirect(w, r, "/#"+path[1:], 302)
			return
		case "/console.js", "/quality.js", "/dashboard.js", "/panel.js":
			b, _ := assets.ReadFile("web" + path)
			w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
			w.Write(b)
			return
		case "/data":
			v, e := a.snapshot(false)
			if e != nil {
				respond(w, 500, M{"error": e.Error()})
			} else {
				respond(w, 200, v)
			}
			return
		}
	}
	if !a.tools {
		http.NotFound(w, r)
		return
	}
	required := map[string]string{"/api/exits": "exits", "/api/speed/batch/stream": "speed", "/api/best/preview": "best"}
	if r.Method == "POST" && path == "/api/best" {
		required[path] = "best"
	}
	if h := required[path]; h != "" && r.Header.Get("X-FlClash") != h {
		respond(w, 403, M{"error": "仅接受本机面板请求"})
		return
	}
	var b M
	if r.Method == "POST" {
		data, e := io.ReadAll(http.MaxBytesReader(w, r.Body, 1<<20))
		if e != nil || (len(data) > 0 && json.Unmarshal(data, &b) != nil) {
			respond(w, 400, M{"error": "请求格式错误"})
			return
		}
	}
	v, e := a.api(w, r, b)
	switch {
	case errors.Is(e, errBusy):
		respond(w, 409, M{"error": e.Error()})
	case e != nil:
		respond(w, 400, M{"error": e.Error()})
	case v != nil:
		respond(w, 200, v)
	}
}

var errBusy = errors.New("已有测速或选优任务")

func flClient() (Client, error) { return Client{Name: "FlClash", Fl: true}.resolve() }
func (a *App) api(w http.ResponseWriter, r *http.Request, b M) (any, error) {
	route := r.Method + " " + r.URL.Path
	switch route {
	case "GET /api/quality":
		return a.snapshot(true)
	case "GET /api/best":
		a.mu.Lock()
		defer a.mu.Unlock()
		return maps.Clone(a.job), nil
	case "GET /api/traffic/stream":
		a.traffic(w, r)
		return nil, nil
	case "POST /stop", "POST /api/speed/cancel":
		a.mu.Lock()
		defer a.mu.Unlock()
		cancel := a.batch
		if route == "POST /stop" {
			cancel = a.stop
		}
		if cancel != nil {
			cancel()
		}
		return M{"ok": true, "cancelling": cancel != nil}, nil
	case "POST /policy":
		if e := a.configure(b); e != nil {
			return nil, e
		}
		return a.status()
	case "POST /inventory", "POST /api/best/preview", "POST /api/best":
		return a.bestRequest(r.URL.Path, b)
	}
	c, e := flClient()
	if e != nil {
		return nil, e
	}
	switch route {
	case "GET /api/history":
		v, e := a.history(c.Profile, r.URL.Query().Get("node"))
		return M{"profile": c.Profile, "data": v}, e
	case "GET /api/status", "GET /api/proxies":
		return a.groupInfo(c, route == "GET /api/status")
	case "GET /api/connections":
		a.connections.Lock()
		defer a.connections.Unlock()
		var raw Connections
		if e = c.get("/connections", &raw); e != nil {
			return nil, e
		}
		now := time.Now()
		dt := now.Sub(a.last).Seconds()
		if dt < .05 || dt > 15 {
			dt = 0
		}
		cur, _, v := raw.sample(a.previous, dt, true)
		a.previous = cur
		a.last = now
		return v, nil
	case "POST /api/proxies/delay":
		return a.delayGroup(r.Context(), c, b)
	case "POST /api/connections/close":
		id := str(b["id"])
		if id == "" || id == "." || id == ".." {
			return nil, errors.New("缺少连接 ID")
		}
		return M{"ok": true, "id": id}, c.call(r.Context(), "DELETE", "/connections/"+escape(id), nil, nil)
	case "POST /api/exits":
		return exits(r.Context(), c), nil
	case "POST /api/proxies/use", "POST /diagnostic", "POST /api/speed/current", "GET /api/speed/batch/stream":
		if !a.speed.TryLock() {
			return nil, errBusy
		}
		defer a.speed.Unlock()
		switch route {
		case "POST /api/proxies/use":
			return c.change(b)
		case "POST /diagnostic":
			msg, e := a.diagnostic(r.Context(), c, str(b["role"]), str(b["kind"]))
			return M{"message": msg}, e
		case "POST /api/speed/current":
			return a.current(r.Context(), c, b)
		default:
			a.batchStream(w, r, c)
			return nil, nil
		}
	}
	http.NotFound(w, r)
	return nil, nil
}
func show(addr string, launch bool) {
	target := "http://" + addr + "/"
	fmt.Println("ProxyScope ·", target)
	if !launch {
		return
	}
	cmd := exec.Command("xdg-open", target)
	switch runtime.GOOS {
	case "windows":
		cmd = exec.Command("rundll32", "url.dll,FileProtocolHandler", target)
	case "darwin":
		cmd = exec.Command("open", target)
	}
	if cmd.Start() == nil {
		go cmd.Wait()
	}
}
func run() error {
	if len(os.Args) > 1 && os.Args[1] == "--adapter-cli" {
		args := os.Args[2:]
		if len(args) > 0 && args[0] == "--json" {
			args = args[1:]
		}
		if len(args) != 3 || args[0] != "profile" || args[1] != "use" {
			return errors.New("expected profile use ID")
		}
		c, e := flClient()
		if e != nil {
			return e
		}
		changed := c.Profile != args[2]
		if changed {
			if _, e = selectProfile(args[2]); e != nil {
				return e
			}
		}
		return json.NewEncoder(os.Stdout).Encode(M{"current": args[2], "changed": changed})
	}
	fl := flag.Bool("flclash", false, "Monitor Linux FlClash")
	tools := flag.Bool("tools", false, "Enable Linux FlClash controls")
	open := flag.Bool("open", false, "Open the browser")
	noOpen := flag.Bool("no-open", false, "Do not open the browser")
	path := flag.String("config", "", "Client JSON file")
	port := flag.Int("port", 9109, "Local panel port")
	probe := flag.String("probe", "", "Measure a named client")
	version := flag.Bool("version", false, "Print version")
	flag.Int("alias", 0, "Deprecated, ignored")
	flag.Parse()
	if *version {
		b, _ := assets.ReadFile("package.json")
		var pkg struct{ Version string }
		json.Unmarshal(b, &pkg)
		fmt.Println(pkg.Version)
		return nil
	}
	if flag.NArg() != 0 || *port < 1 || *port > 65535 {
		return errors.New("无效参数，请查看 --help")
	}
	auto := *path == "" && !*fl
	launch := !*noOpen && (*open || auto)
	addr := "127.0.0.1:" + strconv.Itoa(*port)
	var ln net.Listener
	if *probe == "" {
		var e error
		ln, e = net.Listen("tcp4", addr)
		if e != nil {
			if auto {
				if res, err := localHTTP(time.Second).Get("http://" + addr + "/"); err == nil {
					defer res.Body.Close()
					b, _ := io.ReadAll(io.LimitReader(res.Body, 2048))
					if res.StatusCode == 200 && bytes.Contains(b, []byte("<title>ProxyScope")) {
						fmt.Println("复用已有面板")
						show(addr, launch)
						return nil
					}
				}
			}
			return fmt.Errorf("请用 --port 指定其他端口：%w", e)
		}
		defer ln.Close()
	}
	if home == "" {
		return errors.New("无法确定用户目录")
	}
	clients, e := sources(*path, *fl)
	if e != nil {
		return e
	}
	hasFl := false
	for _, c := range clients {
		hasFl = hasFl || c.Fl
		if auto {
			fmt.Println("自动识别 ·", c.Name)
		}
	}
	if *tools && (!hasFl || runtime.GOOS != "linux") {
		return errors.New("--tools 需要 Linux FlClash")
	}
	s, e := openStore(filepath.Join(home, ".local/state"), hasFl)
	if e != nil {
		return e
	}
	defer s.close()
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	if *probe != "" {
		for _, src := range clients {
			if src.Name == *probe && !src.Fl && src.Proxy > 0 {
				c, e := src.resolve()
				if e != nil {
					return e
				}
				v, e := s.measure(ctx, c, "", quick, false)
				if e != nil {
					return e
				}
				return json.NewEncoder(os.Stdout).Encode(M{"client": c.Name, "node": v["node"], "up_Bps": v["up_bps"], "down_Bps": v["down_bps"]})
			}
		}
		return errors.New("--probe 需要指定带 proxy_port 的通用客户端")
	}
	a := &App{Store: s, ctx: ctx, port: strconv.Itoa(*port), tools: *tools, states: map[string]State{}, job: M{}}
	server := &http.Server{Handler: a, ReadHeaderTimeout: 5 * time.Second, BaseContext: func(net.Listener) context.Context { return ctx }}
	for _, src := range clients {
		go a.monitor(ctx, src)
	}
	if a.tools {
		go a.sampleTraffic()
		go a.patrol()
	}
	go func() { <-ctx.Done(); server.Close() }()
	show(addr, launch)
	fmt.Println("按 Ctrl+C 停止采集。")
	e = server.Serve(ln)
	cancel()
	a.speed.Lock()
	defer a.speed.Unlock()
	if errors.Is(e, http.ErrServerClosed) {
		return nil
	}
	return e
}
func main() {
	if e := run(); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
