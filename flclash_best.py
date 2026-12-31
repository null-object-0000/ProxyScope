import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
import yaml
import flclashctl as ctl
import flclash_routes as routes
import flclash_history as history

import health, stages
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import http.client
import tournament
import budget

job = {}
mutex = threading.Lock()


def candidates(profile, role):
    path = ctl.DATA_DIR / "profiles" / f"{profile['id']}.yaml"
    doc = yaml.safe_load(path.read_bytes())
    groups = {g["name"]: g for g in doc["proxy-groups"]}
    name = None
    for rule in doc.get("rules", []):
        tokens = [v.strip() for v in rule.split(",")]
        if tokens[0] in ("MATCH", "FINAL"):
            if role == "default":
                name = tokens[1]
            break
        if (
            role != "default"
            and tokens[0] in ("DOMAIN", "DOMAIN-SUFFIX", "DOMAIN-KEYWORD")
            and (
                (
                    tokens[0] == "DOMAIN-KEYWORD"
                    and tokens[1].lower() in health.HOSTS[role]
                )
                or tokens[1].lower() == health.HOSTS[role]
                or (
                    tokens[0] == "DOMAIN-SUFFIX"
                    and health.HOSTS[role].endswith("." + tokens[1].lower())
                )
            )
        ):
            name = tokens[2]
            break
    group = groups.get(name, {})
    if role == "default":
        children = [
            groups[v]
            for v in group.get("proxies", [])
            if v in groups and groups[v].get("type") == "select"
        ]
        if children and not any(
            n["name"] in group.get("proxies", []) for n in doc.get("proxies", [])
        ):
            group = children[0]
    if group.get("type") != "select":
        return []
    return [
        n
        for n in doc["proxies"]
        if n["name"] in group["proxies"]
        and not ctl.INFO_NODE_RE.search(n["name"])
        and "dialer-proxy" not in n
    ]


def select_profile(pid):
    if not ctl.app_running():
        raise RuntimeError("FlClash 未运行")
    if ctl._current_profile_id() != pid:
        # Keep the restarted GUI separate from the dashboard's systemd unit.
        result = subprocess.run(
            [
                "systemd-run",
                "--user",
                "--quiet",
                "--collect",
                "--property=ExitType=cgroup",
                sys.executable,
                *(
                    ["--adapter-cli"]
                    if getattr(sys, "frozen", False)
                    else [str(Path(ctl.__file__).resolve())]
                ),
                "--json",
                "profile",
                "use",
                str(pid),
            ],
            capture_output=True,
            timeout=10,
        )
        if result.returncode:
            raise RuntimeError("无法启动配置切换")
    for _ in range(65):
        if ctl._current_profile_id() == pid and ctl._api_reachable() and ctl.core_pid():
            return
        time.sleep(0.5)
    raise RuntimeError("配置启动超时")


def selectors():
    return {
        n: g["now"]
        for n, g in ctl._groups(ctl._proxies()).items()
        if g["type"] == "Selector" and g.get("now")
    }


def apply(best, role, old, previous):
    if ctl._current_profile_id() != old or selectors() != previous:
        raise RuntimeError("原配置或选择已变化，请重新选优")
    pid = int(best["profile"])
    try:
        select_profile(pid)
        proxies = ctl._proxies()
        scope = routes.scopes(proxies, health.HOSTS[role])
        name = scope["default" if role == "default" else "ai"]
        if not name or (
            role != "default" and name in (scope["default"], scope["catchAll"])
        ):
            raise RuntimeError("无独立目标组")
        routes.switch(dict(group=name, node=best["node"], profile=str(pid)))
        host = health.HOSTS[role]
        conn, _, port = ctl._open_proxy_https(ctl._proxy_port(), host, 7)
        try:
            observed = (ctl._find_connection_chain(port, host) or {}).get("chains", [])
        finally:
            conn.close()
        if not observed or observed[0] != best["node"] or name not in observed:
            raise RuntimeError("出口验证失败")
        return "已应用并核验 · " + best["label"] + " / " + name + " → " + best["node"]
    except Exception:
        try:
            select_profile(old)
            current = selectors()
            for n, v in previous.items():
                if current.get(n) != v:
                    routes.put(n, v)
            if selectors() != previous or not ctl._proxy_functional(ctl._proxy_port()):
                raise RuntimeError()
        except Exception:
            raise RuntimeError("应用失败，未能确认恢复状态，请检查 FlClash")
        raise RuntimeError("应用未通过核验，已恢复原配置和选择")


stop = threading.Event()
MODES = ("latency", "quick", "smart", "deep")
METRICS = ("up", "down", "delay", "coding", "video", "game", "web", "file", "value")


