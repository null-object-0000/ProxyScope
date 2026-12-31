"""Stage planning, independent of client and active selectors."""

import math
from statistics import median
import budget
import health

SIZES = {
    "latency": (0, 0),
    "quick": (512, 256),
    "light": (128, 64),
    "full": (4096, 4096),
    "repeat": (4096, 4096),
}


def charge(name, stage):
    return math.ceil(budget.cost(name) * sum(SIZES[stage]) / 768)


def rounds(pools):
    pools = {p: list(names) for p, names in pools.items()}
    for i in range(max(map(len, pools.values()), default=0)):
        for p, names in pools.items():
            if i < len(names):
                yield p, names[i]


def pick(order, cap, stage, maximum=None):
    chosen = []
    for pid, name in order:
        n = charge(name, stage)
        if n <= cap:
            chosen.append((pid, name))
            cap -= n
            if maximum and len(chosen) >= maximum:
                break
    return chosen


def first(pools, mode, limit):
    stage = {"latency": "latency", "smart": "light", "deep": "full", "quick": "quick"}[
        mode
    ]
    order = list(rounds(pools))
    cost = sum(charge(n, stage) for _, n in order)
    cap = limit
    if mode == "smart" and cost > limit:
        cap = max(min(limit, limit // 2), limit - 8 * health.MIB * 20)
        if limit < 9 * health.MIB:
            cap = limit
    return stage, pick(order, cap, stage), cost


def refine(rows, stage, remaining):
    # A full pass always takes priority over optional repeat measurements.
    cap = remaining
    if stage == "full" and remaining >= 16 * health.MIB:
        cap = max(remaining * 3 // 4, 8 * health.MIB)
    order = [(r["pid"], r["node"]) for r in rows]
    return pick(order, cap, stage, 15 if stage == "full" else 5) or pick(
        order, remaining, stage, 1
    )


def rank(samples, metric, history):
    out = []
    for key, items in samples.items():
        comparable = [r for r in items if r["stage"] in ("full", "repeat")] or items
        row = dict(comparable[-1])
        for k in ["up_bps", "down_bps", "delay"]:
            row[k] = round(median(r[k] for r in comparable))
        row["rounds"] = len(comparable)
        row["score"] = health.score(row, metric, history.get(key))
        out.append(row)
    return sorted(
        out, key=lambda r: (r["stage"] in ("full", "repeat"), r["score"]), reverse=True
    )
