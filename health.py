"""Local quality metrics and durable atomic payload reservations."""

from contextlib import closing
from datetime import datetime
import math
import sqlite3
import statistics as stats
import time
from pathlib import Path

DB = Path.home() / ".local/state/proxyscope/health.sqlite"
MIB = 1 << 20
DEFAULT = dict(
    day=500,
    month=5000,
    interval=30,
    minimum=128,
    consecutive=3,
    cooldown=60,
    enabled=False,
    notify=False,
    failover=False,
    role="ai",
    budget=5,
)
HOSTS = {
    "default": "www.cloudflare.com",
    "ai": "chatgpt.com",
    "claude": "claude.ai",
    "gemini": "gemini.google.com",
    "copilot": "api.githubcopilot.com",
}


def db():
    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=10)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS policy(k TEXT PRIMARY KEY,v);
    CREATE TABLE IF NOT EXISTS ledger(ts INTEGER,bytes INTEGER,kind TEXT);
    CREATE INDEX IF NOT EXISTS ledger_ts ON ledger(ts);
    CREATE TABLE IF NOT EXISTS observations(ts INTEGER,p TEXT,n TEXT,delay REAL,ok INTEGER);
    CREATE INDEX IF NOT EXISTS metric_ts ON observations(ts);
    CREATE TABLE IF NOT EXISTS events(ts INTEGER,message TEXT);
    """)
    return c


def policy(c):
    return {**DEFAULT, **dict(c.execute("select k,v from policy"))}


def configure(values):
    limits = dict(
        day=(1, 100000),
        month=(1, 1000000),
        interval=(5, 1440),
        minimum=(1, 100000),
        consecutive=(2, 10),
        cooldown=(10, 1440),
        budget=(1, 256),
    )
    for k, v in values.items():
        if k in limits:
            lo, hi = limits[k]
            if type(v) != int or not lo <= v <= hi:
                raise ValueError(k)
        elif k == "role":
            if v not in HOSTS:
                raise ValueError(k)
        elif k not in DEFAULT or type(v) != bool:
            raise ValueError(k)
    with closing(db()) as c, c:
        c.executemany("insert or replace into policy values(?,?)", values.items())


def usage(c):
    now = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return {
        key: c.execute(
            "select coalesce(sum(bytes),0) from ledger where ts>=?", (t.timestamp(),)
        ).fetchone()[0]
        for key, t in [("day", now), ("month", now.replace(day=1))]
    }


def reserve(size, kind):
    with closing(db()) as c, c:
        c.execute("BEGIN IMMEDIATE")
        p = policy(c)
        if size < 0 or any(n + size > p[k] * MIB for k, n in usage(c).items()):
            raise RuntimeError("日或月测速预算不足，已停止")
        c.execute(
            "insert into ledger values(?,?,?)",
            (int(time.time()), math.ceil(size), kind),
        )


def event(msg):
    with closing(db()) as c, c:
        c.execute("insert into events values(?,?)", (int(time.time()), msg))


def observe(profile, name, delay, ok):
    with closing(db()) as c, c:
        c.execute(
            "insert into observations values(?,?,?,?,?)",
            (int(time.time()), str(profile), name, delay, int(ok)),
        )
        c.execute("delete from observations where ts<?", (time.time() - 30 * 86400,))


def status():
    with closing(db()) as c:
        return dict(
            settings=policy(c),
            usage=usage(c),
            events=c.execute(
                "select * from events order by rowid desc limit 10"
            ).fetchall(),
        )


def metrics():
    with closing(db()) as c:
        data = {}
        for p, n, count, ok, mean, sq, observations in c.execute(
            """select p,n,count(*),avg(ok),avg(delay),avg(delay*delay),count(delay)
            from observations where ts>=? group by p,n""",
            (time.time() - 604800,),
        ):
            data[p, n] = dict(
                count=count,
                available=round(ok * 100, 1),
                latency=round(mean or 0),
                jitter=round(math.sqrt(max(0, sq - mean * mean)))
                if mean and observations > 1
                else None,
            )
        return data


def analyze(rows, network):
    recent = [r for r in rows if r[0] >= time.time() - 604800 and r[1] and r[2]]
    if not recent:
        return dict(network=network)
    same = [r for r in recent if r[3] == recent[-1][3]]

    def stability(i):
        vals = [r[i] for r in same]
        return max(0, 1 - stats.pstdev(vals) / stats.mean(vals))

    def median(vals):
        return round(stats.median(vals)) if vals else None

    peak = [r for r in same if 19 <= time.localtime(r[0]).tm_hour < 23]
    other = [r for r in same if r not in peak]
    return dict(
        network=network,
        samples=len(same),
        stability=round(50 * (stability(1) + stability(2))) if len(same) >= 2 else None,
        evening=[median([r[i] for r in peak]) for i in (1, 2)],
        daytime=[median([r[i] for r in other]) for i in (1, 2)],
    )


def score(row, metric, quality=None):
    up, down = row["up_bps"], row["down_bps"]
    net = (quality or {}).get("network") or {}
    delay = row.get("delay") or row.get("connect_ms") or 1000
    if metric == "up":
        return up
    if metric == "down":
        return down
    if metric == "delay":
        return -delay
    reliability = net.get("available", 100) / 100
    stable = (quality or {}).get("stability")
    factor = reliability * (0.7 + 0.3 * (stable if stable is not None else 65) / 100)
    raw = {
        "coding": up / (1 + delay / 1000),
        "video": down,
        "game": 1000000 / (delay + 2 * (net.get("jitter") or 0) + 1),
        "web": 1000000 / (delay + (row.get("connect_ms") or delay) + 1),
        "file": 2 * up * down / max(1, up + down),
        "value": (up + down) / max(0.01, row.get("factor", 1)),
    }
    return raw[metric] * factor


def remaining():
    s = status()
    return max(0, min(s["settings"][k] * MIB - v for k, v in s["usage"].items()))
