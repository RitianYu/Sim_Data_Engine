"""Physics-only cuRobo replanning. Keep diagnostics outside all accepted scenes."""

from pathlib import Path

import numpy as np

from real2sim.measure import mat
from real2sim.motion import expert
from real2sim.motion.io import read, turn, write
from real2sim.motion.session import ISAAC

from .poses import path, reference
from .trial import output_dir, rollout


def equivalent(left, right):
    if isinstance(left, dict):
        return (
            isinstance(right, dict)
            and left.keys() == right.keys()
            and all(equivalent(v, right[k]) for k, v in left.items())
        )
    if isinstance(left, list):
        return (
            isinstance(right, list)
            and len(left) == len(right)
            and all(equivalent(x, y) for x, y in zip(left, right, strict=True))
        )
    if isinstance(left, float):
        return type(right) in (float, int) and abs(left - right) <= 1e-6
    return left == right


def binding(file, rank, gpu):
    batch = read(file)
    old = Path(batch["source"])
    rev, cfg, seed = reference(old)
    op = cfg["operation"]
    if (
        rank < 0
        or rank >= len(batch["ranked"])
        or (batch["seed"], batch["revision"], batch["arm"], batch["target"])
        != (seed, str(rev), op["arm"], op["target"])
    ):
        raise ValueError("stale or mismatched pose set")
    cal = read(rev / "scene/calibration.json")
    row = batch["ranked"][rank]
    req = row["request"]
    with np.load(old / "settle/states.npz") as a:
        rebuilt = path(rev, cal, a["qpos"][-1], op["arm"], req["grasp"])
        if not equivalent(rebuilt, req):
            raise ValueError("path request differs from candidate")
    cfg.update(
        gpus=[gpu],
        replan={
            "file": str(file),
            "rank": rank,
            "previous": str(old),
            "grasp": req["grasp"],
        },
        diagnostic_only=True,
    )
    # Old-region and inventory selectors do not describe a new grasp.
    cfg["operation"] = {
        k: v
        for k, v in op.items()
        if k in ("arm", "target", "kind", "hold_seconds", "profile")
    }
    return cfg, req, cal


def decision(root, plan, cfg, cal, i):
    d = turn(root, i)
    with np.load(d / "snapshot.npz") as a:
        p = a["xpos"][0, [8, 17]]
        q = a["xquat"][0, [8, 17]]
        links = np.linalg.inv(cal["T_world_base"]) @ mat(p, q)
        links[:, :3, 3] += links[:, :3, 0] * cal["tcp_m"]
        snap = {"T_base_eef": links[None], "qpos": a["qpos"]}
        return expert.measured_action(plan, i, snap, cal, cfg)["action"]


def checked(root):
    cfg = read(root / "session.json")
    p = cfg["replan"]
    expected, req, cal = binding(Path(p["file"]), p["rank"], cfg["gpus"][0])
    if expected != cfg or read(root / "work/planning.json") != req:
        raise ValueError("changed planning inputs")
    plan = expert.compile_plan(root / "work/plan", req, cal)
    if not plan or len(plan) > cfg["limit"] or plan != read(root / "work/macros.json"):
        raise ValueError("invalid plan")
    actions = []
    for i in range(len(plan)):
        a = decision(root, plan, cfg, cal, i)
        if a != read(turn(root, i) / "command.json")["action"]:
            raise ValueError("measured command differs")
        actions.append(a)
    if read(root / "physical.json")["turns"] != len(plan):
        raise ValueError("action count")
    return cfg, actions


def run(file, rank, gpu, out):
    cfg, req, cal = binding(file.resolve(), rank, gpu)
    old = Path(cfg["replan"]["previous"])
    out = output_dir(out, old, Path(cfg["scene"]), file.parent)
    write(out / "session.json", cfg)
    plan = expert.solve_request(out, cfg, cal, ISAAC, req)

    def predict(i):
        move = decision(out, plan, cfg, cal, i)
        write(
            turn(out, i) / "decision.json", {"action": move, "stage": plan[i]["stage"]}
        )
        return move

    rollout(cfg, out, gpu, len(plan), predict, False)
    checked(out)


def replay(root, gpu, out):
    cfg, actions = checked(root)
    out = output_dir(out, root, Path(cfg["scene"]), Path(cfg["replan"]["previous"]))
    cfg["gpus"] = [gpu]
    write(out / "session.json", cfg)
    rollout(cfg, out, gpu, len(actions), actions.__getitem__, False)
