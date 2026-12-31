import tempfile
import threading
import time
import unittest
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch, Mock
import health, stages


class HealthTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(health, "DB", Path(temp.name) / "health.sqlite")
        db.start()
        self.addCleanup(db.stop)

    def test_policy(self):
        self.assertFalse(health.status()["settings"]["enabled"])
        for data in (
            {"failover": 1},
            {"role": "unknown"},
            {"interval": 0},
            {"consecutive": 1},
        ):
            with self.assertRaises(ValueError):
                health.configure(data)
        health.configure(dict(day=10, month=2))

        def spend(i):
            try:
                health.reserve(health.MIB, "test")
            except RuntimeError:
                return 0
            return 1

        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(sum(pool.map(spend, range(8))), 2)
        self.assertEqual(health.remaining(), 0)

    def test_metrics(self):
        health.observe("1", "n", 100, True)
        health.observe("1", "n", 200, True)
        health.observe("1", "n", None, False)
        net = health.metrics()["1", "n"]
        self.assertEqual((net["available"], net["jitter"]), (66.7, 50))
        q = health.analyze([[time.time(), n, n, n < 100] for n in [1, 200, 200]], net)
        self.assertEqual((q["samples"], q["stability"]), (2, 100))

    def test_caps(self):
        for mode in ("quick", "smart", "deep"):
            for i in range(1, 120):
                limit = i * health.MIB
                stage, chosen, _ = stages.first(
                    {1: {"a": 0, "b": 0}, 2: ["3x", "4x"]}, mode, limit
                )
                self.assertLessEqual(
                    sum(stages.charge(n, stage) for _, n in chosen), limit
                )
        rows = [dict(pid=1, node=str(i)) for i in range(50)]
        for stage, n in [("full", 15), ("repeat", 5)]:
            self.assertEqual(len(stages.refine(rows, stage, 500 * health.MIB)), n)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux adapter")
    def test_smart(self):
        import flclash_best as b

        pools = {1: {k: dict(name=k) for k in ("one", "two")}}

        def sample(c, p, n, sizes):
            return dict(
                node=n,
                up_bps=200 if n == "two" else 100,
                down_bps=150,
                connect_ms=20,
                ok=True,
            )

        lock = threading.Lock()
        lock.acquire()
        b.stop.clear()
        b.job.clear()
        with (
            patch.object(b.ctl, "_current_profile_id", return_value=1),
            patch.object(b, "selectors", return_value={}),
            patch.object(b.ctl, "_api_get", return_value={"mode": "rule"}),
            patch.object(b, "plan", return_value=(pools, {1: "test"})),
            patch.object(
                b.tournament, "sandbox", return_value=nullcontext((Mock(), 1))
            ),
            patch.object(b.tournament, "delay", return_value=50),
            patch.object(b.tournament, "transfer", side_effect=sample),
            patch.object(b.history, "read", return_value=[]),
            patch.object(b.history, "record") as record,
            patch.object(b, "apply") as apply,
        ):
            b.work(lock, "default", "smart", "up", 50 * health.MIB, "", "", False)
            apply.assert_not_called()
            self.assertEqual(record.call_count, 6)
            self.assertEqual(b.job["results"][0]["node"], "two")
            self.assertEqual(b.job["results"][0]["rounds"], 2)
            self.assertEqual(b.job["charged"], health.status()["usage"]["day"])
            self.assertFalse(lock.locked())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux adapter")
    def test_failover(self):
        import patrol, flclash_best as b

        p = dict(health.DEFAULT, enabled=True, failover=True, consecutive=2)
        lock = threading.Lock()
        state = {}
        with (
            patch.multiple(
                b.ctl,
                _current_profile_id=Mock(return_value=1),
                _proxies=Mock(return_value={}),
                _resolve_leaf_node=Mock(return_value=["n"]),
                _is_real_node=Mock(return_value=True),
                probe_group_status=Mock(return_value={"ready": True}),
                _api_get=Mock(return_value={"mode": "rule"}),
                test_group_current_node=Mock(
                    return_value={"ok": True, "node": "n", "up_bps": 10}
                ),
            ),
            patch.object(b.routes, "scopes", return_value={"ai": "g"}),
            patch.object(b, "start") as start,
        ):
            patrol.tick(state, p, lock)
            start.assert_not_called()
            patrol.tick(state, p, lock)
            patrol.tick(state, p, lock)
            start.assert_called_once()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux adapter")
    def test_rollback(self):
        import flclash_best as b

        with (
            patch.object(b.ctl, "_current_profile_id", return_value=1),
            patch.object(b, "selectors", return_value={}),
            patch.object(b, "select_profile") as switch,
            patch.object(b.ctl, "_proxies", return_value={}),
            patch.object(b.routes, "scopes", return_value={"ai": None}),
            patch.object(b.ctl, "_proxy_port", return_value=1),
            patch.object(b.ctl, "_proxy_functional", return_value=True),
        ):
            with self.assertRaisesRegex(RuntimeError, "已恢复"):
                b.apply(dict(profile="2"), "ai", 1, {})
            self.assertEqual([v.args[0] for v in switch.call_args_list], [2, 1])

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux adapter")
    def test_latency_only(self):
        import flclash_best as b

        pools = {3: {"x": {"name": "x"}}}
        with patch.object(b, "plan", return_value=(pools, {3: "test"})):
            preview = b.preview(dict(mode="latency"))
            self.assertEqual((preview["count"], preview["reserved"]), (1, 0))
            with self.assertRaises(b.ctl.CtlError):
                b.validate(dict(mode="latency", auto=True))
            lock = threading.Lock()
            lock.acquire()
            b.job.clear()
            b.stop.clear()
            with (
                patch.object(b.ctl, "_current_profile_id", return_value=1),
                patch.object(b, "selectors", return_value={}),
                patch.object(b.ctl, "_api_get", return_value={"mode": "rule"}),
                patch.object(
                    b.tournament, "sandbox", return_value=nullcontext((Mock(), 1))
                ),
                patch.object(b.tournament, "delay", return_value=27),
                patch.object(b.tournament, "transfer") as transfer,
            ):
                b.work(lock, "default", "latency", "delay", 0, "", "", False)
                transfer.assert_not_called()
                self.assertEqual(b.job["results"][0]["delay"], 27)
                self.assertEqual(health.status()["usage"]["day"], 0)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux adapter")
    def test_profile_specific_rules(self):
        import flclash_best as b

        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(b.ctl, "DATA_DIR", Path(root)),
        ):
            directory = Path(root) / "profiles"
            directory.mkdir()
            for pid, name in enumerate(["Overseas", "人工智能"]):
                (directory / f"{pid}.yaml").write_text(f"""proxies: [{{name: test}}]
proxy-groups: [{{name: {name}, type: select, proxies: [test]}}]
rules: ['DOMAIN-SUFFIX,chatgpt.com,{name}','MATCH,DIRECT']
""")
                self.assertEqual(b.candidates({"id": pid}, "ai"), [{"name": "test"}])
                self.assertFalse(b.candidates({"id": pid}, "copilot"))
