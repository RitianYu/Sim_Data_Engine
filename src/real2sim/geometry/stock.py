"""Reusable object-frame grasps. Measurements in metres, radians and right-handed SE(3)."""

import sys
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.motion.io import read, write

from .common import pose
from .poses import default_seeds, screen


def base_object(states, names, obj, cal):
    T = pose(states, names.index(obj))
    T[:3, 3] *= 0.001
    return np.linalg.inv(np.asarray(cal["T_world_base"])) @ T


def matrix(grasp):
    g = np.eye(4)
    g[:3, 3] = grasp["center_base_m"]
    g[:3, :3] = Rotation.from_euler(
        "xyz", [grasp["tilt_rad"], 0.0, grasp["yaw_rad"]]
    ).as_matrix()
    return g


def project(row, T_base_object, version):
    if version != row["version"]:
        raise ValueError("stale physical profile")
    a = np.asarray(T_base_object, dtype=float)
    b = np.asarray(row["T_object_grasp"], dtype=float)
    for m in (a, b):
        if (
            m.shape != (4, 4)
            or not np.isfinite(m).all()
            or not np.allclose(m[3], [0, 0, 0, 1])
            or not np.allclose(m[:3, :3].T @ m[:3, :3], np.eye(3), atol=1e-6)
            or not np.isclose(np.linalg.det(m[:3, :3]), 1)
        ):
            raise ValueError("expected SE(3)")
    t = a @ b
    return t


def transformed_grasp(record, T_base_object, version):
    t = project(record, T_base_object, version)
    yaw = np.arctan2(t[1, 0], t[0, 0])
    tilt = np.arctan2(t[2, 1], t[2, 2])
    g = dict(
        center_base_m=t[:3, 3].tolist(),
        yaw_rad=float(yaw),
        tilt_rad=float(tilt),
        span_m=record["span_m"],
        reach_m=record["reach_m"],
        vertical=record["vertical"],
        **{
            k: record[k]
            for k in (
                "rise_m",
                "withdraw_m",
                "max_step_m",
                "entry_base_m",
                "shelf_exit_m",
            )
            if k in record
        },
    )
    if (
        not np.allclose(matrix(g), t, atol=1e-6)
        or not 0.009 <= g["span_m"] <= 0.084
        or not 0.08 <= g["reach_m"] <= 0.165
        or type(g["vertical"]) is not bool
    ):
        raise ValueError("grasp requires rescreening after rotation or scale change")
    return g


def stored(scene, target, index):
    if type(index) is not int or index < 0:
        raise ValueError("invalid grasp index")
    choices = read(scene / "grasps.json").get(target, [])
    if index >= len(choices):
        raise ValueError("no verified grasp at this index")
    x = choices[index]
    if (
        x["object"] != target
        or x["version"] != read(scene / "build.json")["objects"][target]["version"]
    ):
        raise ValueError("stale stored grasp")
    return x


def request_for(scene, cal, op, variant):
    from .poses import path

    if variant != 0:
        raise ValueError("select a grasp by index, with variant zero")
    obj = op["target"]
    x = stored(scene, obj, op["stored_grasp"])
    if x["arm"] != op["arm"]:
        raise ValueError("wrong active arm")
    with np.load(scene / "scene/settle/raw.npz") as z:
        T = base_object(z, read(scene / "scene/bodies.json"), obj, cal)
        g = transformed_grasp(
            x, T, read(scene / "build.json")["objects"][obj]["version"]
        )
        return path(scene, cal, z["qpos"][-1], op["arm"], g)


def saved_pose(entry, cal):
    w = np.linalg.inv(cal["T_world_base"])
    angle = entry["yaw_world_rad"]
    axis = w[:3, :3] @ [np.cos(angle), np.sin(angle), 0.0]
    yaw = np.arctan2(axis[1], axis[0])
    v = w[:3, :3] @ np.asarray(entry["outward_world"])
    tilt = np.arctan2(v[0] * np.sin(yaw) - v[1] * np.cos(yaw), v[2])
    center = (w @ np.r_[entry["center_world_m"], 1])[:3]
    return {
        "center_base_m": center.tolist(),
        "yaw_rad": float(yaw),
        "tilt_rad": float(tilt),
    }