def validate(body):
    role = body.get("role", "ai")
    mode = body.get("mode", "quick")
    metric = body.get("metric", "up")
    size = body.get("budget", 4.5)
    if (
        type(size) not in (int, float)
        or not 0.125 <= size <= 16384
        or role not in health.HOSTS
        or mode not in MODES
        or metric not in METRICS
    ):
        raise ctl.CtlError("选优参数无效")
    if mode == "latency" and body.get("auto"):
        raise ctl.CtlError("仅测延迟时不允许切换")
    pid = body.get("profile", "")
    node = body.get("node", "")
    if not isinstance(pid, str) or not isinstance(node, str) or (node and not pid):
        raise ctl.CtlError("无效候选")
    return (
        role,
        mode,
        metric,
        min(int(size * budget.MIB), health.remaining()),
        pid,
        node,
    )


def plan(role, mode, metric, limit, target="", node=""):
    pools, labels = {}, {}
    for p in ctl._profiles_from_db():
        pid = p["id"]
        if target and str(pid) != target:
            continue
        labels[pid] = p["label"]
        try:
            saved = history.read(pid)
            nodes = candidates(p, role)
            nodes.sort(
                key=lambda n: saved.get(n["name"], {}).get(
                    "down" if metric in ("down", "video") else "up", 0
                ),
                reverse=True,
            )
            pools[pid] = {n["name"]: n for n in nodes if not node or n["name"] == node}
        except Exception:
            pools[pid] = {}
    if mode == "quick":
        first, _ = budget.allocate(pools, limit)
        for pid, items in pools.items():
            names = first[pid]
            pools[pid] = {
                n: items[n]
                for n in dict.fromkeys(names + list(items)[: min(12, 3 * len(names))])
            }
    return pools, labels


def preview(body):
    role, mode, metric, limit, target, node = validate(body)
    pools, labels = plan(role, mode, metric, limit, target, node)
    stage, selected, full = stages.first(pools, mode, limit)
    reserved = sum(stages.charge(n, stage) for _, n in selected)
    return dict(
        limit=limit,
        count=len(selected),
        reserved=reserved,
        full=full,
        probes=sum(map(len, pools.values())),
        unknown=sum(budget.multiplier(n) is None for _, n in selected),
        groups=[
            dict(label=labels[p], count=sum(pid == p for pid, _ in selected))
            for p in pools
        ],
    )


def inventory(role):
    if role not in health.HOSTS:
        raise ctl.CtlError("无效线路")
    pools, labels = plan(role, "deep", "up", 0)
    return [dict(id=str(k), label=labels[k], nodes=list(v)) for k, v in pools.items()]


def check_site(proxy, role):
    if role == "default":
        return
    c = http.client.HTTPSConnection("127.0.0.1", proxy, timeout=6)
    c.set_tunnel(health.HOSTS[role], 443)
    try:
        c.request("GET", "/cdn-cgi/trace" if role == "ai" else "/")
        r = c.getresponse()
        if (
            (role == "ai" and (r.status != 200 or b"ip=" not in r.read(4096)))
            or r.status in (403, 451)
            or r.status >= 500
        ):
            raise ValueError("站点不可用")
    finally:
        c.close()


def check_cancel():
    if stop.is_set():
        raise RuntimeError("已停止，未应用线路")


