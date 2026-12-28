"""Measure contact at actual poses, separately from solver contact and task gates."""

import sys
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, turn, write
from real2sim.tasks.acceptance import evaluate
from real2sim.tasks.trace import trace

from . import gripper, usd
from .common import mm
from .contact_series import verify_repeat
from .trial import output_dir, prepare


def window(signed, contacts, z):
    peak = np.max(abs(signed), axis=1)
    return {
        "samples": len(signed),
        "median_mm": np.median(signed, axis=0).round(4).tolist(),
        "p95_mm": mm(np.percentile(peak, 95)),
        "max_mm": mm(max(peak)),
        "both_contact_frames": int(contacts.sum()),
        "contact_fraction": float(contacts.mean()),
        "exceed_frames": int(sum(peak > 1)),
        "min_lift_mm": mm(min(z)),
        "end_lift_mm": mm(z[-1]),
    }


def analyze(root, actions, out, side):
    from scipy.spatial.transform import Rotation

    cfg = read(root / "session.json")
    folder = Path(cfg["scene"]) / "scene"
    op = cfg["operation"]
    target = op["target"]
    arm = op["arm"]
    names = read(folder / "bodies.json")
    j = names.index(target)
    n = len(actions)
    for i, cmd in enumerate(actions):
        if read(turn(root, i) / "command.json")["action"] != cmd:
            raise ValueError("unmatched motion")
    short = evaluate(root, n, postroll_steps=250)
    extended = evaluate(root, n, postroll_steps=1250)
    a, events = trace(root, n, 1250)
    fingers = [arm + "_link7", arm + "_link8"]
    stamps = np.rint(a["t"] * 250).astype(int)
    contacts = np.zeros((len(stamps), 2), bool)
    for tick, u, v, count in events:
        if not count or target not in (u, v):
            continue
        other = v if u == target else u
        if other in fingers:
            contacts[tick - 1500, fingers.index(other)] = True
    both = contacts.all(axis=1)
    stage = usd.open_stage(folder / "ready.usdc")
    obj = gripper.tree(usd.mesh(stage, "/Props/" + target))
    rot = (
        Rotation.from_quat(np.roll(a["xquat"][:, j], -1, axis=1))
        .as_matrix()
        .transpose(0, 2, 1)
    )
    step = next(
        i for i, act in enumerate(actions) if act[arm + "_gripper"]["width"] < 0
    )
    close = read(turn(root, step) / "result.json")["end"] - 1500
    finish = len(stamps) - 1251
    start = min(
        close, short["steps"]["pinch"] - 1500 if short["steps"]["pinch"] else close
    )
    indices = np.arange(start, len(stamps))
    result = []
    for number, link in enumerate(fingers):
        ix = names.index(link)
        palm = names.index(arm + "_link6")
        skin = gripper.tree(
            usd.mesh(
                stage, f"/World/envs/env_0/robot{int(arm == 'right')}/link{number + 7}"
            )
        )

        def basis(body):
            return (
                rot
                @ Rotation.from_quat(
                    np.roll(a["xquat"][:, body], -1, axis=1)
                ).as_matrix()
            )

        R = basis(ix)
        axis = basis(palm)[:, :, 1] * (1 if number == 0 else -1)
        shifts = (rot @ ((a["xpos"][:, ix] - a["xpos"][:, j]) * 1000.0)[..., None])[
            ..., 0
        ]

        def dist(i, skin=skin, R=R, axis=axis, shifts=shifts):
            return gripper.deviation(
                lambda x: gripper.gap(obj, skin, R[i], shifts[i] + x * axis[i])
            )

        result.append([dist(i) for i in indices])
    signed = np.array(result).T
    heights = (a["xpos"][:, j, 2].astype(float) - a["xpos"][0, j, 2]) * 1000
    np.savetxt(
        out / (side + ".csv"),
        np.column_stack((stamps[indices], contacts[indices], heights[indices], signed)),
        delimiter=",",
        fmt=["%d", "%d", "%d", "%.5f", "%.4f", "%.4f"],
        header="tick,contact7,contact8,lift_mm,link7_mm,link8_mm",
        comments="",
    )

    def period(lo, hi):
        return window(signed[lo - start : hi - start], both[lo:hi], heights[lo:hi])

    windows = {
        "moving": period(close, finish + 1),
        "hold": period(finish + 126, finish + 251),
        "extended_tail": period(finish + 1126, finish + 1251),
        "postroll": period(finish + 1, finish + 1251),
        "all": period(close, len(stamps)),
    }
    snapshots = {}
    for k, i in [
        (f"step_{idx}", read(turn(root, idx) / "obs.json")["step"] - 1500)
        for idx in range(n + 1)
    ] + [(f"hold_{idx}", finish + idx) for idx in [125, 250, 1250]]:
        snapshots[k] = {
            "step": int(stamps[i]),
            "lift_mm": mm(heights[i]),
            "contact": contacts[i].tolist(),
            "pads_mm": signed[i - start].tolist() if i >= start else None,
        }
    ok = (
        short["passed"]
        and extended["passed"]
        and windows["all"]["max_mm"] <= 1
        and windows["postroll"]["contact_fraction"] >= 0.90
    )
    return {
        "task": short,
        "extended": extended,
        "geometry_and_task_pass": bool(ok),
        "windows": windows,
        "keyframes": snapshots,
        "arm": arm,
        "target": target,
        "close_step": step + 1,
        "stopped": sum(
            read(turn(root, i) / "result.json")["outcome"] == "stopped"
            for i in range(n)
        ),
        "settle": read(root / "settle/check.json"),
    }


def compare(trial, repeat, output):
    cfg = read(trial / "session.json")
    pair = Path(cfg["source_pair"])
    revision = Path(cfg["scene"])
    check, actions = prepare(pair, revision, cfg["gpus"][0])
    if check != cfg:
        raise ValueError("stale revision")
    out = output_dir(output, trial, repeat, pair, revision)
    verify_repeat(trial, repeat, len(actions))
    rows = {}
    for side, root in [("original", pair / "replay"), ("revision", trial)]:
        record = analyze(root, actions, out, side)
        rows[side] = record
        print(
            side,
            record["windows"]["hold"],
            record["windows"]["all"]["max_mm"],
            flush=True,
        )
    write(out / "comparison.json", dict(repeated_exactly=True, actions=actions, **rows))


if __name__ == "__main__":
    compare(*map(Path, sys.argv[1:]))
