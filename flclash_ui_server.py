#!/usr/bin/env python3
"""flclash_ui_server — FlClash 本地增强 Web 面板后端（纯 Python 3 标准库，仅监听本机）。"""

from __future__ import annotations

import json
from collections import deque
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import flclashctl as ctl
import flclash_history as history
import flclash_routes as routes

_speed_lock = threading.Lock()

HTML_FILE = Path(__file__).resolve().parent / "flclash_ui.html"

_conn_lock = threading.Lock()
_prev_conn_map: dict[str, tuple[int, int]] | None = None
_prev_conn_ts: float = 0.0

_batch_lock = threading.Lock()
_batch_running = False
_batch_cancel: threading.Event | None = None


def _origin_allowed(headers) -> bool:
    origin = headers.get("Origin")
    if not origin:
        return True
    parsed = urllib.parse.urlparse(origin)
    return parsed.hostname in ("127.0.0.1", "localhost", "::1")


def _test_sizes(economy: bool) -> dict:
    return {"down_mb": 0.5, "up_mb": 0.25} if economy else {}


def _collect_status() -> dict:
    pid, cpid = ctl.app_pid(), ctl.core_pid()
    mode = ctl._system_proxy_state()
    port = ctl._proxy_port()
    try:
        current_id = ctl._current_profile_id()
        profiles = ctl._profiles_from_db()
        label = next((p["label"] for p in profiles if p["id"] == current_id), None)
    except ctl.CtlError:
        current_id, label = None, None
    api_ok = ctl._api_reachable()
    probe = (
        ctl.probe_group_status()
        if api_ok
        else {
            "ready": False,
            "group": ctl.SPEEDTEST_PROBE_GROUP,
            "exists": False,
            "rule_matched": False,
        }
    )
    return {
        "app": {"running": pid is not None, "pid": pid},
        "core": {"running": cpid is not None, "pid": cpid},
        "system_proxy": mode,
        "proxy_port": port,
        "profile": {"id": current_id, "label": label},
        "external_controller": {
            "base": ctl._api_base(),
            "auth_configured": bool(ctl._api_secret()),
            "reachable": api_ok,
        },
        "speedtest_probe": probe,
        "batch_running": _batch_running,
        "profile_count": len(profiles) if current_id else 0,
        "economy": True,
    }


def _collect_proxies() -> dict:
    proxies = ctl._proxies()
    groups = ctl._groups(proxies)

    scopes = routes.scopes(proxies)
    priority = (scopes["default"], scopes["ai"])

    def sort_key(name: str):
        if name in priority:
            return (0, priority.index(name), name)
        if name == "GLOBAL":
            return (2, 0, name)
        return (1, 0, name)

    out_groups = []
    for name in sorted(groups.keys(), key=sort_key):
        g = groups[name]
        members = g.get("all") or []
        chain = ctl._resolve_leaf_node(proxies, name)
        leaf = chain[-1] if chain else g.get("now")
        leaf_hist = (proxies.get(leaf, {}).get("history") or [{}])[-1] if leaf else {}
        nodes = []
        for m in members:
            info = proxies.get(m, {})
            hist = (info.get("history") or [{}])[-1]
            nodes.append(
                {
                    "name": m,
                    "type": info.get("type") or "",
                    "delay": hist.get("delay"),
                    "is_real": ctl._is_real_node(proxies, m),
                }
            )
        out_groups.append(
            {
                "name": name,
                "type": g.get("type"),
                "now": g.get("now"),
                "leaf": leaf,
                "leaf_delay": leaf_hist.get("delay"),
                "chain": chain,
                "real_count": sum(1 for n in nodes if n["is_real"]),
                "total_count": len(nodes),
                "nodes": nodes,
            }
        )
    return {
        "groups": out_groups,
        "scopes": scopes,
        "profile": str(ctl._current_profile_id()),
        "mode": ctl._api_get("/configs").get("mode"),
    }


def _collect_connections() -> dict:
    global _prev_conn_map, _prev_conn_ts
    now = time.monotonic()
    with _conn_lock:
        dt = max(now - _prev_conn_ts, 0.0) if _prev_conn_map is not None else 0.0
        # 超过 15 秒未轮询则不沿用旧快照算速率
        prev = _prev_conn_map if (0.05 <= dt <= 15.0) else None
        snap, cur_map = ctl.snapshot_connections(prev, dt if prev is not None else 0.0)
        _prev_conn_map = cur_map
        _prev_conn_ts = now
    return snap


# The UI shares a minute of real samples between tabs, in memory only.
_ticks = threading.Condition()
_recent = deque(maxlen=60)