def work(lock, role, mode, metric, limit, target, node, auto, guard=None):
    try:
        if limit <= 0 and mode != "latency":
            raise RuntimeError("测速预算已用完")
        old = ctl._current_profile_id()
        previous = selectors()
        if ctl._api_get("/configs").get("mode") != "rule":
            raise RuntimeError("请在规则模式下选优")
        pools, labels = plan(role, mode, metric, limit, target, node)
        skipped = []
        engines = {}
        ready = {}
        delays = {}
        samples = defaultdict(list)
        qualities = {}
        network = health.metrics()
        job.update(charged=0, attempts=0, limit=limit)
        with ExitStack() as stack:
            for pid, nodes in pools.items():
                check_cancel()
                job.update(message=f"延迟预筛 · {labels[pid]} · {len(nodes)} 个候选")
                if not nodes:
                    skipped.append(labels[pid] + "（未找到独立分组或无候选）")
                    continue
                try:
                    call, port = engines[pid] = stack.enter_context(
                        tournament.sandbox(list(nodes.values()))
                    )
                    with ThreadPoolExecutor(8) as pool:

                        def latency(n):
                            if stop.is_set():
                                return None
                            return tournament.delay(call, n)

                        pairs = list(zip(nodes, pool.map(latency, nodes)))
                except Exception:
                    skipped.append(labels[pid] + "（临时内核未就绪）")
                    continue
                check_cancel()
                for n, d in pairs:
                    health.observe(pid, n, d, bool(d))
                    delays[pid, n] = d
                ready[pid] = sorted(
                    [n for n, d in pairs if d], key=lambda n: delays[pid, n]
                )
                if not ready[pid]:
                    skipped.append(labels[pid] + "（延迟检测均失败）")
            if mode == "latency":
                rows = sorted(
                    [
                        dict(
                            node=n,
                            label=labels[pid],
                            delay=delays[pid, n],
                            stage="latency",
                            rounds=1,
                        )
                        for pid, names in ready.items()
                        for n in names
                    ],
                    key=lambda r: r["delay"],
                )
                job.update(
                    results=rows,
                    attempts=len(delays),
                    skipped=skipped,
                    message=f"延迟检测完成 · {len(rows)}/{len(delays)} 个可用，未修改线路",
                )
                return
            stage, chosen, _ = stages.first(ready, mode, limit)
            result = []
            for step in [stage, "full", "repeat"] if mode == "smart" else [stage]:
                if step != stage:
                    candidates_now = [
                        r for r in result if step != "repeat" or r["stage"] == "full"
                    ]
                    chosen = stages.refine(candidates_now, step, limit - job["charged"])
                for idx, (pid, n) in enumerate(chosen, 1):
                    check_cancel()
                    debit = stages.charge(n, step)
                    if job["charged"] + debit > limit:
                        continue
                    if step == "full":
                        job["precise"] = True
                    label = {
                        "quick": "省流",
                        "light": "轻测",
                        "full": "精测",
                        "repeat": "复测",
                    }[step]
                    job.update(
                        message=f"{label} {idx}/{len(chosen)} · {labels[pid]} / {n}"
                    )
                    call, port = engines[pid]
                    health.reserve(debit, "选优 " + step)
                    job.update(
                        charged=job["charged"] + debit, attempts=job["attempts"] + 1
                    )
                    try:
                        call("/proxies/Probe", {"name": n})
                        check_site(port, role)
                        row = tournament.transfer(call, port, n, stages.SIZES[step])
                    except Exception:
                        samples.pop((pid, n), None)
                        result = stages.rank(samples, metric, qualities)
                        job.update(results=result)
                        health.observe(pid, n, None, False)
                        continue
                    key = pid, n
                    if key not in qualities:
                        past = [
                            [r["ts"], r["up"], r["down"], r["economy"]]
                            for r in history.read(pid, n)
                        ]
                        qualities[key] = health.analyze(
                            past[::-1], network.get((str(pid), n))
                        )
                    if step == "light":
                        row["economy"] = 2
                    history.record(pid, row)
                    row.update(
                        stage=step,
                        pid=pid,
                        delay=delays[key],
                        factor=float(budget.multiplier(n) or 1),
                        profile=str(pid),
                        label=labels[pid],
                    )
                    samples[key].append(row)
                    result = stages.rank(samples, metric, qualities)
                    job.update(results=result)
            for pid in ready:
                if ready[pid] and not any(k == pid for k, _ in samples):
                    skipped.append(labels[pid] + "（预算不足或候选未通过）")
        job.update(skipped=skipped)
        check_cancel()
        if not result:
            raise RuntimeError("无可用候选，未修改线路")
        if auto:
            if guard:
                policy = health.status()["settings"]
                if (
                    not policy["enabled"]
                    or not policy["failover"]
                    or policy["role"] != role
                    or policy["minimum"] * 1024 != guard
                ):
                    raise RuntimeError("巡检策略已变，取消应用")
            if (
                mode == "smart"
                and step == "repeat"
                and job.get("precise")
                and result[0]["stage"] == "light"
            ):
                raise RuntimeError("精测未通过，取消应用")
            if guard and result[0]["up_bps"] < guard:
                raise RuntimeError("没有达到巡检阈值的候选")
            job.update(message="应用并核验出口中")
            job.update(message=apply(result[0], role, old, previous))
        else:
            job.update(message="比较完成，未修改当前线路")
    except Exception as exc:
        job.update(
            message=str(exc)
            if type(exc) == RuntimeError
            else "选优中止，请检查客户端状态",
            error=True,
        )
    finally:
        try:
            health.event(job.get("message", "选优结束"))
        except Exception:
            pass
        job.update(running=False)
        lock.release()


def start(body, lock, guard=None):
    args = validate(body)
    with mutex:
        if not lock.acquire(False):
            raise ctl.CtlError("已有测速或选优任务")
        stop.clear()
        job.clear()
        job.update(
            running=True,
            message="正在读取本地配置",
            results=[],
            skipped=[],
            id=secrets.token_hex(6),
        )
        threading.Thread(
            target=work,
            args=(lock, *args, body.get("auto") is True, guard),
            daemon=True,
        ).start()
        return job.copy()
