import unittest
from unittest.mock import patch
import scope


class PanelTests(unittest.TestCase):
    def test_single_listener(self):
        with (
            patch.object(
                scope.sys, "argv", ["proxyscope", "--flclash", "--alias", "9099"]
            ),
            patch.object(scope, "init"),
            patch.object(scope, "ThreadingHTTPServer") as server,
            patch.object(scope.threading, "Thread"),
        ):
            scope.main()
            server.assert_called_once_with(("127.0.0.1", 9109), scope.Handler)

    def test_shared_panel(self):
        for tools in (False, True):
            with self.subTest(tools=tools):
                handler = unittest.mock.Mock(
                    path="/", headers={"Host": "127.0.0.1:9109"}
                )
                handler.server.server_port = 9109
                handler.server.tools = tools
                scope.Handler.do_GET(handler)
                page = handler.wfile.write.call_args.args[0]
                self.assertEqual(page.count(b"<quality-panel "), 1)
                self.assertEqual(b'id="controls"' in page, tools)
                self.assertEqual(b'id="nodes"' in page, tools)
                self.assertNotIn(b"9099", page)
                self.assertNotIn(b"<!--QUALITY_PANEL-->", page)