def _sample_traffic():
    while True:
        try:
            with ctl._api_open_stream("/traffic", timeout=12.0) as response:
                for raw in response:
                    if raw.strip():
                        data = json.loads(raw)
                        data["ts"] = time.time()
                        with _ticks:
                            _recent.append(data)
                            _ticks.notify_all()
        except (ctl.CtlError, OSError, ValueError):
            pass
        with _ticks:
            _recent.clear()
        time.sleep(2)


class DashboardHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # 仅静默常规轮询，避免终端刷屏
        return

    def _send_json(self, payload: dict, status: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1024 * 1024:
            raise ctl.CtlError("请求体过大")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ctl.CtlError(f"无效 JSON：{exc}") from exc

    def _sse_start(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _sse_send(self, event: str | None, payload: dict) -> bool:
        try:
            buf = ""
            if event:
                buf += f"event: {event}\n"
            buf += f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            self.wfile.write(buf.encode("utf-8"))
            self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, OSError):
            return False

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            if not HTML_FILE.exists():
                self._send_json({"error": f"找不到前端页面：{HTML_FILE}"}, status=500)
                return
            data = HTML_FILE.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        try:
            if path == "/api/quality":
                profiles = {str(p["id"]): p["label"] for p in ctl._profiles_from_db()}
                series = {}
                with history.database() as db:
                    for r in db.execute(
                        """SELECT profile,node,ts,up,down,economy FROM tests
                        WHERE ts>=? ORDER BY ts""",
                        (time.time() - 8 * 86400,),
                    ):
                        series.setdefault((str(r["profile"]), r["node"]), []).append(
                            [r["ts"], r["up"], r["down"], r["economy"] or 0]
                        )
                self._send_json(
                    {
                        "nodes": [
                            dict(profile=k, label=profiles.get(k, k), name=n, tests=v)
                            for (k, n), v in series.items()
                        ]
                    }
                )
                return
            if path == "/api/history":
                profile = ctl._current_profile_id()
                self._send_json(
                    {
                        "profile": str(profile),
                        "data": history.read(profile, qs.get("node", [None])[0]),
                    }
                )
                return
            if path == "/api/best":
                import flclash_best

                self._send_json(flclash_best.job.copy())
                return
            if path == "/api/status":
                self._send_json(_collect_status())
                return
            if path == "/api/proxies":
                self._send_json(_collect_proxies())
                return
            if path == "/api/connections":
                self._send_json(_collect_connections())
                return
            if path == "/api/traffic/stream":
                self._handle_traffic_stream()
                return
            if path == "/api/speed/batch/stream":
                if self.headers.get("X-FlClash") != "speed":
                    self._send_json({"error": "请刷新页面"}, 403)
                    return
                if not _speed_lock.acquire(False):
                    self._send_json({"error": "已有测速进行中"}, 409)
                    return
                try:
                    self._handle_batch_speed_stream(qs)
                finally:
                    _speed_lock.release()
                return
            self._send_json({"error": "Not found"}, status=404)
        except ctl.CtlError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=500)

    def do_POST(self) -> None:  # noqa: N802
        if not _origin_allowed(self.headers):
            self._send_json({"error": "禁止跨站来源调用"}, status=403)
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json_body()
            if path in ("/api/best", "/api/best/preview"):
                origin = self.headers.get("Origin")
                if (
                    self.headers.get("X-FlClash") != "best"
                    or origin
                    not in [
                        f"http://{h}:{self.server.server_port}"
                        for h in ("localhost", "127.0.0.1")
                    ]
                    or origin != "http://" + self.headers.get("Host", "")
                ):
                    self._send_json({"error": "只允许本机面板启动选优"}, 403)
                    return
                import flclash_best

                self._send_json(
                    flclash_best.preview(body)
                    if path.endswith("/preview")
                    else flclash_best.start(body, _speed_lock)
                )
                return
            if path == "/api/exits":
                if self.headers.get("X-FlClash") != "exits":
                    self._send_json({"error": "仅允许面板发起出口检测"}, 403)
                    return
                self._send_json(routes.exits())
                return
            if path == "/api/proxies/use":
                if not _speed_lock.acquire(False):
                    raise ctl.CtlError("正在测速或切换，请稍后再试")
                try:
                    result = routes.switch(body)
                finally:
                    _speed_lock.release()
                self._send_json(result)
                return

            if path == "/api/proxies/delay":
                group = str(body.get("group") or "")
                timeout_ms = int(body.get("timeout") or 4000)
                proxies = ctl._proxies()
                groups = ctl._groups(proxies)
                if group not in groups:
                    raise ctl.CtlError(f"没有名为 {group!r} 的策略组")
                members = [
                    m
                    for m in (groups[group].get("all") or [])
                    if ctl._is_real_node(proxies, m)
                ]
                profile_before = ctl._current_profile_id()
                with ThreadPoolExecutor(max_workers=12) as pool:
                    res = list(
                        pool.map(
                            lambda n: ctl._delay_one(
                                n, ctl.DEFAULT_TEST_URL, timeout_ms
                            ),
                            members,
                        )
                    )
                delay_map = {r["name"]: (r["delay"] if r["ok"] else None) for r in res}
                ok_cnt = sum(
                    1 for v in delay_map.values() if isinstance(v, int) and v > 0
                )
                import health

                pid = ctl._current_profile_id()
                if pid == profile_before:
                    for n, d in delay_map.items():
                        health.observe(pid, n, d, bool(d))
                self._send_json(
                    {
                        "ok": True,
                        "group": group,
                        "available": ok_cnt,
                        "total": len(members),
                        "delays": delay_map,
                    }
                )
                return

            if path == "/api/connections/close":
                cid = str(body.get("id") or "")
                if not cid:
                    raise ctl.CtlError("缺少连接 id")
                ctl._api_delete(f"/connections/{urllib.parse.quote(cid, safe='')}")
                self._send_json({"ok": True, "id": cid})
                return

            if path == "/api/speed/current":
                group = str(body.get("group") or "").strip()
                allow_live = bool(body.get("allow_live_switch"))
                duration = float(body.get("duration") or 3.5)
                up_only = bool(body.get("up_only"))
                down_only = bool(body.get("down_only"))
                sizes = _test_sizes(body.get("economy") is True)
                if not _speed_lock.acquire(False):
                    raise ctl.CtlError("已有测速进行中")
                try:
                    if group:
                        res = ctl.test_group_current_node(
                            group,
                            allow_live_switch=allow_live,
                            duration=duration,
                            up_only=up_only,
                            down_only=down_only,
                            **sizes,
                        )
                    else:
                        res = ctl.measure_bandwidth(
                            duration=duration,
                            up_only=up_only,
                            down_only=down_only,
                            **sizes,
                        )
                finally:
                    _speed_lock.release()
                self._send_json(res)
                return

            if path == "/api/speed/cancel":
                with _batch_lock:
                    if _batch_cancel is not None:
                        _batch_cancel.set()
                        self._send_json({"ok": True, "cancelling": True})
                        return
                self._send_json({"ok": True, "cancelling": False})
                return

            self._send_json({"error": "Not found"}, status=404)
        except ctl.CtlError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"error": f"{type(exc).__name__}: {exc}"}, status=500)

    def _handle_traffic_stream(self) -> None:
        self._sse_start()
        last = 0
        while True:
            with _ticks:
                if not _ticks.wait_for(
                    lambda: _recent and _recent[-1]["ts"] > last, timeout=5
                ):
                    self._sse_send("error", {"error": "无法读取实时流量"})
                    return
                pending = [d for d in _recent if d["ts"] > max(last, time.time() - 60)]
            if not pending:
                return
            for d in pending:
                if not self._sse_send("traffic", d):
                    return
                last = d["ts"]

    def _handle_batch_speed_stream(self, qs: dict[str, list[str]]) -> None:
        global _batch_running, _batch_cancel
        top = max(1, min(30, int(qs.get("top", ["5"])[0])))
        duration = max(1.5, min(10.0, float(qs.get("duration", ["3.5"])[0])))
        self._sse_start()

        with _batch_lock:
            if _batch_running:
                self._sse_send(
                    "error", {"error": "已有批量测速任务正在运行，请等待完成或先取消。"}
                )
                return
            _batch_running = True
            cancel_ev = threading.Event()
            _batch_cancel = cancel_ev

        group = (qs.get("group") or [""])[0].strip() or None
        name_filter = (qs.get("filter") or [""])[0].strip() or None
        sort_by = (qs.get("sort") or ["up"])[0]
        if sort_by not in ("up", "down", "delay", "score"):
            sort_by = "up"
        allow_live = (qs.get("allow_live") or ["0"])[0] in ("1", "true", "True")
        up_only = (qs.get("up_only") or ["0"])[0] in ("1", "true", "True")

        def on_event(ev_type: str, payload: dict):
            if not self._sse_send(ev_type, payload):
                cancel_ev.set()

        try:
            ctl.batch_speedtest(
                group=group,
                nodes=qs.get("node", [])[:30],
                name_filter=name_filter,
                top=top,
                max_factor=int(qs.get("max_factor", ["0"])[0]),
                sort_by=sort_by,
                duration=duration,
                allow_live_switch=allow_live,
                up_only=up_only,
                down_only=qs.get("down_only") == ["1"],
                on_event=on_event,
                cancel_event=cancel_ev,
                **_test_sizes(qs.get("economy") == ["1"]),
            )
        except ctl.CtlError as exc:
            self._sse_send("error", {"error": str(exc)})
        except Exception as exc:
            self._sse_send("error", {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            with _batch_lock:
                _batch_running = False
                _batch_cancel = None
