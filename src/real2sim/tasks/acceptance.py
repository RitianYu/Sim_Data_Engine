"""Measured pick, place_in and place_on gates for the released X5 scene."""

from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.grasp.affordance import bounds, require, rot
from real2sim.motion.io import read, turn

from .lounge.transfer import evaluate as transfer
from .trace import LIMITS, runs, trace

THRESHOLDS = {**LIMITS, "lift_m": 0.055, "place_radius_m": 0.045, "neighbor_m": 0.025}


def criteria(cfg):
    return THRESHOLDS if "operation" in cfg else LIMITS


def evaluate(root, count, *, postroll_steps=0):
    cfg = read(root / "session.json")
    if "operation" not in cfg:
        return transfer(root, count, postroll_steps=postroll_steps)
    require(cfg["criteria"] == THRESHOLDS, "changed task criteria")
    scene = Path(cfg["scene"])
    a, hits = trace(root, count, postroll_steps)
    commands = [read(turn(root, i) / "command.json") for i in range(count)]
    return score(
        a,
        hits,
        commands,
        read(scene / "scene/bodies.json"),
        read(scene / "scene_spec.json")["cavities"],
        cfg["operation"],
        read(scene / "scene/calibration.json")["T_world_base"],
    )


def score(a, hits, commands, names, cavities, op, world):
    n = len(a["t"])
    require(
        n > 1 and all(np.isfinite(v).all() for v in a.values()), "invalid measurements"
    )
    L = THRESHOLDS
    obj = op["target"]
    src = op.get("source")
    dst = op.get("destination")
    pick = op["kind"] == "pick"
    w = round(L["hold"] * L["hz"])
    tail = slice(-w, None)

    def xyz(k):
        return a["xpos"][:, names.index(k)]

    def orient(k):
        return rot(a["xquat"][:, names.index(k)])

    def touch(k, j):
        contact = np.zeros(n, bool)
        for t, u, v, c in hits:
            if c > 0 and {u, v} == {k, j}:
                require(0 <= t - 1500 < n, "out-of-episode contact")
                contact[t - 1500] = True
        return contact

    def inside(k, j):
        offset = np.einsum("tji,tj->ti", orient(j), xyz(k) - xyz(j))
        cavity = cavities[j]
        return (
            (np.linalg.norm(offset[:, :2], axis=1) < cavity["radius_m"])
            & (offset[:, 2] > cavity["floor_m"])
            & (offset[:, 2] < cavity["height_m"])
        )

    lo, hi = bounds(op["profile"]["colliders"], orient(obj))
    center = xyz(obj) + (lo + hi) / 2
    arm = op.get("arm", "left")
    require(arm in ("left", "right"), "invalid arm")
    other = "right" if arm == "left" else "left"
    pinch0, pinch1 = [touch(obj, arm + "_link" + str(k)) for k in (7, 8)]
    pinch = pinch0 & pinch1
    any_finger = (
        pinch0 | pinch1 | touch(obj, other + "_link7") | touch(obj, other + "_link8")
    )
    floor = (
        xyz(src)[:, 2] + cavities[src]["height_m"] if src else xyz(obj)[0, 2] + lo[0, 2]
    )
    clearance = xyz(obj)[:, 2] + lo[:, 2] - floor
    elevated = (
        (center[:, 2] - center[0, 2] >= L["lift_m"])
        & (clearance >= L["clearance"])
        & ~touch(obj, src or "table")
    )
    supported = touch(obj, src or "table")
    start = supported[: min(n, 10)].any() and (not src or inside(obj, src)[0])
    if not pick:
        goal = (
            xyz(dst)[:, :2]
            if dst != "table"
            else (np.asarray(world) @ np.r_[op["xy_base_m"], 0, 1])[:2]
        )
        distance = np.linalg.norm(center[:, :2] - goal, axis=1)
        target = inside(obj, dst) if dst != "table" else distance <= L["place_radius_m"]
        start = start and not target[0]
    bridge = pinch.copy()
    for x, y in runs(~pinch):
        if x and y < n and y - x <= L["allowed_dropouts"]:
            bridge[x:y] = True
    steps = dict.fromkeys(["pinch", "lift", "carry", "release"])
    close = [
        c["step"] - 1500 for c in commands if c["action"][arm + "_gripper"]["width"] < 0
    ]
    opening = [
        c["step"] - 1500 for c in commands if c["action"][arm + "_gripper"]["width"] > 0
    ]
    for x, y in runs(bridge):
        if not any(c <= x for c in close) or pinch[x:y].sum() < L["min_pinch_steps"]:
            continue
        steps["pinch"] = x
        up = np.flatnonzero(elevated[x:y] & pinch[x:y]) + x
        if not len(up):
            continue
        step = int(up[0])
        steps["lift"] = step
        if pick:
            if y == n:
                break
            continue
        moved = up[distance[step] - distance[up] >= L["carry_distance"]]
        if not len(moved):
            continue
        steps["carry"] = int(moved[0])
        if any(steps["carry"] <= o <= y for o in opening):
            released = np.flatnonzero(~any_finger[y:]) + y
            if len(released):
                steps["release"] = int(released[0])
                break
    speed = np.linalg.norm(np.diff(xyz(obj), axis=0), axis=1) * L["hz"]
    upright = all(np.min(orient(k)[:, 2, 2]) > 0.9 for k in (src, dst) if k in cavities)
    protected = True
    if src:
        for k in names[20:]:
            if k not in (obj, src) and inside(k, src)[0] and touch(k, src)[:10].any():
                protected &= bool(
                    inside(k, src).all()
                    and touch(k, src)[tail].mean() >= L["contact_fraction"]
                    and np.linalg.norm(xyz(k)[-1] - xyz(k)[0]) <= L["neighbor_m"]
                )
    gates = {
        "valid_start": start,
        "pinch": steps["pinch"] is not None,
        "lift": steps["lift"] is not None,
        "upright": upright,
        "neighbors": protected,
    }
    if pick:
        fraction = pinch[tail].mean()
        gates["held"] = (
            n > w
            and elevated[tail].all()
            and fraction >= L["contact_fraction"]
            and bridge[tail].all()
            and pinch[-1]
            and steps["lift"] is not None
            and steps["lift"] <= n - w
        )
    else:
        fraction = touch(obj, dst)[tail].mean()
        gates.update(
            carry=steps["carry"] is not None,
            release=steps["release"] is not None,
            inside_target=target[-1],
            stable=n > w
            and steps["release"] is not None
            and steps["release"] <= n - w
            and target[tail].all()
            and fraction >= L["contact_fraction"]
            and not any_finger[tail].any()
            and speed[tail].max() < L["settled_speed"],
        )
        tools = a["T_base_eef"]
        delta = tools[-1, :, :3, :3] @ tools[0, :, :3, :3].transpose(0, 2, 1)
        gates["home"] = (
            np.linalg.norm(tools[-1, :, :3, 3] - tools[0, :, :3, 3], axis=1).max()
            <= L["home_pos"]
            and Rotation.from_matrix(delta).magnitude().max() <= L["home_angle"]
        )
    return {
        "gates": {k: bool(v) for k, v in gates.items()},
        "passed": bool(all(gates.values())),
        "steps": {
            k: int(v) + 1500 if v is not None else None for k, v in steps.items()
        },
        "arm": arm if steps["pinch"] is not None else None,
        "peak_lift_m": float((center[:, 2] - center[0, 2]).max()),
        "peak_clearance_m": float(clearance.max()),
        "support_fraction": float(fraction),
        "final_speed_peak_m_s": float(speed[tail].max()),
    }
