import unittest
from unittest.mock import patch
import tempfile
from pathlib import Path
import scope


class MonitorTests(unittest.TestCase):
    def test_aggregate(self):
        rows = [
            dict(id=str(i), chains=["node"], upload=200, download=60) for i in range(2)
        ]
        rows.append(dict(rows[0], id="2", metadata={"host": "speed.cloudflare.com"}))
        prev = {(str(i), "node"): (100, 0) for i in range(3)}
        self.assertEqual(scope.rates(rows, prev, 2)[1], {"node": [100, 60]})
        self.assertFalse(scope.rates(rows, prev, 10)[1])
        self.assertFalse(scope.rates(rows, {}, 2)[1])

    def test_zero_elapsed(self):
        with patch.object(scope.time, "perf_counter", return_value=1):
            with self.assertRaisesRegex(RuntimeError, "Timer resolution"):
                scope.transfer_rate(1024, 1)

    def test_two_clients(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(scope.health, "DB", Path(folder) / "health.db"),
            patch.object(scope, "ROOT", Path(folder)),
            patch.object(scope, "DB", Path(folder) / "test.db"),
            patch.object(scope.http.client, "HTTPSConnection") as cls,
            patch.object(scope, "get") as get,
            patch.object(scope.time, "perf_counter", side_effect=range(8)),
        ):
            scope.init()
            c = cls.return_value
            c.sock.getsockname.return_value = ("127.0.0.1", 8787)
            c.getresponse.return_value.status = 200
            c.getresponse.return_value.read.return_value = bytes(524288)
            get.return_value = {
                "connections": [
                    dict(
                        metadata=dict(sourcePort=8787, host="speed.cloudflare.com"),
                        chains=["same"],
                    )
                ]
            }
            for name in ["A", "B"]:
                scope.probe(
                    dict(name=name, controller="127.0.0.1:9000", proxy_port=8000)
                )
            self.assertEqual(
                {n["profile"] for n in scope.snapshot(False)["nodes"]},
                {"client/A", "client/B"},
            )
            get.return_value = {}
            with self.assertRaises(RuntimeError):
                scope.probe(
                    dict(name="B", controller="127.0.0.1:9000", proxy_port=8000)
                )

    def test_remote_refused(self):
        with self.assertRaises(ValueError):
            scope.local_port("example.org:1234")
