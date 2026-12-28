"""Screen alternative candidate orders with a warm cuRobo model per robot/world."""

import os
import shutil
import subprocess
import time
from pathlib import Path

from real2sim.motion.io import read, write


def run(row, d, gpu, update):
    from real2sim.motion.session import ISAAC

    poses = Path(row["poses"])
    obj = row["object"]
    ranked = read(poses / "poses.json")[obj]["ranked"]
    if read(poses / "origin.json")["path"] != row["path"]:
        raise ValueError("wrong input")
    requested = [{"index": i, "request": ranked[i]["request"]} for i in row["indices"]]
    update("probe", d)
    write(
        d / "requests.json",
        {"screen": requested, "limit": row.get("limit", 3)},
        exclusive=True,
    )
    subprocess.run(
        [
            "/bin/bash",
            str(ISAAC / "run.sh"),
            str(d),
            "plan",
            str(ISAAC / "curobo_worker.py"),
            str(d / "requests.json"),
        ],
        env=dict(os.environ, GPU=str(gpu)),
        check=True,
        timeout=420,
    )
    results = read(d / "plan/complete.json")
    valid = [int(i) for i, v in results.items() if v == "planned"]
    return {"status": "probed", "candidates": valid, "count": len(results)}


def reuse(trial, cal, req, row):
    from real2sim.motion.expert import compile_plan

    folder = Path(row["planned"])
    if (
        read(folder / "origin.json")["path"] != row["path"]
        or read(folder / "origin.json")["poses"] != row["poses"]
    ):
        raise ValueError("wrong probe scene")
    key = row["rank"]
    if key not in read(folder / "outcome.json")["candidates"] or not any(
        x == {"index": key, "request": req}
        for x in read(folder / "requests.json")["screen"]
    ):
        raise ValueError("changed planning request")
    work = trial / "work"
    write(work / "planning.json", req, exclusive=True)
    tic = time.monotonic()
    shutil.copytree(folder / "plan" / str(key), work / "plan")
    shutil.copyfile(folder / "plan/exit", work / "plan/exit")
    shutil.copyfile(folder / "plan/log", work / "plan/log")
    plan = compile_plan(work / "plan", req, cal)
    write(work / "macros.json", plan)
    write(
        work / "planning_time.json",
        {"wall_s": time.monotonic() - tic, "screen": str(folder)},
    )
    if len(plan) > 30:
        raise ValueError("insufficient macro budget")
    return plan
