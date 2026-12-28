"""Loopback transport. A single opaque grant fetches one prefix and accepts one immutable answer."""

import argparse
import json
import secrets
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from real2sim.motion.io import write
from real2sim.motion.verify import check

from .author import checked_packet, index, submit


def pages(messages):
    parts = [[]]
    length = 0
    for m in messages:
        blocks = m["content"]
        for b in [m["role"], *(blocks if isinstance(blocks, list) else [blocks])]:
            value = (
                b
                if isinstance(b, str)
                else b["text"]
                if b["type"] == "text"
                else b["image_url"]["url"]
            )
            size = len(json.dumps(value))
            if length + size > 390000:
                parts.append([])
                length = 0
            parts[-1].append(value)
            length += size
    return [
        json.dumps(dict(blocks=x, more=i + 1 < len(parts))).encode()
        for i, x in enumerate(parts)
    ]


def serve(folder, port):
    idx = index(folder)
    check(idx["mode"] == "expert", "only expert trajectories need annotation packets")
    grants = {}
    lock = Lock()
    for i in range(len(idx["inputs"])):
        messages = checked_packet(folder, idx, i)
        grants[secrets.token_hex(10)] = (i, pages(messages))
    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path[1:].split("/")
            if (
                len(path) != 2
                or path[0] not in grants
                or not path[1].isdigit()
                or len(path[1]) > 3
            ):
                return self.send_error(404)
            i, blocks = grants[path[0]]
            n = int(path[1])
            if n >= len(blocks):
                return self.send_error(404)
            raw = blocks[n]
            with lock:
                rec = seen.setdefault(
                    i, dict(start=time.time(), parts=[], input_digest=idx["inputs"][i])
                )
                rec["parts"].append(n)
                write(folder / f"reads/{i:04}.json", rec)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            if self.path[1:] not in grants:
                return self.send_error(404)
            i, blocks = grants[self.path[1:]]
            try:
                size = int(self.headers.get("Content-Length", "0"))
                check(0 < size <= 20000, "size")
                raw = self.rfile.read(size).decode()
                with lock:
                    check(
                        i in seen and len(set(seen[i]["parts"])) == len(blocks),
                        "missing input",
                    )
                    submit(folder, i, raw)
                    write(
                        folder / f"receipts/{i:04}.json",
                        dict(**seen[i], end=time.time(), text=raw),
                        exclusive=True,
                    )
            except (ValueError, FileExistsError) as e:
                return self.send_error(400, str(e)[:80])
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"saved")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        http.timeout = 1
        write(folder / "grants.json", list(grants), exclusive=True)
        while not any((folder / k).exists() for k in ("seal.json", "stop")):
            http.handle_request()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--port", type=int, required=True)
    a = p.parse_args()
    serve(a.folder, a.port)
