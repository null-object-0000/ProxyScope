import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import os
import scope
import discovery


class Discovery(unittest.TestCase):
    def test_verified_multiple(self):
        sources = [
            dict(name="Mihomo", controller=f"127.0.0.1:{p}")
            for p in [9100, 9100, 9101, 9102, 9103]
        ]
        sources.append(dict(name="remote", controller="other.example:9104"))
        seen = []

        def get(port, token, path, timeout):
            seen.append(port)
            if port == 9102:
                raise ConnectionError(401)
            if port == 9103:
                return {"version": "non-clash"}
            return {
                "/version": {"version": "v1"},
                "/connections": {"connections": []},
                "/configs": {"mixed-port": 7890},
            }[path]

        with patch.object(discovery, "candidates", return_value=sources):
            found = discovery.discover(scope.APP, scope.settings, get)
        self.assertEqual([v["name"] for v in found], ["Mihomo", "Mihomo (9101)"])
        self.assertEqual(found[0]["proxy_port"], 7890)
        self.assertEqual(seen.count(9100), 3)
        self.assertNotIn(9104, seen)

    def test_yaml(self):
        try:
            __import__("yaml")
        except ImportError:
            self.skipTest("PyYAML unavailable")
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(
                os.environ, {"XDG_CONFIG_HOME": d, "XDG_DATA_HOME": d, "APPDATA": d}
            ),
            patch.object(discovery.Path, "home", return_value=Path(d)),
        ):
            path = Path(d) / "mihomo/config.yaml"
            path.parent.mkdir()
            path.write_text(
                "external-controller: 127.0.0.1:19101\nsecret: private\nmixed-port: 1234"
            )
            calls = []

            def get(port, token, path, timeout):
                calls.append((port, token))
                if port != 19101:
                    raise ConnectionError()
                return {"version": "v1", "connections": []}

            sources = discovery.discover(Path(d), scope.settings, get)
            self.assertEqual(sources[0]["proxy_port"], 1234)
            self.assertIn((19101, "private"), calls)
            self.assertIn((9090, None), calls)

    def test_reuse(self):
        with (
            patch.object(scope.sys, "argv", ["proxyscope"]),
            patch.object(scope, "panel_running", return_value=True),
            patch.object(scope, "show_panel") as show,
            patch.object(discovery, "discover") as discover,
        ):
            scope.main()
            show.assert_called_once_with(9109, True)
            discover.assert_not_called()

    def test_occupied(self):
        with patch.object(scope.http.client, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"<title>Other</title>"
            with self.assertRaises(RuntimeError):
                scope.panel_running(9109)
