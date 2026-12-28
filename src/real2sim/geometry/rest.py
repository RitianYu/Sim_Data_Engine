"""Materialize a measured gravity-rest pose in a fresh stage and repeat from rest."""

import shutil
import sys
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, write

from .usd import open_stage


def from_rest(original, run, out):
    if (
        out.exists()
        or run.parent.parent != out.parent.parent.parent
        or not out.is_relative_to(original.parents[2])
    ):
        raise ValueError("new in-run output required")
    if read(run / "session.json")["scene"] != str(original):
        raise ValueError("unmatched stage")
    name = read(original / "scene/bodies.json")
    result = read(run / "outcome.json")
    if result["status"] not in ("drift", "needs_second_settle"):
        raise ValueError("not a rest candidate")
    with (
        np.load(run / "settle/states.npz") as a,
        np.load(original / "scene/initial.npz") as b,
    ):
        data = dict(b)
        x = a["xpos"][-1, 20:]
        q = a["xquat"][-1, 20:]
        if (
            not np.isfinite(x).all()
            or not np.isfinite(q).all()
            or len(a["t"]) != 1501
            or np.linalg.norm(x - data["xpos"][0, 20:], axis=1).max() > 0.035
            or np.linalg.norm(a["xpos"][-126:, 20:] - x, axis=2).max() > 0.001
        ):
            raise ValueError("runaway or unsettled body")
    shutil.copytree(original, out, copy_function=shutil.copyfile)
    spec = read(out / "scene_spec.json")
    inv = read(out / "pick_inventory.json")
    build = read(out / "build.json")
    stage = open_stage(out / "scene/ready.usdc")
    edits = {}
    for i, k in enumerate(name[20:]):
        item = build["objects"][k]
        item.pop("reseat_mm", None)
        if k not in result.get("affected", {}):
            continue
        u = stage.GetPrimAtPath("/Props/" + k)
        old = data["xpos"][0, 20 + i].copy()
        pt = x[i].astype(float).copy()
        pt[2] += 0.00015
        ang = q[i].astype(float) / np.linalg.norm(q[i])
        translate = u.GetAttribute("xformOp:translate")
        orient = u.GetAttribute("xformOp:orient")
        translate.Set(type(translate.Get())(*map(float, pt)))
        orient.Set(type(orient.Get())(*map(float, ang)))
        spec["instances"][k].update(position_m=pt.tolist(), quat_wxyz=ang.tolist())
        data["xpos"][0, 20 + i] = pt
        data["xquat"][0, 20 + i] = ang
        for row in inv["objects"][k]["arms"].values():
            row["center_world_m"] = (
                np.array(row["center_world_m"]) + pt - old
            ).tolist()
        edits[k] = {
            "before_m": old.tolist(),
            "after_m": pt.tolist(),
            "quat_wxyz": ang.tolist(),
        }
    stage.GetRootLayer().Save()
    np.savez_compressed(out / "scene/initial.npz", **data)
    shutil.copyfile(run / "settle/states.npz", out / "scene/settle/raw.npz")
    write(out / "pick_inventory.json", inv)
    write(out / "scene_spec.json", spec)
    write(out / "build.json", dict(build, rest_adjustments=edits))


if __name__ == "__main__":
    from_rest(*map(Path, sys.argv[1:]))
