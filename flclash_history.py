"""Local-only bandwidth history. Rates are bytes per second."""

from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3
import time

ROOT = Path.home() / ".local/state/flclashctl"
DB = ROOT / "history.sqlite3"


@contextmanager
def database():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    ROOT.chmod(0o700)
    with closing(sqlite3.connect(DB)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS tests(
            profile INTEGER, node TEXT, ts REAL, up REAL, down REAL, ms REAL)""")
        if "payload" not in {r["name"] for r in db.execute("PRAGMA table_info(tests)")}:
            db.execute("BEGIN IMMEDIATE")
            if "payload" not in {
                r["name"] for r in db.execute("PRAGMA table_info(tests)")
            }:
                db.execute("ALTER TABLE tests ADD COLUMN payload INTEGER")
                db.execute("ALTER TABLE tests ADD COLUMN economy INTEGER")
        db.execute("CREATE INDEX IF NOT EXISTS lookup ON tests(profile,node,ts DESC)")
        db.execute("""CREATE TABLE IF NOT EXISTS peaks(
            profile INTEGER, node TEXT, pu REAL, pd REAL, tu REAL, td REAL,
            PRIMARY KEY(profile,node))""")
        yield db


def record(profile, result):
    if not profile or not result.get("ok") or not result.get("node"):
        return
    with database() as db:
        db.execute(
            "INSERT INTO tests(profile,node,ts,up,down,ms,payload,economy) VALUES(?,?,?,?,?,?,?,?)",
            (
                profile,
                result["node"],
                time.time(),
                result.get("up_bps"),
                result.get("down_bps"),
                result.get("connect_ms"),
                result.get("payload_bytes"),
                result.get("economy"),
            ),
        )


def read(profile, node=None):
    with database() as db:
        if node:
            return [
                dict(r)
                for r in db.execute(
                    """SELECT ts,up,down,ms,payload,economy FROM tests
                WHERE profile=? AND node=? ORDER BY ts DESC LIMIT 100""",
                    (profile, node),
                )
            ]
        out = {
            r["node"]: dict(r)
            for r in db.execute(
                "SELECT node,pu,pd,tu,td FROM peaks WHERE profile=?", (profile,)
            )
        }
        for r in db.execute(
            """SELECT node,ts,up,down,economy FROM tests
            WHERE profile=? ORDER BY node,ts DESC""",
            (profile,),
        ):
            item = out.setdefault(r["node"], {})
            item["count"] = item.get("count", 0) + 1
            item.setdefault("ts", r["ts"])
            item.setdefault("sample", r["economy"])
            for key in ("up", "down"):
                if r[key] is not None and key not in item:
                    item[key], item[key + "_ts"] = r[key], r["ts"]
        return out


def sample(profile, rows, known, cache):
    totals = {}
    for row in rows:
        name = row["node"]
        if (
            name not in known
            or row["host"].lower().rstrip(".") == "speed.cloudflare.com"
            or "⚡ 测速专用" in row["chains"]
        ):
            continue
        pair = totals.setdefault(name, [0, 0])
        pair[0] += row["up_rate"]
        pair[1] += row["down_rate"]
    now = time.time()
    changes = []
    for name, (up, down) in totals.items():
        a, b = cache.get(name, (0, 0))
        if up > a or down > b:
            changes.append(
                (profile, name, up, down, now if up else None, now if down else None)
            )
    if changes:
        with database() as db:
            db.executemany(
                """INSERT INTO peaks VALUES(?,?,?,?,?,?)
                ON CONFLICT(profile,node) DO UPDATE SET
                tu=CASE WHEN excluded.pu>pu THEN excluded.tu ELSE tu END,
                td=CASE WHEN excluded.pd>pd THEN excluded.td ELSE td END,
                pu=max(pu,excluded.pu),pd=max(pd,excluded.pd)""",
                changes,
            )
        for _, name, up, down, *_ in changes:
            a, b = cache.get(name, (0, 0))
            cache[name] = max(a, up), max(b, down)


def monitor():
    import flclashctl as ctl

    prev = profile = None
    last = refresh = 0
    while True:
        try:
            current = ctl._current_profile_id()
            if not current:
                raise ctl.CtlError("no profile")
            if profile != current or time.monotonic() >= refresh:
                proxies = ctl._proxies()
                known = {n for n in proxies if ctl._is_real_node(proxies, n)}
                if profile != current:
                    cache = {
                        k: (v.get("pu", 0), v.get("pd", 0))
                        for k, v in read(current).items()
                    }
                    prev = None
                profile = current
                refresh = time.monotonic() + 60
            now = time.monotonic()
            dt = now - last
            snap, prev = ctl.snapshot_connections(prev if 0.8 <= dt <= 3 else None, dt)
            last = now
            if time.monotonic() - now < 0.25:
                sample(profile, snap["connections"], known, cache)
            time.sleep(1)
        except (ctl.CtlError, OSError, sqlite3.Error, ValueError) as exc:
            print(type(exc).__name__, flush=True)
            prev = profile = None
            time.sleep(5)


if __name__ == "__main__":
    monitor()