def sample(scene, settle, out, expanded=False):
    options = read(out / "origin.json") if (out / "origin.json").is_file() else {}
    subset = options.get("targets")
    if subset:
        expanded = True
    from . import usd

    stage = usd.open_stage(scene / "scene/ready.usdc")
    inv = read(scene / "pick_inventory.json")
    meta = read(scene / "build.json")
    names = read(scene / "scene/bodies.json")
    cal = read(scene / "scene/calibration.json")
    rows = {}
    states = settle / "settle/states.npz"
    with np.load(states) as z:
        for obj in inv["eligible"]:
            if subset and obj not in subset:
                continue
            candidates = []
            reasons = []
            T = base_object(z, names, obj, cal)
            arms = dict(inv["objects"][obj]["arms"])
            if subset:
                for arm in ("left", "right"):
                    arms.setdefault(arm, next(iter(arms.values())))
            for arm, ref in arms.items():
                seed = saved_pose(ref, cal)
                degree = float(np.degrees(seed["tilt_rad"]))
                degree = float(np.clip(degree, -66, 66))
                choices = [
                    None,
                    *default_seeds({**seed, "tilt_rad": float(np.deg2rad(degree))}),
                ]
                if expanded:
                    choices += [
                        [yaw, height, side, tilt, dist, int(abs(tilt) < 30)]
                        for yaw, height, side in [
                            (0, -15, 0),
                            (0, -23, 0),
                            (0, -27, 0),
                            (35, -5, 0),
                            (-35, 5, 0),
                            (60, -5, 0),
                            (-60, -5, 0),
                            (0, -5, 24),
                            (0, -5, -24),
                            (0, 11, 0),
                            (180, 0, 0),
                        ]
                        for tilt, dist in ((degree, 115), (-45, 111), (0, 105))
                    ]
                    choices += [
                        [0, 1, dy, degree, 127, int(abs(degree) < 20), dx]
                        for dy in (-9, 9, -19, 19)
                        for dx in (-20, 20, -12, 12)
                    ]
                if subset:
                    # A 127 mm retreat at 66 degrees only lifts 52 mm. Keep the side
                    # approach, but search independent vertical withdrawals and more yaw.
                    choices = [
                        [0, -2, 0, degree, 116, 1],
                        [0, -8, 0, degree, 125, 1],
                        [0, 4, 0, degree, 125, 1],
                        [0, -3, 0, degree, 154, 0],
                        [0, -5, 0, 0, 95, 1],
                        *[
                            [az, z, 0, a, dist, 1]
                            for a, dist in (
                                (degree, 110),
                                (0, 95),
                                (-48, 117),
                                (48, 117),
                            )
                            for az, z in [
                                (0, -4),
                                (0, -12),
                                (0, 9),
                                (12, -4),
                                (-12, -4),
                                (30, -7),
                                (-30, -7),
                                (60, -6),
                                (-60, -6),
                                (90, -2),
                                (-90, -2),
                                (180, -4),
                            ]
                        ],
                        *[
                            [0, z, dy, degree, 120, 1]
                            for z in (-6, 5)
                            for dy in (-17, 17, -8, 8)
                        ],
                        *[
                            d
                            for d in choices
                            if d is not None
                            and (d[5] or d[4] * np.cos(np.deg2rad(d[3])) >= 60)
                        ],
                    ]
                    choices = [
                        d
                        for d in choices
                        if d[0]
                        or abs(d[1]) >= 1.5
                        or abs(d[2]) >= 1.5
                        or abs(np.deg2rad(d[3]) - seed["tilt_rad"]) > 0.015
                        or (len(d) == 7 and abs(d[6]) >= 1.5)
                    ]
                batch, errors = screen(
                    scene,
                    states,
                    arm,
                    obj,
                    seed,
                    choices,
                    stage=stage,
                    include_seed=True,
                )
                reasons.extend(errors)
                for c in batch:
                    g = c["request"]["grasp"]
                    x = np.linalg.inv(T) @ matrix(g)
                    c.update(
                        T_object_grasp=x.tolist(),
                        arm=arm,
                        version=meta["objects"][obj]["version"],
                    )
                    if not np.allclose(project(c, T, c["version"]), matrix(g)):
                        raise ValueError("pose transfer failed")
                    candidates.append(c)
            rows[obj] = {
                "ranked": sorted(candidates, key=lambda c: c["score"]),
                "errors": reasons,
            }
            print(obj, len(candidates), flush=True)
    write(out / "poses.json", rows, exclusive=True)


if __name__ == "__main__":
    sample(*map(Path, sys.argv[1:4]), expanded=len(sys.argv) > 4)
