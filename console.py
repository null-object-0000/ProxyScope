"""Optional Linux-only FlClash interface on the same origin as the recorder."""

import threading
import health
import patrol
from scope import Handler
import flclash_ui_server as ui
import flclash_history
import flclash_best


def start():
    for f, args in (
        (ui._sample_traffic, ()),
        (flclash_history.monitor, ()),
        (patrol.loop, (ui._speed_lock,)),
    ):
        threading.Thread(target=f, args=args, daemon=True).start()


class Console(ui.DashboardHandler):
    def local(self):
        return self.headers.get("Host") in [
            f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")
        ]

    def do_GET(self):
        if not self.local():
            return self.send_error(403)
        if self.path == "/nodes" or (self.path == "/" and self.server.alias):
            self.path = "/"
            return super().do_GET()
        if self.path.startswith("/api/"):
            return super().do_GET()
        return Handler.do_GET(self)

    def do_POST(self):
        if not self.local() or self.headers.get(
            "Origin"
        ) != "http://" + self.headers.get("Host", ""):
            return self.send_error(403)
        try:
            if self.path == "/inventory":
                return self._send_json(
                    flclash_best.inventory(self._read_json_body()["role"])
                )
            if self.path == "/policy":
                health.configure(self._read_json_body())
                return self._send_json(health.status())
            if self.path == "/stop":
                flclash_best.stop.set()
                return self._send_json({"ok": True})
            if self.path == "/diagnostic":
                d = self._read_json_body()
                if not ui._speed_lock.acquire(False):
                    return self._send_json({"error": "已有测速任务"}, 409)
                try:
                    msg = patrol.diagnostic(d["role"], d["kind"])
                    return self._send_json({"message": msg})
                finally:
                    ui._speed_lock.release()
            return super().do_POST()
        except Exception as exc:
            self._send_json(
                {
                    "error": str(exc)
                    if type(exc) == RuntimeError
                    else type(exc).__name__
                },
                400,
            )
