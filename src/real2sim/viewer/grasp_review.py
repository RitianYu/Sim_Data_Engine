"""Only serve retained camera frames and derived action records on loopback."""

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from real2sim.geometry.bundle import encode
from real2sim.geometry.certify import CAMERAS
from real2sim.motion.io import read
from real2sim.pick_library import resolve_library

PAGE = Path(__file__).with_suffix(".html")


def cases(lib):
    titles = {
        p.parent.name: read(p)
        for p in (lib / "scenes").glob("*/source.json")
        if not p.parent.name.startswith(".")
    }
    out = {}
    for sid, s in sorted(titles.items(), key=lambda x: x[1]["id"]):
        for f in sorted((lib / "proofs" / s["id"]).glob("*/proof.json")):
            if f.parent.name.startswith("."):
                continue
            info = read(f)
            case = s["id"] + "_" + f.parent.name
            if not re.fullmatch(
                "[A-Za-z0-9_-]+", case
            ) or not f.resolve().is_relative_to(lib / "proofs"):
                raise ValueError("invalid proof")
            out[case] = (
                f.parent,
                {
                    "id": case,
                    "title": s["title"],
                    "scene": s["id"],
                    "object": f.parent.name,
                    "arm": info["pose"]["arm"],
                    "name": sid,
                },
            )
    return out


def safe_data(directory):
    row = read(directory / "proof.json")
    row.pop("raw", None)
    return row


def export(lib, ids, target):
    index = cases(lib)
    data = {"list": [], "proofs": {}}
    for key in ids:
        d, item = index[key]
        data["list"].append(item)
        row = safe_data(d)
        for i, t in enumerate(row["timeline"]):
            t["images"] = {
                c: "data:image/webp;base64," + encode(d / f"{i}_{c}.png")
                for c in CAMERAS
            }
        data["proofs"][key] = row
    payload = json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")
    with ZipFile(target, "x", compression=ZIP_DEFLATED) as z:
        z.writestr("index.html", PAGE.read_text().replace("/*DATA*/null", payload))


def serve(lib, port):
    index = cases(lib)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parts = self.path.split("/")
            mime = "application/json; charset=utf-8"
            if self.path == "/":
                body = PAGE.read_bytes()
                mime = "text/html; charset=utf-8"
            elif self.path == "/list":
                body = json.dumps([a[1] for a in index.values()]).encode()
            elif len(parts) == 3 and parts[1] == "case" and parts[2] in index:
                body = json.dumps(safe_data(index[parts[2]][0])).encode()
            elif (
                len(parts) == 5
                and parts[1] == "frame"
                and parts[2] in index
                and re.fullmatch("[0-9]{1,2}", parts[3])
                and parts[4] in CAMERAS
            ):
                f = index[parts[2]][0] / (parts[3] + "_" + parts[4] + ".png")
                if not f.is_file() or f.is_symlink():
                    return self.send_error(404)
                body = f.read_bytes()
                mime = "image/png"
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

    print("Serving", len(index), "cases", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("library", type=Path)
    ap.add_argument("--port", type=int, default=17898)
    ap.add_argument("--zip", type=Path)
    ap.add_argument("--cases", nargs="+")
    a = ap.parse_args()
    lib = resolve_library(a.library)
    if a.zip:
        export(lib, a.cases, a.zip)
    else:
        serve(lib, a.port)
