"""Read-only paired native X5 inspection."""

from pathlib import Path
import numpy as np
from real2sim.engine import read, write
from .server import serve_routes, ui


def serve(root, doc, port):
    routes = {
        "/": ui / "x5.html",
        "/x5.js": ui / "x5.js",
        "/data.json": root / "viewer.json",
    }
    rows = {}
    for k, history in doc["attempts"].items():
        for row in history:
            case = Path(row["path"])
            key = k if row["static"] else k + "-original"
            rows[key] = {name: v for name, v in row.items() if name != "path"}
            arm = 0 if row["side"] == "left" else 1
            apple = read(case / "scene/bodies.json").index("apple")
            data = dict(actions=read(case / "actions.json"))
            for backend in ("real", "dojo"):
                path = case / backend
                for img in (path / "preview").glob("*.png"):
                    routes[f"/{key}/{backend}/{img.name}"] = img
                with (
                    np.load(path / "robot.npz") as a,
                    np.load(path / "states.npz") as raw,
                ):
                    s = slice(1500, None, 10)
                    data[backend] = (
                        np.column_stack(
                            [
                                a["eef_base"][s, arm, :3] * 1000,
                                a["finger_gap_m"][s, arm] * 1000,
                                raw["xpos"][s, apple, 2] * 1000,
                            ]
                        )
                        .round(5)
                        .tolist()
                    )
            trace = root / f"trace-{key}.json"
            write(trace, data)
            routes[f"/{key}.json"] = trace
    write(routes["/data.json"], rows)
    serve_routes(root, port, routes.get)
