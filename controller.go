package main

import (
	"bytes"
	"context"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"

	"go.yaml.in/yaml/v3"
)

type M = map[string]any

func str(x any) string {
	if x == nil {
		return ""
	}
	return fmt.Sprint(x)
}
func num(x any) float64 { v, _ := strconv.ParseFloat(str(x), 64); return v }
func env(key, fallback string) string {
	if s := os.Getenv(key); s != "" {
		return s
	}
	return fallback
}

var home, _ = os.UserHomeDir()
var appDir = env("FLCLASH_DATA_DIR", filepath.Join(home, ".local/share/com.follow.clash"))
var probeGroup = env("FLCLASH_SPEED_GROUP", "⚡ 测速专用")

const speedHost = "speed.cloudflare.com"

type Client struct {
	roots      *x509.CertPool
	Name       string
	Controller string `yaml:"external-controller" json:"controller"`
	SecretEnv  string `json:"secret_env"`
	Proxy      int    `json:"proxy_port" yaml:"mixed-port"`
	Port       int    `json:"-" yaml:"port"`
	Token      string `json:"-" yaml:"secret"`
	Profile    string `json:"-" yaml:"-"`
	Fl         bool   `json:"-" yaml:"-"`
}

func local(addr string) (string, error) {
	h, p, e := net.SplitHostPort(strings.TrimSuffix(strings.TrimPrefix(addr, "http://"), "/"))
	n, err := strconv.Atoi(p)
	if e != nil || err != nil || n < 1 || n > 65535 || (h != "localhost" && h != "127.0.0.1" && h != "0.0.0.0") {
		return "", errors.New("仅支持本机控制器和有效端口")
	}
	return fmt.Sprintf("127.0.0.1:%d", n), nil
}
func preferences() (map[string]json.RawMessage, map[string]json.RawMessage, error) {
	b, e := os.ReadFile(filepath.Join(appDir, "shared_preferences.json"))
	if e != nil {
		return nil, nil, e
	}
	var outer, conf map[string]json.RawMessage
	var raw string
	if json.Unmarshal(b, &outer) != nil || json.Unmarshal(outer["flutter.config"], &raw) != nil || json.Unmarshal([]byte(raw), &conf) != nil || conf == nil {
		return nil, nil, errors.New("FlClash 配置无效")
	}
	return outer, conf, nil
}
func (c Client) resolve() (Client, error) {
	if c.Fl {
		_, conf, e := preferences()
		if e != nil {
			return c, e
		}
		var patch struct {
			Controller string `json:"external-controller"`
			Secret     string
			Mixed      int `json:"mixed-port"`
		}
		if e = json.Unmarshal(conf["patchClashConfig"], &patch); e != nil {
			return c, e
		}
		c.Controller = env("FLCLASH_API", patch.Controller)
		if strings.HasPrefix(c.Controller, ":") {
			c.Controller = "127.0.0.1" + c.Controller
		}
		c.Token = env("FLCLASH_SECRET", patch.Secret)
		c.Proxy = patch.Mixed
		if c.Proxy == 0 {
			c.Proxy = 7890
		}
		c.Profile = strings.Trim(string(conf["currentProfileId"]), "\"")
	} else {
		c.Profile = "client/" + c.Name
		if c.SecretEnv != "" {
			c.Token = os.Getenv(c.SecretEnv)
		}
	}
	var err error
	c.Controller, err = local(c.Controller)
	return c, err
}

var direct = &http.Transport{DialContext: (&net.Dialer{Timeout: 3 * time.Second}).DialContext, IdleConnTimeout: 30 * time.Second}

