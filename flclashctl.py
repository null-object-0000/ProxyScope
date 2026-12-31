"""FlClash adapter for measurement, route verification and profile activation."""

from __future__ import annotations

import argparse

import fcntl

import http.client

import json

import os

import re

import shutil

import signal

import ssl

import subprocess

import sys

import threading

import time

import urllib.error

import urllib.parse

import urllib.request

from concurrent.futures import ThreadPoolExecutor

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import flclash_history as history

DATA_DIR = Path(
    os.environ.get("FLCLASH_DATA_DIR", Path.home() / ".local/share/com.follow.clash")
)

LOCK_FILE = DATA_DIR / "FlClash.lock"

PREFS_FILE = DATA_DIR / "shared_preferences.json"

DB_FILE = DATA_DIR / "database.sqlite"

CONFIG_YAML = DATA_DIR / "config.yaml"

INSTALL_DIR = Path(os.environ.get("FLCLASH_INSTALL_DIR", "/opt/FlClash"))

APP_BIN = INSTALL_DIR / "FlClash"

CORE_BIN = INSTALL_DIR / "FlClashCore"

API_BASE_ENV = os.environ.get("FLCLASH_API", "").strip()

API_SECRET_ENV = os.environ.get("FLCLASH_SECRET", "").strip()

DEFAULT_TEST_URL = "https://www.gstatic.com/generate_204"

DEFAULT_SPEED_HOST = "speed.cloudflare.com"

SPEEDTEST_PROBE_GROUP = os.environ.get("FLCLASH_SPEED_GROUP", "⚡ 测速专用")

INFO_NODE_RE = re.compile(
    r"(剩余流量|套餐到期|距离下次重置|官网|过滤掉|过期时间|重置剩余|到期时间|Traffic|Expire)",
    re.IGNORECASE,
)

_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

APP_START_TIMEOUT = 30.0

APP_STOP_TIMEOUT = 15.0

CORE_START_TIMEOUT = 30.0


class CtlError(Exception):
    """面向用户的、可直接打印的错误。"""


_JSON_MODE = False

_QUIET = False


class quiet:
    """抑制块内所有 emit 输出。

    重启类命令内部要复用 cmd_app_stop / cmd_app_start，而这两个函数各自会 emit 一次。
    若直接调用，--json 模式下 stdout 上会并排出现多个 JSON 文档，调用方 json.loads
    直接失败（本机实测 core restart 输出 3 个文档）。只有最外层命令才该输出结果。
    """

    def __enter__(self):
        global _QUIET
        self._prev = _QUIET
        _QUIET = True

    def __exit__(self, *_exc):
        global _QUIET
        _QUIET = self._prev
        return False


def emit(payload: dict, lines: list[str] | None = None) -> None:
    """统一输出：--json 时打印 JSON，否则打印人类可读文本。quiet 块内静默。"""
    if _QUIET:
        return
    if _JSON_MODE:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for line in lines or []:
            print(line)


