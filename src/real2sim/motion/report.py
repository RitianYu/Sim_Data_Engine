"""Render a read-only review after rechecking the run. Never package private scene files."""

import base64
import json
from pathlib import Path

from .io import read, turn
from .protocol import CAMERAS
from .verify import audit


def render(roots, output, replay=None):
    if replay and len(roots) != 1:
        raise ValueError("one run per replay")
    runs = []
    for root in roots:
        metrics = audit(root)
        if replay:
            from .replay import verify

            report = verify(root.resolve(), replay.resolve())
            metrics.update({k: report[k] for k in ("reproduced", "task_verified")})
        rows = []
        for i in range(metrics["turns"] + 1):
            d = turn(root, i)
            row = read(d / "obs.json")
            if metrics["mode"] in ("teacher", "expert") and i:
                row["gates"] = read(d / "internal.json")["gates"]
            row["images"] = [
                "data:image/png;base64,"
                + base64.b64encode((d / f"cam_{c}.png").read_bytes()).decode("ascii")
                for c in CAMERAS
            ]
            if i < metrics["turns"]:
                row["decision"] = read(d / "decision.json")
                result = read(d / "result.json")
                row["status"] = result["outcome"]
                row["steps"] = result["end"] - result["start"]
                if metrics["mode"] != "expert":
                    messages = read(d / "request.json")
                    row["kept"] = len(CAMERAS) * sum(
                        isinstance(m["content"], list) for m in messages
                    )
            rows.append(row)
        runs.append(dict(metrics=metrics, rows=rows))
    page = Path(__file__).with_name("review.html").read_text()
    payload = json.dumps(runs, ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    with output.open("x") as f:
        f.write(page.replace("/*DATA*/", payload))
