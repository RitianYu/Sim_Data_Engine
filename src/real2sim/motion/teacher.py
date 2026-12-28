"""Single-run loopback transport. The client cannot address files, metrics or simulator tools."""

import json
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from .io import read, turn, write
from .protocol import action_text, decision, strict_loads
from .session import observe, submit


def encode_answer(packet):
    if (
        not isinstance(packet, dict)
        or set(packet) != {"turn", "reply"}
        or type(packet["turn"]) is not int
        or not 0 <= packet["turn"] < 50
    ):
        raise ValueError("bad envelope")
    reply = decision(packet["reply"])
    cmd = reply.pop("action")
    return packet["turn"], json.dumps(reply, ensure_ascii=False) + "\n" + action_text(
        cmd
    )


def public(root, after=-1, seconds=200):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if (root / "abort.json").exists():
            raise RuntimeError("aborted")
        if (root / "cursor.json").exists():
            c = read(root / "cursor.json")
            if c["status"] in {"closed", "finishing"}:
                return {"end": True}
            if c["status"] == "waiting" and c["turn"] > after:
                packet = observe(root)
                if after >= 0:
                    packet["messages"] = packet["messages"][-1:]
                return packet
        time.sleep(0.1)
    raise TimeoutError


def handler_for(root):
    class Policy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def emit(self, status, data):
            b = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def respond(self, after):
            try:
                data = public(root, after)
                if not data.get("end"):
                    write(
                        turn(root, data["turn"])
                        / ("full_read.json" if after < 0 else "update_read.json"),
                        dict(turn=data["turn"], message_count=len(data["messages"])),
                    )
                self.emit(200, data)
            except (TimeoutError, RuntimeError, ValueError):
                self.emit(409, {"error": "not available"})

        def do_GET(self):
            if self.path != "/observe":
                return self.emit(404, {})
            self.respond(-1)

        def do_POST(self):
            if (
                self.path != "/step"
                or self.headers.get_content_type() != "application/json"
            ):
                return self.emit(404, {})
            try:
                length = int(self.headers["Content-Length"])
                if not 1 <= length <= 20000:
                    raise ValueError
                self.connection.settimeout(12)
                raw = self.rfile.read(length).decode()
                i, text = encode_answer(strict_loads(raw))
                submit(root, i, text, teacher=True)
            except (OSError, ValueError, TypeError, OverflowError, RecursionError):
                return self.emit(400, {"error": "invalid reply or stale turn"})
            self.respond(i)

    return Policy


@contextmanager
def relay(root, port):
    if not port:
        yield
        return
    with ThreadingHTTPServer(("127.0.0.1", port), handler_for(root)) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield
        finally:
            server.shutdown()
            worker.join()
