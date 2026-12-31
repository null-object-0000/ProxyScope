"""Read-only network quality recorder for local Clash-compatible controllers."""

import argparse
import discovery
import health, budget, sys
from collections import defaultdict
from contextlib import closing
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import threading
import time

ROOT = Path.home() / ".local/state/proxyscope"
APP = Path(
    os.environ.get("FLCLASH_DATA_DIR", Path.home() / ".local/share/com.follow.clash")
)
DB = ROOT / "samples.sqlite"
STATUS = {}
LOCK = threading.Lock()


def local_port(address):
    host, port = address.removeprefix("http://").rstrip("/").split(":")
    if host not in ("localhost", "127.0.0.1", "0.0.0.0"):
        raise ValueError("local controllers only")
    return int(port)


def settings(source):
    if source == "flclash":
        prefs = json.loads((APP / "shared_preferences.json").read_text())
        conf = json.loads(prefs["flutter.config"])
        patch = conf["patchClashConfig"]
        return (
            local_port(patch["external-controller"]),
            patch.get("secret"),
            str(conf["currentProfileId"]),
        )
    return (
        local_port(source["controller"]),
        source.get("_token")
        if "_token" in source
        else os.environ.get(source.get("secret_env", "")),
        "client/" + source["name"],
    )


def get(port, token, path, timeout=3):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request(
            "GET", path, headers={"Authorization": "Bearer " + token} if token else {}
        )
        r = conn.getresponse()
        if r.status != 200:
            raise ConnectionError(r.status)
        return json.load(r)
    finally:
        conn.close()


def rates(items, previous, elapsed):
    current, totals = {}, defaultdict(lambda: [0, 0])
    for c in items:
        chain = c.get("chains") or []
        host = (c.get("metadata") or {}).get("host", "")
        if (
            not chain
            or chain[0] in ("DIRECT", "REJECT", "PASS")
            or host == "speed.cloudflare.com"
        ):
            continue
        key = (c["id"], chain[0])
        pair = current[key] = (c["upload"], c["download"])
        if key in previous and 0.5 <= elapsed <= 4:
            for i in range(2):
                totals[key[1]][i] += max(0, pair[i] - previous[key][i]) / elapsed
    return current, {k: v for k, v in totals.items() if any(v)}


