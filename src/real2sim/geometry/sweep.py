"""Rescreen hard cases along measured asset axes, allowing short lifts and shelf withdrawal."""

import sys
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, write

from . import usd
from .poses import path, screen
from .stock import base_object, matrix


def sweep(s, settle, out):
    spec = read(out / "origin.json")
    st = usd.open_stage(s / "scene/ready.usdc")
    names = read(s / "scene/bodies.json")
    cal = read(s / "scene/calibration.json")
    build = read(s / "build.json")
    states = settle / "settle/states.npz"
    records = {}
    with np.load(states) as z:
        for obj in spec["targets"]:
            t = base_object(z, names, obj, cal)
            yaw = float(np.arctan2(t[1, 0], t[0, 0]))
            mesh = usd.mesh(st, "/Props/" + obj)[0]
            lo, hi = mesh.min(axis=0), mesh.max(axis=0)
            dims = hi - lo
            height = float(dims[2])
            bottom = float(lo[2])
            long = 90 if dims[0] > dims[1] else 0
            center = t[:3, 3].copy()
            # Start at the centre of mass. Keep distance to the actual support.
            base = max(bottom + 6.0, min(0.0, float(hi[2]) - 3.0))
            center[2] += base / 1000
            seed = {"center_base_m": center.tolist(), "yaw_rad": yaw, "tilt_rad": 0.0}
            deltas = []
            for az in (long, long + 180, long + 90, long - 90):
                for tilt in (0, -24, 24, -52, 52, -66, 66):
                    for dz in (
                        -2.0,
                        3.0,
                        min(0.22 * height, 23.0),
                        max(-0.24 * height, -27.0),
                    ):
                        if base + dz < bottom + 3:
                            continue
                        dist = 90 if abs(tilt) < 26 else 110
                        deltas.append([az, round(dz, 2), 0, tilt, dist, 1])
                for side in (-15, -7, 7, 15):
                    for tilt in (0, -52, 52):
                        deltas.append([az, 2, side, tilt, 100, 1])
                for step in (-10, 10, -27, 27):
                    deltas.append([az + step, -3, 0, 0, 92, 1])
            deltas = [
                d
                for d in deltas
                if d[0] or abs(d[1]) >= 1.5 or abs(d[2]) >= 1.5 or d[3]
            ]
            rows = []
            reject = []
            for arm in ("left", "right"):
                options, errors = screen(
                    s, states, arm, obj, seed, deltas, stage=st, include_seed=True
                )
                reject.extend(errors)
                for x in options:
                    g = x["request"]["grasp"]
                    width = g["span_m"] * 1000
                    g.update(
                        rise_m=0.082,
                        withdraw_m=0.045 if abs(g["tilt_rad"]) > 0.6 else 0.0,
                    )
                    try:
                        req = path(s, cal, z["qpos"][-1], arm, g)
                    except ValueError:
                        continue
                    offset = (np.array(g["center_base_m"]) - t[:3, 3]) * 1000
                    fit = max(abs(v) for v in x["pads_mm"])
                    score = (
                        fit * 3
                        + 0.09 * np.linalg.norm(offset[:2])
                        + 0.04 * abs(offset[2] - 2)
                        + 0.5 * abs(g["tilt_rad"])
                        + 0.2 * max(0, width - 70)
                        + 0.1 * max(0, 20 - width)
                    )
                    x.update(
                        request=req,
                        score=float(score),
                        arm=arm,
                        version=build["objects"][obj]["version"],
                        T_object_grasp=(np.linalg.inv(t) @ matrix(g)).tolist(),
                    )
                    rows.append(x)
            records[obj] = {
                "ranked": sorted(rows, key=lambda x: x["score"]),
                "errors": reject,
            }
            print(obj, len(rows), flush=True)
    write(out / "poses.json", records, exclusive=True)


if __name__ == "__main__":
    sweep(*map(Path, sys.argv[1:]))
