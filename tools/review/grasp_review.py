"""Render a self-contained local viewer for explicit task runs including failed cases."""

import argparse
import json
from pathlib import Path

from diversity_review import frame_pairs
from real2sim.motion.io import read
from real2sim.motion.replay import verify


def render(folders, destination):
    rows = []
    for folder in folders:
        root = folder / "run"
        r = verify(root, folder / "replay")
        session = read(root / "session.json")
        op = session["operation"]
        grasp = read(root / "work/planning.json")["grasp"]
        steps = read(root / "diagnostic.json")["outcomes"]
        rows.append(
            {
                "case": "/".join(folder.parts[-2:]),
                "layout": read(Path(session["scene"]) / "request.json")["id"],
                "kind": op["kind"],
                "target": op["target"],
                "strategy": op["strategy"],
                "region": grasp["region"],
                "duration": read(folder / "status.json")["wall_s"],
                "stopped": [j for j, s in enumerate(steps) if s != "reached"],
                "turns": r["turns"],
                "report": r,
                "frames": frame_pairs(root, r["turns"]),
            }
        )
    template = Path(__file__).with_suffix(".html").read_text()
    payload = json.dumps(
        rows, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).replace("<", r"\u003c")
    with destination.open("x") as f:
        f.write(template.replace("__RESULT__", payload))


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("folders", type=Path, nargs="+")
    arg.add_argument("--output", type=Path, required=True)
    a = arg.parse_args()
    render([f.resolve() for f in a.folders], a.output)