func localHTTP(timeout time.Duration) *http.Client {
	return &http.Client{Transport: direct, Timeout: timeout, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
}
func (c Client) request(ctx context.Context, method, path string, in any, timeout time.Duration) (*http.Response, error) {
	var body io.Reader
	if in != nil {
		b, err := json.Marshal(in)
		if err != nil {
			return nil, err
		}
		body = bytes.NewReader(b)
	}
	addr, e := local(c.Controller)
	if e != nil {
		return nil, e
	}
	r, e := http.NewRequestWithContext(ctx, method, "http://"+addr+path, body)
	if e != nil {
		return nil, e
	}
	if c.Token != "" {
		r.Header.Set("Authorization", "Bearer "+c.Token)
	}
	r.Header.Set("Content-Type", "application/json")
	res, e := localHTTP(timeout).Do(r)
	if e != nil {
		return nil, e
	}
	if res.StatusCode/100 != 2 {
		res.Body.Close()
		return nil, fmt.Errorf("控制器 HTTP %d", res.StatusCode)
	}
	return res, nil
}
func (c Client) call(ctx context.Context, method, path string, in, out any) error {
	r, e := c.request(ctx, method, path, in, 12*time.Second)
	if e != nil {
		return e
	}
	defer r.Body.Close()
	if out == nil {
		return nil
	}
	return json.NewDecoder(io.LimitReader(r.Body, 64<<20)).Decode(out)
}
func (c Client) get(path string, out any) error {
	return c.call(context.Background(), "GET", path, nil, out)
}
func candidates() []Client {
	config := env("XDG_CONFIG_HOME", filepath.Join(home, ".config"))
	data := env("XDG_DATA_HOME", filepath.Join(home, ".local/share"))
	var list []Client
	switch runtime.GOOS {
	case "linux":
		list = append(list, Client{Name: "FlClash", Fl: true})
	case "darwin":
		data = filepath.Join(home, "Library/Application Support")
	case "windows":
		data = env("APPDATA", filepath.Join(home, "AppData/Roaming"))
	}
	add := func(name, path string) {
		if f, e := os.Stat(path); e != nil || !f.Mode().IsRegular() || f.Size() > 16<<20 {
			return
		}
		b, e := os.ReadFile(path)
		var c Client
		if e != nil || yaml.Unmarshal(b, &c) != nil || c.Controller == "" {
			return
		}
		c.Name = name
		c.SecretEnv = ""
		if c.Proxy == 0 {
			c.Proxy = c.Port
		}
		list = append(list, c)
	}
	for _, root := range []string{data, config} {
		if runtime.GOOS != "linux" {
			add("FlClash", filepath.Join(root, "com.follow.clash/config.yaml"))
		}
		for _, dir := range []string{"io.github.clash-verge-rev.clash-verge-rev", "com.github.zzzgydi.clash-verge"} {
			for _, file := range []string{"clash-verge.yaml", "config.yaml"} {
				add("Clash Verge", filepath.Join(root, dir, file))
			}
		}
		for _, dir := range []string{"mihomo-party", "clash-party"} {
			add("Clash Party", filepath.Join(root, dir, "work/config.yaml"))
		}
	}
	add("Mihomo", filepath.Join(config, "mihomo/config.yaml"))
	add("Clash", filepath.Join(config, "clash/config.yaml"))
	for _, p := range []string{"9090", "9097"} {
		list = append(list, Client{Name: "Clash API " + p, Controller: "127.0.0.1:" + p})
	}
	return list
}
func discover(list []Client) []Client {
	seen, names := map[string]bool{}, map[string]bool{}
	var found []Client
	for _, src := range list {
		c, e := src.resolve()
		if e != nil || seen[c.Controller] {
			continue
		}
		get := func(path string, v any) error {
			ctx, cancel := context.WithTimeout(context.Background(), time.Second)
			defer cancel()
			return c.call(ctx, "GET", path, nil, v)
		}
		var version struct{ Version string }
		var con struct{ Connections json.RawMessage }
		var items []json.RawMessage
		if get("/version", &version) != nil || version.Version == "" || get("/connections", &con) != nil || json.Unmarshal(con.Connections, &items) != nil {
			continue
		}
		if !c.Fl && c.Proxy == 0 {
			var cfg struct {
				Mixed int `json:"mixed-port"`
				Port  int
			}
			if get("/configs", &cfg) == nil {
				c.Proxy = cfg.Mixed
				if c.Proxy == 0 {
					c.Proxy = cfg.Port
				}
			}
		}
		if names[c.Name] {
			c.Name += " (" + strings.Split(c.Controller, ":")[1] + ")"
		}
		seen[c.Controller] = true
		names[c.Name] = true
		found = append(found, c)
	}
	return found
}
func sources(path string, fl bool) ([]Client, error) {
	if path == "" && !fl {
		list := discover(candidates())
		if len(list) == 0 {
			return nil, errors.New("未找到本机 Clash 控制器，请开启外部控制器或使用 --config clients.local.json")
		}
		return list, nil
	}
	list := []Client{}
	names := map[string]bool{"FlClash": true}
	if path != "" {
		b, e := os.ReadFile(path)
		if e != nil {
			return nil, e
		}
		if e = json.Unmarshal(bytes.TrimPrefix(b, []byte{239, 187, 191}), &list); e != nil {
			return nil, e
		}
		for _, c := range list {
			if names[c.Name] || strings.TrimSpace(c.Name) == "" {
				return nil, errors.New("客户端名称须唯一，FlClash 为保留名称")
			}
			names[c.Name] = true
			if _, e := c.resolve(); e != nil {
				return nil, e
			}
		}
	}
	if fl {
		list = append(list, Client{Name: "FlClash", Fl: true})
	}
	if len(list) == 0 {
		return nil, errors.New("配置中没有客户端")
	}
	return list, nil
}
