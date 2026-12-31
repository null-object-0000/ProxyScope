"""Optional checks. Disabled until explicitly configured in the dashboard."""

import time
import subprocess
import shutil
import statistics
import health


def diagnostic(role, kind):
    import flclashctl as ctl

    proxy = ctl._proxy_port()
    host = health.HOSTS[role]
    if kind == "route":
        c, ms, local = ctl._open_proxy_https(proxy, host, 8)
        try:
            info = ctl._find_connection_chain(local, host)
            c.request("HEAD", "/")
            status = c.getresponse().status
            return f"{host} · HTTP {status} · TLS {ms:.0f} ms · " + " → ".join(
                (info or {}).get("chains", [])
            )
        finally:
            c.close()
    if kind == "upload":
        r = ctl.measure_bandwidth(up_only=True, up_mb=8, timeout=30)
        if not r["ok"]:
            raise RuntimeError(
                "预算不足" if "预算" in str(r.get("error")) else "上传未完成"
            )
        return f"{r['node']} · 8 MiB 上传 {r['up_elapsed_s']:.1f} 秒 · {r['up_bps'] / 1024:.0f} KiB/s"
    if kind == "ws":
        import websocket

        ws = websocket.create_connection(
            "wss://echo.websocket.org/",
            http_proxy_host="127.0.0.1",
            http_proxy_port=proxy,
            http_no_proxy=["localhost"],
            timeout=8,
        )
        try:
            times = []
            for i in range(10):
                msg = "proxyscope-" + str(i)
                start = time.monotonic()
                ws.send(msg)
                for _ in range(3):
                    if ws.recv() == msg:
                        break
                else:
                    raise RuntimeError("回显不匹配")
                times.append((time.monotonic() - start) * 1000)
                if i < 9:
                    time.sleep(10)
            return f"90 秒 WebSocket 连接 · 10/10 回显 · 中位 {statistics.median(times):.0f} ms · 抖动 {statistics.pstdev(times):.0f} ms"
        finally:
            ws.close()
    if kind == "ping":
        import re

        out = subprocess.run(
            ["ping", "-n", "-c", "5", "-W", "2", "1.1.1.1"],
            capture_output=True,
            text=True,
            timeout=18,
            env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
        )
        loss = re.search(r"([\d.]+)% packet loss", out.stdout)
        if not loss:
            raise RuntimeError("系统 ICMP 不可用")
        return "本机到 1.1.1.1 · 丢包 " + loss[1] + "% · 不能代表代理节点丢包"
    raise ValueError("unknown probe")


def tick(state, p, lock):
    import flclashctl as ctl
    import flclash_routes as routes
    import flclash_best as best

    host = health.HOSTS[p["role"]]
    if not lock.acquire(False):
        return
    try:
        profile = ctl._current_profile_id()
        proxies = ctl._proxies()
        group = routes.scopes(proxies, host)[
            "default" if p["role"] == "default" else "ai"
        ]
        if (
            not group
            or not ctl.probe_group_status()["ready"]
            or ctl._api_get("/configs")["mode"] != "rule"
        ):
            raise RuntimeError("无独立测速组或未命中分流规则")
        leaf = ctl._resolve_leaf_node(proxies, group)[-1]
        if not ctl._is_real_node(proxies, leaf):
            raise RuntimeError("当前线路无法独立测速")
        key = profile, group, leaf
        r = ctl.test_group_current_node(group, up_mb=0.25, down_mb=0.5)
        if r.get("error") and "预算" in r["error"]:
            raise RuntimeError("预算不足")
        if (r.get("ok") or r.get("node")) and r.get("node") != leaf:
            raise RuntimeError("出口变化，忽略样本")
        if ctl._current_profile_id() != profile:
            raise RuntimeError("配置变化，忽略样本")
        ok = bool(r.get("ok"))
        health.observe(profile, leaf, r.get("connect_ms"), ok)
        low = not ok or r["up_bps"] < p["minimum"] * 1024
        state["bad"] = (
            (state.get("bad", 0) if state.get("key") == key else 0) + 1 if low else 0
        )
        state["key"] = key
        msg = (
            f"巡检 {leaf} · "
            + (f"上传 {r['up_bps'] / 1024:.0f} KiB/s" if ok else "测速失败")
            + f" · 连续异常 {state['bad']}"
        )
        health.event(msg)
    finally:
        lock.release()
    if state["bad"] < p["consecutive"] or time.time() < state.get("until", 0):
        return
    state["until"] = time.time() + 60 * p["cooldown"]
    if p["notify"] and shutil.which("notify-send"):
        subprocess.Popen(["notify-send", "ProxyScope 上传异常", msg])
    if (
        p["failover"]
        and ctl._current_profile_id() == profile
        and ctl._resolve_leaf_node(ctl._proxies(), group)[-1] == leaf
    ):
        best.start(
            dict(
                role=p["role"], mode="quick", metric="up", budget=p["budget"], auto=True
            ),
            lock,
            p["minimum"] * 1024,
        )


def loop(lock):
    state = {}
    last = None
    due = 0
    while True:
        try:
            p = health.status()["settings"]
            if last != p:
                due = 0
                state["bad"] = 0
                last = p
            if p["enabled"] and time.time() >= due:
                due = time.time() + 60 * p["interval"]
                tick(state, p, lock)
        except Exception as exc:
            state["bad"] = 0
            health.event(
                "巡检暂停 · "
                + (str(exc) if type(exc) == RuntimeError else type(exc).__name__)
            )
            due = time.time() + 300
        time.sleep(10)
