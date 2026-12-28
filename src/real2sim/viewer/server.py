"""Loopback-only inspection of approved preview, camera and timing files."""

import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from real2sim.dataset import states
from real2sim.engine import read, write
from real2sim.robots.x5 import CAMERAS

ui = Path(__file__).resolve().parent


def serve(p, port):
    manifest = read(p / "manifest.json")
    if manifest["status"] != "PASS":
        raise ValueError("Only verified episodes are viewable")
    cfg, a, report = states(p)
    data = {
        k: a[k].tolist() for k in ("eef_base", "gripper_width", "step", "t", "contact")
    }
    data.update(
        manifest=manifest,
        validation=report,
        events=read(p / "physics/events.json"),
        contact_labels=cfg["contact"],
        description=read(p / "scene_spec.json")["instruction"],
    )
    write(p / "work/view.json", data)

    def resolve(url):
        if url == "/":
            return ui / "index.html"
        if url == "/app.js":
            return ui / "app.js"
        if url == "/state.json":
            return p / "work/view.json"
        if url in {"/" + x + ".mp4" for x in (*CAMERAS, "three_views")}:
            return p / "videos" / url[1:]
        match = re.fullmatch(r"/image/([012])/([0-9]{1,7})[.]png", url)
        if match and int(match[2]) < manifest["samples"]:
            return p / "rgb" / CAMERAS[int(match[1])] / f"{int(match[2]):04d}.png"

    serve_routes(p, port, resolve)


def serve_routes(p, port, resolve):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30

        def log_message(self, *args):
            pass

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if self.headers.get("Host") not in {
                f"localhost:{port}",
                f"127.0.0.1:{port}",
            }:
                return self.send_error(403)
            path = resolve(self.path)
            if path is None or not path.is_file():
                return self.send_error(404)
            length = path.stat().st_size
            a, b = 0, length - 1
            partial = "Range" in self.headers
            if partial:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers["Range"])
                if not match or not any(match.groups()):
                    return self.send_error(416)
                start, end = match.groups()
                if start:
                    a = int(start)
                    if end:
                        b = min(int(end), b)
                else:
                    a = max(0, length - int(end))
                if a > b:
                    return self.send_error(416)
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0])
            self.send_header("Content-Length", str(b - a + 1))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.send_header("Accept-Ranges", "bytes")
            if partial:
                self.send_header("Content-Range", f"bytes {a}-{b}/{length}")
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                with path.open("rb") as f:
                    f.seek(a)
                    remaining = b - a + 1
                    while remaining:
                        block = f.read(min(remaining, 128 * 1024))
                        if not block:
                            break
                        self.wfile.write(block)
                        remaining -= len(block)
            except (ConnectionResetError, BrokenPipeError):
                pass

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        print(f"READY {p} http://127.0.0.1:{port}/", flush=True)
        http.serve_forever()
