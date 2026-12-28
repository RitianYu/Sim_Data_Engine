"""Audit newly planned actions at all physical ticks and check exact replay."""

import sys
from pathlib import Path

from real2sim.motion.io import read, turn, write

from .contact import analyze
from .contact_series import verify_repeat
from .trial import output_dir


def audit(root, out, repeat=None):
    cfg = read(root / "session.json")
    count = read(root / "physical.json")["turns"]
    out = output_dir(
        out,
        root,
        Path(cfg["scene"]),
        Path(cfg["replan"]["previous"]),
        *([repeat] if repeat else []),
    )
    if repeat is not None:
        verify_repeat(root, repeat, count)
    actions = [read(turn(root, i) / "command.json")["action"] for i in range(count)]
    result = analyze(root, actions, out, "replanned")
    physical = read(root / "physical.json")
    if (
        physical["physical"] != result["task"]
        or physical["extended"] != result["extended"]
    ):
        raise ValueError("changed task score")
    write(
        out / "assessment.json",
        {
            "source": str(root),
            "previous": cfg["replan"]["previous"],
            "repeat": str(repeat) if repeat else None,
            "repeated_exactly": repeat is not None,
            "actions": actions,
            "replanned": result,
        },
        exclusive=True,
    )
    print(
        "assessment",
        result["task"]["passed"],
        result["geometry_and_task_pass"],
        result["windows"]["all"]["max_mm"],
        flush=True,
    )


if __name__ == "__main__":
    audit(*map(Path, sys.argv[1:]))
