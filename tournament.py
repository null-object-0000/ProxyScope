"""Offline profile shortlist using a temporary, loopback-only Mihomo process."""

import concurrent.futures
import contextlib
import http.client
import json
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time
from urllib.parse import quote, urlencode

CORE = Path.home() / ".local/lib/proxyscope/mihomo"
HOST = "speed.cloudflare.com"


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.contextmanager
def sandbox(nodes):
    nic = json.loads(subprocess.check_output(["ip", "-j", "route", "show", "default"]))[
        0
    ]["dev"]
    api, proxy, secret = port(), port(), secrets.token_hex(24)
    while proxy == api:
        proxy = port()
    config = {
        "mixed-port": proxy,
        "allow-lan": False,
        "interface-name": nic,
        "external-controller": f"127.0.0.1:{api}",
        "secret": secret,
        "log-level": "error",
        "proxies": nodes,
        "proxy-groups": [
            {"name": "Probe", "type": "select", "proxies": [x["name"] for x in nodes]}
        ],
        "rules": ["MATCH,Probe"],
        "dns": {
            "enable": True,
            "ipv6": False,
            "nameserver": ["https://223.5.5.5/dns-query"],
            "enhanced-mode": "redir-host",
        },
    }

    def call(path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", api, timeout=5)
        try:
            conn.request(
                "PUT" if body else "GET",
                path,
                json.dumps(body).encode() if body else None,
                {
                    "Authorization": "Bearer " + secret,
                    "Content-Type": "application/json",
                },
            )
            r = conn.getresponse()
            if r.status not in (200, 204):
                raise ValueError(r.status)
            return json.loads(r.read() or "{}")
        finally:
            conn.close()

    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "config.yaml").write_text(json.dumps(config, ensure_ascii=False))
        proc = subprocess.Popen(
            [CORE, "-d", tmp],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={"HOME": tmp, "PATH": "/usr/bin:/bin"},
        )
        try:
            for _ in range(60):
                if proc.poll() is not None:
                    raise RuntimeError("独立内核加载失败")
                try:
                    call("/version")
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("独立内核启动超时")
            yield call, proxy
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def delay(call, name):
    try:
        path = (
            "/proxies/"
            + quote(name, safe="")
            + "/delay?"
            + urlencode(dict(url="https://www.gstatic.com/generate_204", timeout=3000))
        )
        return call(path)["delay"] or None
    except Exception:
        return None


def transfer(call, proxy, name, sizes=(512, 256)):
    downsize, upsize = (n * 1024 for n in sizes)
    call("/proxies/Probe", {"name": name})
    c = http.client.HTTPSConnection("127.0.0.1", proxy, timeout=8)
    c.set_tunnel(HOST, 443)
    try:
        t = time.monotonic()
        c.connect()
        ms = round((time.monotonic() - t) * 1000)
        source = c.sock.getsockname()[1]
        if not any(
            str(x["metadata"]["sourcePort"]) == str(source) and x["chains"][0] == name
            for x in call("/connections")["connections"]
        ):
            raise RuntimeError("节点链路未确认")
        t = time.monotonic()
        c.request("GET", f"/__down?bytes={downsize}")
        r = c.getresponse()
        if r.status != 200 or len(r.read(downsize + 1)) != downsize or not c.sock:
            raise RuntimeError("下载失败")
        down = downsize / (time.monotonic() - t)
        t = time.monotonic()
        c.request("POST", "/__up", bytes(upsize))
        r = c.getresponse()
        if not 200 <= r.status < 300:
            raise RuntimeError("上传失败")
        r.read()
        return dict(
            node=name,
            up_bps=round(upsize / (time.monotonic() - t)),
            down_bps=round(down),
            connect_ms=ms,
            ok=True,
            economy=upsize <= 262144,
            payload_bytes=upsize + downsize,
        )
    finally:
        c.close()


def shortlist(nodes, history, limit=12):
    def score(n):
        v = history.get(n["name"], {})
        return v.get("up") or 0

    ranked = sorted(nodes, key=score, reverse=True)
    return ranked[:limit]


def compare(nodes, top, progress, ai=False, ceilings=None):
    with sandbox(nodes) as (call, proxy):
        names = [n["name"] for n in nodes]
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            delays = list(pool.map(lambda n: delay(call, n), names))
        results = []
        ready = sorted((d, n) for d, n in zip(delays, names) if d)
        if ceilings is None:
            chosen = ready[:top]
        else:
            from budget import cost

            chosen = []
            for ceiling in ceilings:
                pair = next((p for p in ready if cost(p[1]) <= ceiling), None)
                if pair:
                    chosen.append(pair)
                    ready.remove(pair)
        for ms, name in chosen:
            progress(name)
            try:
                if ai:
                    call("/proxies/Probe", {"name": name})
                    c = http.client.HTTPSConnection("127.0.0.1", proxy, timeout=6)
                    c.set_tunnel("chatgpt.com", 443)
                    try:
                        c.request("GET", "/cdn-cgi/trace")
                        r = c.getresponse()
                        if r.status != 200 or b"ip=" not in r.read(4096):
                            continue
                    finally:
                        c.close()
                results.append(dict(transfer(call, proxy, name), delay=ms))
            except Exception:
                continue
        return results