def _lock_is_held(path: Path) -> bool:
    """用 POSIX 记录锁判断 FlClash 是否持有单实例锁。

    Dart 的 RandomAccessFile.lock() 在 Linux 上走 fcntl(F_SETLK)，
    与 Python 的 fcntl.flock()（BSD flock）在内核中互不干扰，
    必须用 fcntl.lockf() 才能探测到。
    """
    try:
        with open(path, "a+") as handle:
            try:
                fcntl.lockf(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            except OSError:
                return False
            else:
                fcntl.lockf(handle.fileno(), fcntl.LOCK_UN)
                return False
    except FileNotFoundError:
        return False


def _pids_matching(
    exact_name: str | None = None, cmdline_contains: str | None = None
) -> list[int]:
    """遍历 /proc 查找进程，避免依赖 pgrep。"""
    found: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except (OSError, PermissionError):
            continue
        if not raw:
            continue
        argv = raw.split(b"\0")
        argv0 = argv[0].decode("utf-8", "replace")
        if exact_name is not None and os.path.basename(argv0) == exact_name:
            found.append(int(entry.name))
        elif cmdline_contains is not None and cmdline_contains in raw.decode(
            "utf-8", "replace"
        ):
            found.append(int(entry.name))
    return sorted(found)


def app_pid() -> int | None:
    pids = _pids_matching(exact_name="FlClash")
    return pids[0] if pids else None


def core_pid() -> int | None:
    pids = _pids_matching(exact_name="FlClashCore")
    return pids[0] if pids else None


def app_running() -> bool:
    return app_pid() is not None or _lock_is_held(LOCK_FILE)


def _read_prefs() -> dict:
    if not PREFS_FILE.exists():
        raise CtlError(f"找不到偏好文件：{PREFS_FILE}")
    with open(PREFS_FILE, encoding="utf-8") as handle:
        return json.load(handle)


def _read_app_config() -> dict:
    """flutter.config 是一个被转义的 JSON 字符串，这里解出内层对象。"""
    outer = _read_prefs()
    inner = outer.get("flutter.config")
    if not isinstance(inner, str):
        raise CtlError("shared_preferences.json 中缺少 flutter.config")
    return json.loads(inner)


def _write_app_config(mutate) -> None:
    """在 App 停止的前提下，原子地修改 flutter.config。

    修改前会备份；App 运行时禁止调用，否则会被 App 的落盘覆盖。
    """
    if app_running():
        raise CtlError(
            "FlClash 正在运行，修改配置会被其覆写。请先执行 `flclashctl app stop`。"
        )
    outer = _read_prefs()
    config = json.loads(outer["flutter.config"])
    mutate(config)
    outer["flutter.config"] = json.dumps(
        config, ensure_ascii=False, separators=(",", ":")
    )

    # 滚动单份备份：每次写入前保存上一次的已知良好状态，避免频繁重启堆积文件
    backup = PREFS_FILE.with_name(PREFS_FILE.name + ".flclashctl.bak")
    shutil.copy2(PREFS_FILE, backup)
    backup.chmod(0o600)

    tmp = PREFS_FILE.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(outer, handle, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, PREFS_FILE)
    # 与 App 自身一致：文件属主可读写
    os.chmod(PREFS_FILE, 0o600)


def _wait_for_core(
    timeout: float = CORE_START_TIMEOUT, exclude: int | None = None
) -> int | None:
    """等内核进程出现。App 拿到单实例锁只代表进程起来了，
    bootstrap 之后才会 Process.start 出 FlClashCore，实测相差约 2-5 秒。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pid = core_pid()
        if pid is not None and pid != exclude:
            return pid
        time.sleep(0.25)
    return core_pid()


def cmd_app_start(args) -> int:
    if app_running():
        emit(
            {
                "running": True,
                "pid": app_pid(),
                "core_pid": core_pid(),
                "changed": False,
            },
            [f"FlClash 已在运行 (pid={app_pid()})"],
        )
        return 0
    if not APP_BIN.exists():
        raise CtlError(f"找不到 FlClash 可执行文件：{APP_BIN}")
    subprocess.Popen(
        [str(APP_BIN)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        cwd=str(Path.home()),
        env={"GDK_BACKEND": "x11", **os.environ},
    )
    deadline = time.monotonic() + APP_START_TIMEOUT
    while time.monotonic() < deadline:
        if app_running():
            break
        time.sleep(0.25)
    else:
        raise CtlError(f"启动超时（{APP_START_TIMEOUT:.0f}s）：FlClash 未获得单实例锁")
    core = _wait_for_core()
    # autoRun 为真时 App 会自己把代理拉起来，那就等到真的能用再返回，
    # 否则调用方拿到「已启动」后立刻发请求会撞上内核初始化的空窗（实测约 3 秒）。
    proxy_ready = None
    if _autorun_enabled():
        proxy_ready = _wait_for_proxy(_proxy_port())
    emit(
        {
            "running": True,
            "pid": app_pid(),
            "core_pid": core,
            "proxy_functional": proxy_ready,
            "changed": True,
        },
        [
            f"FlClash 已启动 (pid={app_pid()})"
            + (f"，内核 pid={core}" if core else "，内核未就绪")
            + (
                ""
                if proxy_ready is None
                else ("，代理可用" if proxy_ready else "，代理不可用")
            )
        ],
    )
    return 0


def cmd_app_stop(args) -> int:
    pid = app_pid()
    if pid is None:
        emit({"running": False, "changed": False}, ["FlClash 未在运行"])
        return 0
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + APP_STOP_TIMEOUT
    while time.monotonic() < deadline:
        if app_pid() is None:
            break
        time.sleep(0.2)
    else:
        os.kill(pid, signal.SIGKILL)
        time.sleep(0.5)

    # 内核是 App 的子进程，靠 IPC socket 断开感知退出；给它一点时间。
    core_deadline = time.monotonic() + 5.0
    while time.monotonic() < core_deadline and core_pid() is not None:
        time.sleep(0.2)

    emit(
        {"running": app_running(), "core": core_pid(), "changed": True},
        [f"FlClash 已退出 (pid={pid})，内核={core_pid() or '已退出'}"],
    )
    return 0


def _desktop_backend() -> str:
    """复刻 plugins/proxy/lib/src/linux_proxy.dart 的后端选择。"""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "")
    tags = {t.strip().upper() for t in desktop.split(":") if t.strip()}
    if "KDE" in tags:
        return "kde"
    if "MATE" in tags:
        return "mate"
    if tags & {"GNOME", "CINNAMON", "BUDGIE", "UNITY"}:
        return "gnome"
    return (
        "kde"
        if shutil.which("kwriteconfig6") or shutil.which("kwriteconfig5")
        else "gnome"
    )


def _schema(backend: str) -> str:
    return "org.mate.system.proxy" if backend == "mate" else "org.gnome.system.proxy"


def _kde_writer() -> str:
    return "kwriteconfig6" if shutil.which("kwriteconfig6") else "kwriteconfig5"


def _proxy_port() -> int:
    try:
        return int(
            _read_app_config().get("patchClashConfig", {}).get("mixed-port", 7890)
        )
    except (CtlError, TypeError, ValueError):
        return 7890


def _system_proxy_state() -> str:
    backend = _desktop_backend()
    if backend == "kde":
        result = subprocess.run(
            [
                _kde_writer(),
                "--file",
                str(Path.home() / ".config/kioslaverc"),
                "--group",
                "Proxy Settings",
                "--key",
                "ProxyType",
            ],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            return "unknown"
        return "manual" if result.stdout.strip() == "1" else "none"
    result = subprocess.run(
        ["gsettings", "get", _schema(backend), "mode"], capture_output=True, text=True
    )
    return result.stdout.strip().strip("'") if result.returncode == 0 else "unknown"


def _proxy_functional(port: int, timeout: float = 6.0) -> bool:
    """真的发一个 HTTP 请求穿过代理，确认内核隧道已接好。

    只探端口是否 listen 是不够的：用 PATCH /configs 把 mixed-port 打开时端口确实会
    listen，但监听器并没有接到 tunnel.Tunnel 上（FlClash 的 isRunning 门控着
    core/common.go 的 updateListeners），连接会被内核立刻重置。
    本机实测：PATCH 后 curl 报 HTTP 000 / "连接被对方重置"，而走 App 自己的
    handleStartListener 才真正可用。所以健康检查必须发真实请求。
    """
    import socket

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
            sock.sendall(
                b"GET http://www.gstatic.com/generate_204 HTTP/1.1\r\n"
                b"Host: www.gstatic.com\r\nConnection: close\r\n\r\n"
            )
            sock.settimeout(timeout)
            head = sock.recv(64)
        return head.startswith(b"HTTP/1.") and b"204" in head.split(b"\r\n")[0]
    except OSError:
        return False


def _set_autorun(value: bool) -> None:
    def mutate(config: dict) -> None:
        config.setdefault("appSettingProps", {})["autoRun"] = value

    _write_app_config(mutate)


def _autorun_enabled() -> bool:
    try:
        return bool(_read_app_config().get("appSettingProps", {}).get("autoRun"))
    except CtlError:
        return False


def _wait_for_proxy(port: int, timeout: float = 30.0) -> bool:
    """等内核把隧道接好。进程出现（实测 ~1.8s）≠ 代理可用（实测 ~2.9s），
    必须等真实请求通得过，否则重启后会短暂误报失败。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _proxy_functional(port, timeout=3.0):
            return True
        time.sleep(0.5)
    return False


def _restart_with(mutate):
    """Restart only to apply an explicitly requested profile change."""
    if not app_running() or not APP_BIN.is_file():
        raise CtlError("FlClash 未运行或路径无效")
    was_on = _proxy_functional(_proxy_port())
    with quiet():
        cmd_app_stop(None)
        try:
            if was_on and not _autorun_enabled():
                _set_autorun(True)
            mutate()
        finally:
            cmd_app_start(None)
        if was_on:
            _wait_for_proxy(_proxy_port())
    return was_on


def _profiles_from_db() -> list[dict]:
    import sqlite3

    if not DB_FILE.exists():
        raise CtlError(f"找不到数据库：{DB_FILE}")
    # 只读打开是安全的：rollback-journal 模式（非 WAL），无加密、无校验和，
    # 即使 App 正在运行也不受影响。注意 order 是 SQL 关键字，必须加引号。
    con = sqlite3.connect(f"file:{DB_FILE}?mode=ro", uri=True)
    try:
        cur = con.cursor()
        cur.execute("SELECT id, label, NULL, auto_update, [order] FROM profiles")
        rows = cur.fetchall()
    finally:
        con.close()
    # 与 profilesDao.query() 一致：order NULLS LAST，然后 id ASC
    rows.sort(key=lambda r: (r[4] is None, r[4] if r[4] is not None else 0, r[0]))
    return [
        {
            "id": r[0],
            "label": r[1],
            "auto_update": bool(r[3]),
            "order": r[4],
            "has_yaml": (DATA_DIR / "profiles" / f"{r[0]}.yaml").exists(),
        }
        for r in rows
    ]


def _current_profile_id() -> int | None:
    value = _read_app_config().get("currentProfileId")
    return value if isinstance(value, int) else None


def _resolve_profile(token: str) -> int:
    profiles = _profiles_from_db()
    if token.isdigit():
        pid = int(token)
        if any(p["id"] == pid for p in profiles):
            return pid
        raise CtlError(f"没有 id={pid} 的配置")
    exact = [p for p in profiles if p["label"] == token]
    if len(exact) == 1:
        return exact[0]["id"]
    partial = [p for p in profiles if token.lower() in p["label"].lower()]
    if len(partial) == 1:
        return partial[0]["id"]
    if not partial:
        raise CtlError(f"没有匹配 {token!r} 的配置")
    raise CtlError(
        f"{token!r} 匹配到多个配置，请用 id："
        + ", ".join(str(p["id"]) for p in partial)
    )


def cmd_profile_use(args) -> int:
    target = _resolve_profile(args.profile)
    if target == _current_profile_id():
        emit(
            {"current": target, "changed": False},
            [f"已经是当前配置 ({target})，无需切换"],
        )
        return 0

    # 目标配置必须有 profiles/<id>.yaml，否则 _core.getConfig 会抛 empty_result，
    # 而 FlClash 的设计是「被拒的配置保持选中」，会把 App 卡在一个不可用状态。
    target_yaml = DATA_DIR / "profiles" / f"{target}.yaml"
    if not target_yaml.exists():
        raise CtlError(
            f"配置 {target} 缺少 {target_yaml.name}，切换会导致 FlClash 加载失败"
            f"（且被拒后仍会保持选中）。请先在 FlClash 里更新该配置。"
        )

    was_running = app_running()
    proxy_restored = _restart_with(
        lambda: _write_app_config(
            lambda c: c.__setitem__("currentProfileId", int(target))
        )
    )
    emit(
        {
            "current": target,
            "changed": True,
            "restarted": was_running,
            "proxy_restored": proxy_restored,
        },
        [f"已切换到配置 {target}" + ("（FlClash 已重启）" if was_running else "")],
    )
    return 0


def _api_base() -> str:
    if API_BASE_ENV:
        return API_BASE_ENV.rstrip("/")
    try:
        ctrl = (
            _read_app_config().get("patchClashConfig", {}).get("external-controller")
            or ""
        ).strip()
    except CtlError:
        ctrl = ""
    if not ctrl:
        return "http://127.0.0.1:9090"
    if ctrl.startswith(":"):
        ctrl = "127.0.0.1" + ctrl
    if not ctrl.startswith(("http://", "https://")):
        ctrl = "http://" + ctrl
    return ctrl.rstrip("/")


def _api_secret() -> str:
    if API_SECRET_ENV:
        return API_SECRET_ENV
    try:
        secret = _read_app_config().get("patchClashConfig", {}).get("secret")
        return str(secret) if secret else ""
    except CtlError:
        return ""


def _api_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers: dict[str, str] = {}
    secret = _api_secret()
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    if extra:
        headers.update(extra)
    return headers


def _api_reachable(timeout: float = 2.0) -> bool:
    try:
        _api_get("/version", timeout=timeout)
        return True
    except CtlError:
        return False


def _api_get(path: str, timeout: float = 10.0):
    base = _api_base()
    url = base + path
    req = urllib.request.Request(url, headers=_api_headers())
    try:
        with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise CtlError(
            f"API {path} -> HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CtlError(
            f"无法连接 {base}{path}（{exc}）。请先执行 `flclashctl api on` 开启控制端口。"
        )


def _api_open_stream(path: str, timeout: float = 15.0):
    base = _api_base()
    url = base + path
    req = urllib.request.Request(url, headers=_api_headers())
    try:
        return _LOCAL_OPENER.open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise CtlError(
            f"API {path} -> HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CtlError(f"无法连接 {base}{path}（{exc}）。请先确认控制端口可达。")


def _api_put(path: str, payload: dict, timeout: float = 10.0) -> None:
    base = _api_base()
    url = base + path
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="PUT",
        headers=_api_headers({"Content-Type": "application/json"}),
    )
    try:
        with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        raise CtlError(
            f"API PUT {path} -> HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CtlError(f"无法连接 {base}{path}（{exc}）")


def _api_delete(path: str, timeout: float = 10.0) -> None:
    base = _api_base()
    url = base + path
    req = urllib.request.Request(url, method="DELETE", headers=_api_headers())
    try:
        with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
            resp.read()
    except urllib.error.HTTPError as exc:
        raise CtlError(
            f"API DELETE {path} -> HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}"
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise CtlError(f"无法连接 {base}{path}（{exc}）")


GROUP_TYPES = {"Selector", "URLTest", "Fallback", "LoadBalance", "Relay"}

META_PROXY_TYPES = GROUP_TYPES | {
    "Direct",
    "Reject",
    "RejectDrop",
    "Compatible",
    "Pass",
}

META_PROXY_NAMES = {"DIRECT", "REJECT", "COMPATIBLE", "PASS"}


def _resolve_leaf_node(proxies: dict, name: str) -> list[str]:
    """沿策略组逐层展开到叶子节点，返回链路列表 [group, ..., leaf]。"""
    chain: list[str] = []
    cur = name
    seen: set[str] = set()
    while cur and cur not in seen:
        seen.add(cur)
        chain.append(cur)
        info = proxies.get(cur)
        if not info or info.get("type") not in GROUP_TYPES:
            break
        nxt = info.get("now")
        if not nxt or nxt == cur:
            break
        cur = nxt
    return chain


def _is_real_node(proxies: dict, name: str) -> bool:
    if name in META_PROXY_NAMES or INFO_NODE_RE.search(name):
        return False
    info = proxies.get(name) or {}
    return info.get("type") not in META_PROXY_TYPES


def probe_group_status(
    probe_group: str = SPEEDTEST_PROBE_GROUP, host: str = DEFAULT_SPEED_HOST
) -> dict:
    """检查无损测速探针组是否存在且规则已将测速域名路由到该组。"""
    try:
        proxies = _proxies()
    except CtlError:
        return {
            "ready": False,
            "group": probe_group,
            "exists": False,
            "rule_matched": False,
            "now": None,
        }
    g = proxies.get(probe_group)
    exists = bool(g and g.get("type") == "Selector")
    rule_matched = False
    if exists:
        try:
            rules = _api_get("/rules").get("rules") or []
            host_low = host.lower()
            for r in rules:
                rtype = (r.get("type") or "").lower()
                payload = (r.get("payload") or "").lower()
                target = r.get("proxy") or ""
                if target != probe_group:
                    continue
                if rtype == "domain" and payload == host_low:
                    rule_matched = True
                    break
                if rtype == "domainsuffix" and (
                    host_low == payload or host_low.endswith("." + payload)
                ):
                    rule_matched = True
                    break
        except CtlError:
            pass
    return {
        "ready": exists and rule_matched,
        "group": probe_group,
        "exists": exists,
        "rule_matched": rule_matched,
        "now": g.get("now") if exists else None,
        "members_count": len(g.get("all") or []) if exists else 0,
    }


def _proxies() -> dict:
    return _api_get("/proxies").get("proxies", {})


def _groups(proxies: dict) -> dict[str, dict]:
    return {n: p for n, p in proxies.items() if p.get("type") in GROUP_TYPES}


def _delay_one(name: str, url: str, timeout_ms: int) -> dict:
    path = (
        f"/proxies/{urllib.parse.quote(name, safe='')}/delay?"
        + urllib.parse.urlencode({"timeout": timeout_ms, "url": url})
    )
    try:
        data = _api_get(path, timeout=timeout_ms / 1000 + 5)
        return {"name": name, "delay": data.get("delay"), "ok": True}
    except CtlError as exc:
        return {"name": name, "delay": None, "ok": False, "error": str(exc)[:160]}


def snapshot_connections(
    prev_map: dict[str, tuple[int, int]] | None = None,
    dt: float = 0.0,
) -> tuple[dict, dict[str, tuple[int, int]]]:
    data = _api_get("/connections")
    raw_conns = data.get("connections") or []
    cur_map: dict[str, tuple[int, int]] = {}
    items: list[dict] = []

    for c in raw_conns:
        cid = str(c.get("id") or "")
        up = int(c.get("upload") or 0)
        down = int(c.get("download") or 0)
        cur_map[cid] = (up, down)
        up_rate = 0.0
        down_rate = 0.0
        if prev_map is not None and dt > 0 and cid in prev_map:
            p_up, p_down = prev_map[cid]
            up_rate = max(0.0, (up - p_up) / dt)
            down_rate = max(0.0, (down - p_down) / dt)
        meta = c.get("metadata") or {}
        host = (
            meta.get("host")
            or meta.get("sniffHost")
            or meta.get("destinationIP")
            or "-"
        )
        dst_port = meta.get("destinationPort") or ""
        chains = c.get("chains") or []
        items.append(
            {
                "id": cid,
                "host": host,
                "port": str(dst_port),
                "network": meta.get("network") or "",
                "source_port": str(meta.get("sourcePort") or ""),
                "process": meta.get("process") or "",
                "chains": chains,
                "node": chains[0] if chains else "-",
                "rule": c.get("rule") or "",
                "rule_payload": c.get("rulePayload") or "",
                "upload": up,
                "download": down,
                "up_rate": round(up_rate, 1),
                "down_rate": round(down_rate, 1),
                "start": c.get("start") or "",
            }
        )

    result = {
        "active": len(items),
        "upload_total": int(data.get("uploadTotal") or 0),
        "download_total": int(data.get("downloadTotal") or 0),
        "connections": items,
    }
    return result, cur_map


def _find_connection_chain(local_port: int | None, host: str) -> dict | None:
    try:
        data = _api_get("/connections", timeout=3.0)
    except CtlError:
        return None
    conns = data.get("connections") or []
    host_low = host.lower()
    if local_port is not None:
        lp = str(local_port)
        for c in conns:
            meta = c.get("metadata") or {}
            if (
                str(meta.get("sourcePort") or "") == lp
                and (meta.get("host") or host).lower() == host_low
            ):
                chains = c.get("chains") or []
                return {
                    "chains": chains,
                    "node": chains[0] if chains else None,
                    "rule": c.get("rule") or "",
                    "rule_payload": c.get("rulePayload") or "",
                }
        return None
    # 回退：按最近打开的同域名连接匹配
    matched = [
        c
        for c in conns
        if ((c.get("metadata") or {}).get("host") or "").lower() == host_low
    ]
    if matched:
        matched.sort(key=lambda c: c.get("start") or "", reverse=True)
        c = matched[0]
        chains = c.get("chains") or []
        return {
            "chains": chains,
            "node": chains[0] if chains else None,
            "rule": c.get("rule") or "",
            "rule_payload": c.get("rulePayload") or "",
        }
    return None


def _open_proxy_https(
    proxy_port: int, host: str, timeout: float
) -> tuple[http.client.HTTPSConnection, float, int | None]:
    ctx = ssl.create_default_context()
    conn = http.client.HTTPSConnection(
        "127.0.0.1", proxy_port, timeout=timeout, context=ctx
    )
    conn.set_tunnel(host, 443)
    t0 = time.monotonic()
    conn.connect()
    connect_ms = (time.monotonic() - t0) * 1000.0
    local_port = None
    try:
        local_port = conn.sock.getsockname()[1]
    except OSError:
        pass
    return conn, connect_ms, local_port


def _upload_once(
    conn: http.client.HTTPSConnection,
    size_bytes: int,
    path: str = "/__up",
    cancel_event: threading.Event | None = None,
) -> tuple[int, float, int]:
    chunk = b"\0" * 65536
    t0 = time.monotonic()
    conn.putrequest("POST", path)
    conn.putheader("Content-Type", "application/octet-stream")
    conn.putheader("Content-Length", str(size_bytes))
    conn.putheader("User-Agent", "flclashctl/2.0")
    conn.endheaders()

    sent = 0
    while sent < size_bytes:
        if cancel_event and cancel_event.is_set():
            raise InterruptedError("cancelled")
        n = min(len(chunk), size_bytes - sent)
        conn.send(chunk if n == len(chunk) else chunk[:n])
        sent += n

    resp = conn.getresponse()
    resp.read()
    elapsed = max(time.monotonic() - t0, 1e-6)
    return sent, elapsed, resp.status


def measure_bandwidth(
    proxy_port: int | None = None,
    host: str = DEFAULT_SPEED_HOST,
    down_mb: float | None = None,
    up_mb: float | None = None,
    duration: float = 4.0,
    timeout: float = 15.0,
    up_only: bool = False,
    down_only: bool = False,
    cancel_event: threading.Event | None = None,
) -> dict:
    """经 FlClash mixed-port 实测下载 + 上传带宽与建连延迟，并自动识别命中的代理链路。"""
    port = proxy_port or _proxy_port()
    profile = _current_profile_id()
    result: dict = {
        "ok": False,
        "host": host,
        "proxy_port": port,
        "node": None,
        "chains": [],
        "rule": None,
        "connect_ms": None,
        "ttfb_ms": None,
        "down_bps": None,
        "down_bytes": 0,
        "down_elapsed_s": None,
        "up_bps": None,
        "up_bytes": 0,
        "probe_bytes": 0,
        "up_elapsed_s": None,
        "error": None,
    }

    conn: http.client.HTTPSConnection | None = None
    try:
        conn, connect_ms, local_port = _open_proxy_https(port, host, timeout)
        result["connect_ms"] = round(connect_ms, 1)
        chain_info = _find_connection_chain(local_port, host)
        if chain_info:
            result["chains"] = chain_info["chains"]
            result["node"] = chain_info["node"]
            result["rule"] = chain_info["rule"]

        import health, budget, math

        mb = (0 if up_only else (down_mb or 4)) + (0 if down_only else (up_mb or 4.125))
        health.reserve(
            math.ceil(budget.cost(result.get("node") or "") * mb / 0.75), "手动或巡检"
        )
        # --- 下载测速 ---
        if not up_only:
            max_down_bytes = int(
                (down_mb if down_mb is not None else 4.0) * 1024 * 1024
            )
            max_down_bytes = max(65536, max_down_bytes)
            t_req = time.monotonic()
            conn.request(
                "GET",
                f"/__down?bytes={max_down_bytes}",
                headers={"User-Agent": "flclashctl/2.0"},
            )
            resp = conn.getresponse()
            ttfb_ms = (time.monotonic() - t_req) * 1000.0
            result["ttfb_ms"] = round(ttfb_ms, 1)
            if resp.status >= 400:
                raise RuntimeError(f"下载测速返回 HTTP {resp.status}")

            t_body = time.monotonic()
            got = 0
            stopped_early = False
            while True:
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("cancelled")
                buf = resp.read(65536)
                if not buf:
                    break
                got += len(buf)
                if down_mb is None and (time.monotonic() - t_body) >= duration:
                    stopped_early = True
                    break
            down_elapsed = max(time.monotonic() - t_body, 1e-6)
            result["down_bytes"] = got
            result["down_elapsed_s"] = round(down_elapsed, 3)
            result["down_bps"] = round(got / down_elapsed, 1)

            if not result["chains"]:
                chain_info = _find_connection_chain(local_port, host)
                if chain_info:
                    result["chains"] = chain_info["chains"]
                    result["node"] = chain_info["node"]
                    result["rule"] = chain_info["rule"]

            if stopped_early:
                conn.close()
                conn = None

        # --- 上传测速（端到端计入响应确认，避免内核发送缓冲虚标）---
        if not down_only:
            if conn is None or conn.sock is None:
                conn, c2_ms, local_port = _open_proxy_https(port, host, timeout)
                if result["connect_ms"] is None:
                    result["connect_ms"] = round(c2_ms, 1)
                info = _find_connection_chain(local_port, host)
                if not info or info["node"] != result["node"]:
                    raise RuntimeError("上传与下载路径不一致，已跳过记录")

            if up_mb is not None:
                target_up = max(65536, int(up_mb * 1024 * 1024))
                sent, up_elapsed, status = _upload_once(
                    conn, target_up, cancel_event=cancel_event
                )
                if status >= 400:
                    raise RuntimeError(f"上传测速返回 HTTP {status}")
            else:
                # 自适应探测：先发 128 KB 探测，慢速链路（<= ~85 KB/s）直接给出准确值不卡超时；
                # 快速链路再发匹配 ~2.5s 传输窗口的载荷测稳态上行带宽。
                probe_size = 131072
                sent, up_elapsed, status = _upload_once(
                    conn, probe_size, cancel_event=cancel_event
                )
                if status >= 400:
                    raise RuntimeError(f"上传探测返回 HTTP {status}")
                if up_elapsed < 1.5:
                    result["probe_bytes"] = sent
                    est_bps = sent / up_elapsed
                    target_up = int(est_bps * min(duration, 2.5))
                    target_up = max(
                        262144,
                        min(4 * 1024 * 1024, (target_up // 65536) * 65536 or 262144),
                    )
                    sent, up_elapsed, status = _upload_once(
                        conn, target_up, cancel_event=cancel_event
                    )
                    if status >= 400:
                        raise RuntimeError(f"上传测速返回 HTTP {status}")

            result["up_bytes"] = sent
            result["up_elapsed_s"] = round(up_elapsed, 3)
            result["up_bps"] = round(sent / up_elapsed, 1)

            if not result["chains"]:
                chain_info = _find_connection_chain(local_port, host)
                if chain_info:
                    result["chains"] = chain_info["chains"]
                    result["node"] = chain_info["node"]
                    result["rule"] = chain_info["rule"]

        result["ok"] = True
    except InterruptedError:
        result["error"] = "cancelled"
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    result["economy"] = down_mb == 0.5 and up_mb == 0.25
    result["payload_bytes"] = (
        result["up_bytes"] + result["probe_bytes"] + result["down_bytes"]
    )
    if result["ok"] and result["node"] and result["node"] not in META_PROXY_NAMES:
        try:
            if profile and profile == _current_profile_id():
                history.record(profile, result)
                result["saved"] = True
        except Exception as exc:
            result["history_error"] = str(exc)
            print(f"测速记录保存失败：{exc}", file=sys.stderr)
    return result


def _detect_live_route_group(host: str = DEFAULT_SPEED_HOST) -> str | None:
    """探测测速域名当前命中的最外层可切换 Selector 组。"""
    proxies = _proxies()
    groups = _groups(proxies)
    port = _proxy_port()
    conn = None
    try:
        conn, _, lp = _open_proxy_https(port, host, timeout=6.0)
        info = _find_connection_chain(lp, host)
        if info and info.get("chains"):
            # chains 顺序为 [leaf_node, parent_group, ..., entry_group]
            for item in info["chains"]:
                if item in groups and groups[item].get("type") == "Selector":
                    return item
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return None


def _sort_speed_results(results: list[dict], sort_by: str) -> list[dict]:
    def key_fn(r: dict):
        ok = 1 if r.get("ok") else 0
        up = float(r.get("up_bps") or 0.0)
        down = float(r.get("down_bps") or 0.0)
        delay = float(r.get("delay_ms") or r.get("connect_ms") or 99999.0)
        if sort_by == "down":
            return (ok, down, up, -delay)
        if sort_by == "delay":
            return (ok, -delay, up, down)
        if sort_by == "score":
            # 综合分：偏重上行可用性（上行 65% + 下行 35%，惩罚高延迟）
            return (ok, up * 0.65 + down * 0.35 - delay * 200.0)
        # 默认按上传带宽降序
        return (ok, up, down, -delay)

    return sorted(results, key=key_fn, reverse=True)


def test_group_current_node(
    group: str,
    host: str = DEFAULT_SPEED_HOST,
    probe_group: str = SPEEDTEST_PROBE_GROUP,
    allow_live_switch: bool = False,
    via_group: str | None = None,
    **measure_kwargs,
) -> dict:
    """准确测指定策略组当前选中节点的真实上下行带宽（优先走无损探针组）。"""
    proxies = _proxies()
    groups = _groups(proxies)
    if group not in groups:
        raise CtlError(f"没有名为 {group!r} 的策略组。可用：" + ", ".join(groups))
    chain = _resolve_leaf_node(proxies, group)
    leaf = chain[-1] if chain else group

    probe = probe_group_status(probe_group, host)
    if probe["ready"]:
        probe_members = proxies.get(probe_group, {}).get("all") or []
        target_sel = (
            leaf
            if leaf in probe_members
            else (group if group in probe_members else None)
        )
        if target_sel:
            prev_now = probe["now"]
            try:
                _api_put(
                    f"/proxies/{urllib.parse.quote(probe_group, safe='')}",
                    {"name": target_sel},
                )
                time.sleep(0.05)
                res = measure_bandwidth(host=host, **measure_kwargs)
                res["tested_group"] = group
                res["tested_node"] = leaf
                res["mode"] = "probe"
                return res
            finally:
                if prev_now:
                    try:
                        _api_put(
                            f"/proxies/{urllib.parse.quote(probe_group, safe='')}",
                            {"name": prev_now},
                        )
                    except CtlError:
                        pass

    # 若测速域名正好经过该组，则直接零切换测速
    live_group = via_group or _detect_live_route_group(host)
    if live_group == group:
        res = measure_bandwidth(host=host, **measure_kwargs)
        res["tested_group"] = group
        res["tested_node"] = leaf
        res["mode"] = "direct-route"
        return res

    if allow_live_switch and live_group and live_group in groups:
        members = groups[live_group].get("all") or []
        if leaf in members:
            prev_now = groups[live_group].get("now")
            try:
                _api_put(
                    f"/proxies/{urllib.parse.quote(live_group, safe='')}",
                    {"name": leaf},
                )
                time.sleep(0.05)
                res = measure_bandwidth(host=host, **measure_kwargs)
                res["tested_group"] = group
                res["tested_node"] = leaf
                res["mode"] = f"live-switch:{live_group}"
                return res
            finally:
                if prev_now:
                    try:
                        _api_put(
                            f"/proxies/{urllib.parse.quote(live_group, safe='')}",
                            {"name": prev_now},
                        )
                    except CtlError:
                        pass

    raise CtlError(
        f"当前测速域名 {host} 走的是 [{live_group or '未知'}]，不是 [{group}]，且无损探针组 '{probe_group}' 尚未生效。"
        f"请先重启 FlClash 使 flclash-overrides 中的 '{probe_group}' 生效，或加 --allow-live-switch 临时借道测速。"
    )


def batch_speedtest(
    group: str | None = None,
    nodes: list[str] | None = None,
    name_filter: str | None = None,
    top: int = 5,
    delay_timeout_ms: int = 3500,
    delay_concurrency: int = 12,
    delay_url: str = DEFAULT_TEST_URL,
    host: str = DEFAULT_SPEED_HOST,
    down_mb: float | None = None,
    up_mb: float | None = None,
    duration: float = 3.5,
    timeout: float = 12.0,
    up_only: bool = False,
    down_only: bool = False,
    sort_by: str = "up",
    probe_group: str = SPEEDTEST_PROBE_GROUP,
    via_group: str | None = None,
    allow_live_switch: bool = False,
    apply_best: bool = False,
    max_factor: int = 0,
    on_event=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """批量测多个节点的真实下载 + 上传带宽。优先使用无损探针组 '⚡ 测速专用'。"""

    def notify(ev_type: str, payload: dict):
        if on_event:
            on_event(ev_type, payload)

    proxies = _proxies()
    groups = _groups(proxies)

    if group and group not in groups:
        raise CtlError(f"没有名为 {group!r} 的策略组。可用：" + ", ".join(groups))

    # 1. 决定切换哪个组来承载测速流量
    probe = probe_group_status(probe_group, host)
    switch_group: str | None = None
    mode = "probe"
    if probe["ready"]:
        switch_group = probe_group
    else:
        if not allow_live_switch:
            raise CtlError(
                f"未检测到已生效的无损测速组 '{probe_group}'（需先将规则加载进 FlClash）。"
                f"批量测速若不走无损探针组会临时切换在用策略组；"
                f"请先重启 FlClash 激活 '{probe_group}'，或显式传 --allow-live-switch 临时切换并自动恢复。"
            )
        switch_group = via_group or _detect_live_route_group(host) or group
        if not switch_group or switch_group not in groups:
            raise CtlError(
                "无法定位用于承载测速流量的 Selector 策略组，请用 --via-group 指定。"
            )
        mode = f"live-switch:{switch_group}"

    switch_members = set(groups[switch_group].get("all") or [])

    # 2. 收集候选节点
    if nodes:
        candidates = []
        for token in nodes:
            if token in switch_members:
                candidates.append(token)
            else:
                matches = [m for m in switch_members if token.lower() in m.lower()]
                if len(matches) == 1:
                    candidates.append(matches[0])
                elif not matches:
                    raise CtlError(f"节点 {token!r} 不在测速承载组 {switch_group!r} 中")
                else:
                    raise CtlError(
                        f"{token!r} 匹配到多个节点：" + ", ".join(matches[:6])
                    )
    else:
        source_group = group or switch_group
        raw_members = groups[source_group].get("all") or []
        candidates = [
            m for m in raw_members if _is_real_node(proxies, m) and m in switch_members
        ]

    if name_filter:
        try:
            rx = re.compile(name_filter, re.IGNORECASE)
        except re.error as exc:
            raise CtlError(f"无效的 --filter 正则 {name_filter!r}：{exc}")
        candidates = [n for n in candidates if rx.search(n)]

    if max_factor:
        # Use only explicitly labelled nodes when the user sets a billing cap.
        marker = re.compile(r"[丨|]\s*(\d+(?:\.\d+)?)\s*[x×]\s*(?:[A-Z]{2})?\s*$", re.I)
        candidates = [
            n
            for n in candidates
            if (m := marker.search(n)) and float(m[1]) <= max_factor
        ]
    candidates = list(dict.fromkeys(candidates))
    if not candidates:
        raise CtlError("筛选后没有可测速的真实节点")

    notify(
        "stage",
        {
            "stage": "delay",
            "total_candidates": len(candidates),
            "mode": mode,
            "switch_group": switch_group,
        },
    )

    # 3. 并发延迟预筛（若显式指定了少量 --nodes 且 <= top 则仅做延迟标注不截断）
    delay_map: dict[str, int | None] = {}
    with ThreadPoolExecutor(max_workers=delay_concurrency) as pool:
        delay_results = list(
            pool.map(lambda n: _delay_one(n, delay_url, delay_timeout_ms), candidates)
        )

    ok_delays = []
    for r in delay_results:
        d = (
            r["delay"]
            if (r["ok"] and isinstance(r["delay"], int) and r["delay"] > 0)
            else None
        )
        delay_map[r["name"]] = d
        if d is not None:
            ok_delays.append((d, r["name"]))
    ok_delays.sort(key=lambda pair: pair[0])

    if nodes:
        selected = candidates
    else:
        if not ok_delays:
            raise CtlError(
                f"延迟预筛全部超时（共 {len(candidates)} 个候选节点），请放宽 --filter 或检查订阅。"
            )
        selected = [name for _, name in ok_delays[: max(1, top)]]

    notify(
        "selected",
        {
            "mode": mode,
            "switch_group": switch_group,
            "total_candidates": len(candidates),
            "delay_ok": len(ok_delays),
            "selected": [{"name": n, "delay_ms": delay_map.get(n)} for n in selected],
        },
    )

    # 4. 逐个节点实测下载 + 上传带宽，确保 finally 必然恢复原节点
    prev_now = groups[switch_group].get("now")
    results: list[dict] = []
    cancelled = False
    try:
        for idx, node_name in enumerate(selected, 1):
            if cancel_event and cancel_event.is_set():
                cancelled = True
                break
            notify(
                "testing",
                {
                    "index": idx,
                    "total": len(selected),
                    "node": node_name,
                    "delay_ms": delay_map.get(node_name),
                },
            )
            _api_put(
                f"/proxies/{urllib.parse.quote(switch_group, safe='')}",
                {"name": node_name},
            )
            time.sleep(0.06)
            m = measure_bandwidth(
                host=host,
                down_mb=down_mb,
                up_mb=up_mb,
                duration=duration,
                timeout=timeout,
                up_only=up_only,
                down_only=down_only,
                cancel_event=cancel_event,
            )
            if m["ok"] and m["node"] != node_name:
                m.update(ok=False, error="实际出口与指定节点不符")
            m["requested_node"] = node_name
            m["delay_ms"] = delay_map.get(node_name)
            if m.get("error") == "cancelled":
                cancelled = True
                break
            results.append(m)
            notify("result", {"index": idx, "total": len(selected), "item": m})
            if "预算" in str(m.get("error")):
                cancelled = True
                break
    finally:
        if prev_now:
            try:
                _api_put(
                    f"/proxies/{urllib.parse.quote(switch_group, safe='')}",
                    {"name": prev_now},
                )
            except CtlError:
                pass

    ranked = _sort_speed_results(results, sort_by)
    best = ranked[0] if ranked and ranked[0].get("ok") else None

    applied = False
    applied_group = None
    if apply_best and best and not cancelled:
        target_group = group or switch_group
        if target_group == probe_group:
            raise CtlError(
                "使用 --apply 时请通过 -g 指定要切换的目标业务策略组（如 -g '🧲 海外AI'）。"
            )
        target_node = best["requested_node"]
        _api_put(
            f"/proxies/{urllib.parse.quote(target_group, safe='')}",
            {"name": target_node},
        )
        applied = True
        applied_group = target_group

    summary = {
        "mode": mode,
        "switch_group": switch_group,
        "target_group": group,
        "host": host,
        "sort_by": sort_by,
        "cancelled": cancelled,
        "total_candidates": len(candidates),
        "delay_ok": len(ok_delays),
        "tested": len(results),
        "best": best,
        "applied": applied,
        "applied_group": applied_group,
        "results": ranked,
    }
    notify("done", summary)
    return summary


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    parser.add_argument("target", choices=["profile"])
    parser.add_argument("action", choices=["use"])
    parser.add_argument("profile", type=int)
    args = parser.parse_args(argv)
    args.profile = str(args.profile)
    return cmd_profile_use(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