def monitor(source):
    prev, last, profile = {}, 0, None
    label = "FlClash" if source == "flclash" else source["name"]
    with closing(sqlite3.connect(DB, timeout=10)) as db:
        while True:
            try:
                port, token, current = settings(source)
                raw = get(port, token, "/connections")
                now = time.monotonic()
                prev, values = rates(
                    raw.get("connections") or [],
                    prev if current == profile else {},
                    now - last,
                )
                profile, last = current, now
                stamp = int(time.time())
                with db:
                    db.executemany(
                        """INSERT INTO activity VALUES(?,?,?,?,?)
                        ON CONFLICT(profile,node,minute) DO UPDATE SET
                        up=max(up,excluded.up),down=max(down,excluded.down)""",
                        [(profile, n, stamp // 60, *v) for n, v in values.items()],
                    )
                    if stamp // 60 != getattr(
                        threading.current_thread(), "minute", None
                    ):
                        db.execute(
                            "DELETE FROM activity WHERE minute<?",
                            (stamp // 60 - 7 * 1440,),
                        )
                        threading.current_thread().minute = stamp // 60
                state = dict(profile=current, ts=stamp, live=values, online=True)
            except Exception as e:
                prev = {}
                state = dict(
                    profile=profile, online=False, error=type(e).__name__, live={}
                )
            with LOCK:
                STATUS[label] = state
            time.sleep(2 if state["online"] else 10)


def read(path, sql, params=()):
    if path.is_file():
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            yield from db.execute(sql, params)


def snapshot(flclash):
    with LOCK:
        status = STATUS.copy()
    profiles = {}
    nodes = defaultdict(lambda: dict(tests=[], activity=[]))
    if flclash:
        profiles = {
            str(k): v
            for k, v in read(APP / "database.sqlite", "SELECT id,label FROM profiles")
        }
        history = ROOT.parent / "flclashctl/history.sqlite3"
        for pid, n, t, u, d, eco in read(
            history,
            """SELECT profile,node,ts,up,down,economy FROM
            (SELECT *,row_number() OVER(PARTITION BY profile,node ORDER BY ts DESC) AS rn FROM tests)
            WHERE rn<=100 ORDER BY ts""",
        ):
            nodes[str(pid), n]["tests"].append([int(t), u, d, eco or 0])
    for pid, n, t, u, d in read(
        DB,
        """SELECT profile,node,ts,up,down FROM
            (SELECT *,row_number() OVER(PARTITION BY profile,node ORDER BY ts DESC) AS rn FROM probes)
            WHERE rn<=100 ORDER BY ts""",
    ):
        nodes[pid, n]["tests"].append([t, u, d, True])
    for pid, n, t, u, d in read(
        DB,
        "SELECT * FROM activity WHERE minute>=? ORDER BY minute",
        (int(time.time() / 60) - 60,),
    ):
        nodes[pid, n]["activity"].append([t * 60, round(u), round(d)])
    for s in status.values():
        for n, pair in s["live"].items():
            nodes[s["profile"], n]["live"] = pair
    for p, n in nodes:
        if p.startswith("client/"):
            profiles[p] = p[7:]
        nodes[p, n]["tests"].sort(key=lambda row: row[0])
    network = health.metrics()
    for key in network:
        if flclash and not key[0].startswith("client/"):
            nodes[key]
    for key, values in nodes.items():
        values["quality"] = health.analyze(values["tests"], network.get(key))
    return dict(
        status=status,
        profiles=profiles,
        health=health.status(),
        nodes=[dict(profile=p, name=n, **item) for (p, n), item in nodes.items()],
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Host") not in [
            f"{h}:{self.server.server_port}" for h in ("localhost", "127.0.0.1")
        ]:
            return self.send_error(403)
        if self.path == "/quality.js":
            data = Path(__file__).with_name("quality.js").read_bytes()
            mime = "text/javascript"
        elif self.path in ("/nodes", "/quality"):
            self.send_response(302)
            self.send_header("Location", "/#" + self.path[1:])
            self.end_headers()
            return
        elif self.path in ("/", "/index.html"):
            tools = self.server.tools
            shell = (
                Path(__file__)
                .with_name("flclash_ui.html" if tools else "index.html")
                .read_bytes()
            )
            panel = Path(__file__).with_name("quality-panel.html").read_bytes()
            panel = panel.replace(
                b"data-panel-mode", b"integrated hidden" if tools else b""
            )
            panel = panel.replace(
                b"<!--POLICY-->", b'<details id="controls"></details>' if tools else b""
            )
            data = shell.replace(b"<!--QUALITY_PANEL-->", panel)
            mime = "text/html"
        elif self.path == "/console.js":
            data = Path(__file__).with_name("console.js").read_bytes()
            mime = "text/javascript"
        elif self.path == "/data":
            data = json.dumps(snapshot(self.server.flclash)).encode()
            mime = "application/json"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)


def init():
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(DB)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS activity(profile TEXT,node TEXT,minute INTEGER,
                    up REAL,down REAL,PRIMARY KEY(profile,node,minute))""")
        db.execute("CREATE INDEX IF NOT EXISTS recent ON activity(minute)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS probes(profile TEXT,node TEXT,ts INTEGER,up REAL,down REAL)"
        )


def transfer_rate(size, start):
    elapsed = time.perf_counter() - start
    if elapsed <= 0:
        raise RuntimeError("Timer resolution too low for an accurate measurement")
    return size / elapsed


def probe(source):
    # One explicit small transfer. No selector writes or subscription access.
    port, token, pid = settings(source)
    host = "speed.cloudflare.com"
    conn = http.client.HTTPSConnection(
        "127.0.0.1", int(source["proxy_port"]), timeout=12
    )
    conn.set_tunnel(host, 443)
    try:
        conn.connect()
        local = str(conn.sock.getsockname()[1])
        items = get(port, token, "/connections").get("connections") or []
        chains = [
            i.get("chains")
            for i in items
            if str(i["metadata"].get("sourcePort")) == local
            and i["metadata"].get("host") == host
        ]
        if (
            len(chains) != 1
            or not chains[0]
            or chains[0][0] in ("DIRECT", "REJECT", "PASS")
        ):
            raise RuntimeError("No verified proxy route. Test skipped.")
        node = chains[0][0]
        health.reserve(budget.cost(node), "通用客户端")
        start = time.perf_counter()
        conn.request("GET", "/__down?bytes=524288")
        r = conn.getresponse()
        if r.status != 200 or len(r.read(524289)) != 524288 or not conn.sock:
            raise RuntimeError("Incomplete download or closed tunnel")
        down = transfer_rate(524288, start)
        body = bytes(262144)
        start = time.perf_counter()
        conn.request("POST", "/__up", body)
        r = conn.getresponse()
        if not 200 <= r.status < 300:
            raise RuntimeError("Upload failed")
        r.read()
        up = transfer_rate(262144, start)
    finally:
        conn.close()
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute(
            "INSERT INTO probes VALUES(?,?,?,?,?)",
            (pid, node, int(time.time()), up, down),
        )
    return dict(
        client=source["name"], node=node, up_Bps=round(up), down_Bps=round(down)
    )


def panel_running(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        if response.status == 200 and b"<title>ProxyScope" in response.read(2048):
            return True
    except ConnectionRefusedError:
        return False
    except (OSError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    raise RuntimeError(f"端口 {port} 已被占用，请用 --port 指定其他端口。")


def show_panel(port, launch):
    url = f"http://127.0.0.1:{port}/"
    print(f"ProxyScope · {url}", flush=True)
    if launch:
        import webbrowser

        webbrowser.open(url)


def main():
    # Windows redirects output using the system code page, which may lack Chinese.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--flclash", action="store_true")
    parser.add_argument(
        "--tools", action="store_true", help="Enable local Linux FlClash controls"
    )
    parser.add_argument("--alias", type=int, help=argparse.SUPPRESS)
    parser.add_argument(
        "--open",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Open the browser (default with automatic discovery)",
    )
    parser.add_argument("--config", type=Path)
    parser.add_argument("--port", type=int, default=9109)
    parser.add_argument("--probe", metavar="NAME")
    args = parser.parse_args()
    auto = not (args.config or args.flclash)
    launch = auto if args.open is None else args.open
    if not 1 <= args.port <= 65535:
        parser.error("Invalid panel port")
    if auto and not args.probe:
        try:
            if panel_running(args.port):
                print("已有 ProxyScope 在运行，复用现有面板。")
                return show_panel(args.port, launch)
        except RuntimeError as exc:
            parser.error(str(exc))
    if auto:
        sources = discovery.discover(APP, settings, get)
        args.flclash = "flclash" in sources
        if not sources:
            parser.error(
                "未找到可用的本地 Clash 控制器。请启动代理客户端并开启外部控制器，或用 --config clients.local.json 指定地址和密钥环境变量。"
            )
        print(
            "自动识别 · "
            + ", ".join("FlClash" if s == "flclash" else s["name"] for s in sources),
            flush=True,
        )
    else:
        sources = (
            json.loads(args.config.read_text(encoding="utf-8-sig"))
            if args.config
            else []
        )
        labels = [s["name"] for s in sources]
        if len(set(labels)) != len(labels) or "FlClash" in labels:
            parser.error("Use unique names. FlClash is reserved.")
        if args.flclash:
            sources.append("flclash")
        if not sources:
            parser.error("Use --flclash or --config clients.local.json")
    init()
    if args.probe:
        source = next(
            (x for x in sources if isinstance(x, dict) and x["name"] == args.probe),
            None,
        )
        if not source or not source.get("proxy_port"):
            parser.error("--probe needs a named controller with proxy_port")
        print(probe(source))
        return
    handler = Handler
    if args.tools:
        if not args.flclash or not sys.platform.startswith("linux"):
            parser.error("--tools requires Linux and --flclash")
        from console import Console, start

        handler = Console

    def bind(port):
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        server.flclash = args.flclash
        server.tools = args.tools
        return server

    server = bind(args.port)
    if args.alias:
        print("--alias 已停用，所有功能共用一个端口。")
    if args.tools:
        start()
    print("按 Ctrl+C 停止采集。")
    show_panel(args.port, launch)
    for source in sources:
        threading.Thread(target=monitor, args=(source,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    sys.modules["scope"] = sys.modules[__name__]
    if sys.argv[1:2] == ["--adapter-cli"]:
        import flclashctl

        sys.exit(flclashctl.main(sys.argv[2:]))
    main()
