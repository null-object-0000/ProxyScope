"""Selector changes and read-only egress verification for the local UI."""

import ipaddress
import json
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import flclashctl as ctl


def scopes(proxies, host="chatgpt.com"):
    rules = ctl._api_get("/rules")["rules"]
    enabled = [r for r in rules if not (r.get("extra") or {}).get("disabled")]
    default = next((r["proxy"] for r in enabled if r["type"] == "Match"), None)
    # Match the verified domain in rule order. Unknown rule sets are resolved
    # from the actual connection chain in the dashboard.
    ai = None

    for r in enabled:
        kind = r["type"]
        if kind == "Match":
            break
        value = (r.get("payload") or "").lower().strip(".")
        if not value:
            continue
        if (
            (kind == "Domain" and host == value)
            or (
                kind == "DomainSuffix" and (host == value or host.endswith("." + value))
            )
            or (kind == "DomainKeyword" and value in host)
        ):
            ai = r["proxy"]
            break
    catch_all = default
    child = proxies.get(default, {}).get("now")
    if child != ai and proxies.get(child, {}).get("type") == "Selector":
        default = child
    return {"default": default, "ai": ai, "catchAll": catch_all}


def fetch(host, path, check=False):
    conn, _, port = ctl._open_proxy_https(ctl._proxy_port(), host, 5)
    try:
        chain = (
            (ctl._find_connection_chain(port, host) or {}).get("chains", [])
            if check
            else []
        )
        conn.request("GET", path, headers={"User-Agent": "FlClashDashboard/1.0"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise ValueError(f"HTTP {resp.status}")
        return resp.read(8192).decode(), chain
    finally:
        conn.close()


def inspect_exit(item):
    key, host = item
    try:
        raw, chain = fetch(host, "/cdn-cgi/trace", True)
        fields = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        ip = ipaddress.ip_address(fields["ip"])
        if not ip.is_global:
            raise ValueError("non-public IP")
        data = dict(ip=str(ip), country=fields.get("loc"), chain=chain, ts=time.time())
    except Exception:
        return key, {"error": "出口检测失败，请重试"}
    try:
        raw, _ = fetch("api.iplocation.net", "/?ip=" + quote(str(ip)))
        info = json.loads(raw)
        if ipaddress.ip_address(info["ip"]) == ip:
            data["isp"] = info.get("isp")
    except Exception:
        pass  # Keep the observed IP even if ISP lookup is unavailable.
    return key, data


def exits():
    with ThreadPoolExecutor(max_workers=2) as pool:
        return dict(
            pool.map(
                inspect_exit, [("default", "www.cloudflare.com"), ("ai", "chatgpt.com")]
            )
        )


def put(group, node):
    ctl._api_put("/proxies/" + quote(group, safe=""), {"name": node})


def switch(body):
    names = body.get("groups", [body.get("group")])
    node = body.get("node")
    if (
        not isinstance(names, list)
        or not 1 <= len(names) <= 3
        or not all(isinstance(n, str) for n in names)
    ):
        raise ctl.CtlError("请勾选要切换的策略组")
    names = list(dict.fromkeys(names))
    if body.get("profile") and body["profile"] != str(ctl._current_profile_id()):
        raise ctl.CtlError("订阅已改变，请刷新重试")
    before = ctl._proxies()
    planned = dict(before)
    for name in names:
        g = before.get(name, {})
        if (
            g.get("type") != "Selector"
            or not g.get("now")
            or node not in (g.get("all") or [])
        ):
            raise ctl.CtlError(f"{name} 无法切换到该节点，未做修改")
        if body.get("expected", {}).get(name, g["now"]) != g["now"]:
            raise ctl.CtlError(f"{name} 已变化，请重新选择")
        planned[name] = dict(g, now=node)
    for name in names:
        path = ctl._resolve_leaf_node(planned, name)
        if planned.get(path[-1], {}).get("now") in path:
            raise ctl.CtlError("选择会导致策略组循环引用")
    changed = []
    try:
        for name in names:
            if before[name]["now"] != node:
                changed.append(name)
                put(name, node)
        after = ctl._proxies()
        if any(after.get(n, {}).get("now") != node for n in names):
            raise ctl.CtlError("内核回读与所选节点不一致")
    except Exception as exc:
        rollback = "已恢复原选择"
        try:
            for name in reversed(changed):
                if ctl._proxies().get(name, {}).get("now") == node:
                    put(name, before[name]["now"])
            current = ctl._proxies()
            if any(current.get(n, {}).get("now") != before[n]["now"] for n in changed):
                rollback = "部分组未恢复，请核对当前节点"
        except Exception:
            rollback = "无法确认恢复状态，请核对当前节点"
        raise ctl.CtlError(f"切换未完成，{rollback}。{exc}") from exc
    related = [
        n
        for n in ctl._groups(after)
        if n not in names
        and n != ctl.SPEEDTEST_PROBE_GROUP
        and ctl._resolve_leaf_node(before, n)[-1]
        != ctl._resolve_leaf_node(after, n)[-1]
    ]
    return dict(
        ok=True,
        group=names[0],
        groups=names,
        now=node,
        changed=changed,
        related=related,
        leaf=ctl._resolve_leaf_node(after, names[0])[-1],
    )
