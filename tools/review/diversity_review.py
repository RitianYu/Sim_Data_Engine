"""Make an offline three-camera reviewer for a measured cuRobo comparison."""

import json
import sys
from pathlib import Path

from real2sim.motion.io import read, turn
from real2sim.motion.protocol import CAMERAS, image_block


def frame_pairs(root, count):
    stages = [m["stage"] for m in read(root / "work/macros.json")]
    frames = []
    for j in range(count + 1):
        d = turn(root, j)
        cmd = read(d / "command.json")
        obs = read(d / "obs.json")
        stage = (
            "finish" if cmd["finish"] else stages[j] if j < len(stages) else "settle"
        )
        result = None if cmd["finish"] else read(d / "result.json")
        after = None if cmd["finish"] else read(turn(root, j + 1) / "obs.json")
        if after and result["end"] != after["step"]:
            raise ValueError("invalid sample pair")
        files = [d / f"cam_{name}.png" for name in CAMERAS]
        images = [image_block(p.read_bytes())["image_url"]["url"] for p in files]
        frames.append(
            {
                "obs": obs,
                "stage": stage,
                "action": cmd.get("action"),
                "after": after,
                "outcome": result and result["outcome"],
                "images": images,
            }
        )
    return frames


def review(source, destination):
    data = read(source)
    for r in data["attempts"]:
        if not r["verified"]:
            continue
        root = Path(r["folder"]) / "run"
        r["frames"] = frame_pairs(root, r["turns"])
    template = Path(__file__).with_suffix(".html").read_text()
    payload = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("<", r"\u003c")
    with destination.open("x") as stream:
        stream.write(template.replace("__RESULT__", payload))


if __name__ == "__main__":
    review(*[Path(s) for s in sys.argv[1:]])
