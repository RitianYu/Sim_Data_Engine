"""Select new X5 grasps on a read-only repaired stage, using pre-action geometry only."""

import sys
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.grasp.paths import build
from real2sim.grasp.planning import check_path
from real2sim.motion.io import read, write

from .trial import output_dir, prepare


def reference(old):
    cfg = read(old / "session.json")
    rev = Path(cfg["scene"])
    base = Path(cfg["source_pair"])
    expected, _ = prepare(base, rev, cfg["gpus"][0])
    if cfg != expected or not read(old / "physical.json")["same_actions"]:
        raise ValueError("expected a verified fixed-action overlay trial")
    return rev, cfg, read(base / "run/work/planning.json")["grasp"]


def path(rev, cal, q, arm, g):
    center = np.asarray(g["center_base_m"])
    yaw, tilt = g["yaw_rad"], g["tilt_rad"]
    up = Rotation.from_euler("xyz", [tilt, 0, yaw]).as_matrix()[:, 2]
    pre = center + up * g["reach_m"]
    rise = g.get("rise_m", 0.135)
    withdraw = g.get("withdraw_m", 0.0)
    if not (0.065 <= rise <= 0.15 and 0 <= withdraw <= 0.12):
        raise ValueError("unsafe lift vector")
    lift = center + [withdraw * up[0], withdraw * up[1], rise] if g["vertical"] else pre

    def route(home, move, add):
        if "entry_base_m" in g:
            entry = np.array(g["entry_base_m"], float)
            if (
                entry.shape != (3,)
                or not np.isfinite(entry).all()
                or np.linalg.norm(entry) > 0.7
            ):
                raise ValueError("invalid staging point")
            clear = home.copy()
            clear[:3, 3] = entry
            add("clearance", clear)
        for label, p in [("approach", pre), ("pick", center), ("lift", lift)]:
            if label == "lift" and g.get("shelf_exit_m"):
                exit_m = g["shelf_exit_m"]
                if not 0.01 <= exit_m <= 0.16:
                    raise ValueError("invalid shelf clearance")
                away = center + np.array([exit_m * up[0], exit_m * up[1], 0.024])
                move("withdraw", away[:2], away[2], tilt, yaw)
            move(label, p[:2], p[2], tilt, yaw)

    req = build(cal, read(rev / "support.json")["panels"], q, route, arm)
    check_path(req, cal, q)
    req["grasp"] = g
    return req


def offsets(seed, delta):
    # [yaw change in degrees, z mm, lateral mm, absolute tilt degrees, approach mm, lift along world Z]
    if (
        not isinstance(delta, (tuple, list))
        or len(delta) not in (6, 7)
        or not all(type(x) in (int, float) for x in delta)
        or not np.isfinite(delta).all()
    ):
        raise ValueError(
            "expected six finite parameters and an optional jaw-axis offset"
        )
    az, dz, lateral, tilt, approach, vertical = delta[:6]
    axial = delta[6] if len(delta) > 6 else 0
    if not (
        abs(az) <= 360
        and abs(dz) <= 45
        and abs(lateral) <= 45
        and abs(axial) <= 32
        and abs(tilt) <= 67
        and 80 <= approach <= 165
        and vertical in (0, 1)
    ):
        raise ValueError("unsafe grasp parameters")
    yaw = (seed["yaw_rad"] + np.deg2rad(az) + np.pi) % (2 * np.pi) - np.pi
    if not (
        abs(np.sin(np.deg2rad(az / 2))) > 0.01
        or abs(np.deg2rad(tilt) - seed["tilt_rad"]) > 0.015
        or np.hypot(dz, lateral) >= 1.5
        or abs(axial) >= 1.5
    ):
        raise ValueError("unchanged grasp")
    axis = np.array([np.cos(yaw), np.sin(yaw), 0.0])
    center = (
        np.array(seed["center_base_m"]) * 1000
        + axial * axis
        + np.array([-axis[1] * lateral, axis[0] * lateral, dz])
    )
    return center, axis, yaw, np.deg2rad(tilt)


def default_seeds(seed):
    tilt = float(np.rad2deg(seed["tilt_rad"]))
    return [
        [az, z, y, tilt, 127, int(abs(tilt) < 20)]
        for az, z, y in [
            (0, -5, 0),
            (0, -9, 0),
            (6, -6, 0),
            (-6, -6, 0),
            (0, -4, 12),
            (0, -4, -12),
            (18, -5, 0),
            (-18, -5, 0),
            (0, 7, 0),
            (90, -6, 0),
            (-90, -6, 0),
        ]
    ]


def generate(old, out, options):

    if options is not None and (not isinstance(options, list) or not options):
        raise ValueError("nonempty seed list required")
    rev, cfg, seed = reference(old)
    out = output_dir(out, old, rev)
    arm = cfg["operation"]["arm"]
    obj = cfg["operation"]["target"]
    rows, rejected = screen(rev, old / "settle/states.npz", arm, obj, seed, options)
    write(
        out / "candidates.json",
        {
            "source": str(old),
            "revision": str(rev),
            "target": obj,
            "arm": arm,
            "seed": seed,
            "ranked": rows,
            "rejected": rejected,
        },
        exclusive=True,
    )
    print("poses", obj, len(rows), "rejected", len(rejected), flush=True)


def screen(rev, states, arm, obj, seed, options, *, stage=None, include_seed=False):
    from . import gripper, usd
    from .common import pose

    cal = read(rev / "scene/calibration.json")
    names = read(rev / "scene/bodies.json")
    stage = stage or usd.open_stage(rev / "scene/ready.usdc")
    skin = usd.mesh(stage, "/Props/" + obj)
    visual = gripper.tree(skin)
    proxies = gripper.shapes(usd.primitives(stage, "/Props/" + obj))
    with np.load(states) as a:
        rigs, _ = gripper.fingers(stage, names, a)
        M = pose(a, names.index(obj))
        q = a["qpos"][-1]
    W = np.array(cal["T_world_base"])
    rows = []
    rejected = []
    for i, d in enumerate(options or default_seeds(seed)):
        if d is None and include_seed:
            yaw, tilt = seed["yaw_rad"], seed["tilt_rad"]
            axis = np.array([np.cos(yaw), np.sin(yaw), 0.0])
            center = np.array(seed["center_base_m"]) * 1000
            d = [0, 0, 0, float(np.degrees(tilt)), 127, int(abs(tilt) < 0.35)]
        else:
            center, axis, yaw, tilt = offsets(seed, d)
        R = W[:3, :3]
        angle = np.arctan2(*(R @ axis)[:2][::-1])
        up = R @ Rotation.from_euler("xyz", [tilt, 0, yaw]).as_matrix()[:, 2]

        def probe(center, angle=angle, up=up, R=R):
            hit = gripper.contact(
                visual, proxies, rigs[arm], M, angle, R @ center + 1000 * W[:3, 3], up
            )
            if "error_mm" not in hit:
                raise ValueError("unbracketed contact")
            return hit

        try:
            hit = probe(center)
            shift = (hit["offsets_mm"][0] - hit["offsets_mm"][1]) * 0.5
            if abs(shift) > 17:
                raise ValueError("unbalanced grasp")
            if abs(shift) > 0.25:
                center += shift * axis
                hit = probe(center)
            if not 9 <= hit["width_mm"] <= 84 or hit["error_mm"] > 3:
                raise ValueError("infeasible width or surface mismatch")
            if not include_seed and (
                np.linalg.norm(center - 1000 * np.array(seed["center_base_m"])) < 1.4
                and abs(yaw - seed["yaw_rad"]) < 0.016
                and abs(tilt - seed["tilt_rad"]) < 0.016
            ):
                raise ValueError("duplicate")
            g = {
                "center_base_m": (center * 0.001).tolist(),
                "yaw_rad": float(yaw),
                "tilt_rad": float(tilt),
                "span_m": hit["width_mm"] * 0.001,
                "vertical": bool(d[5]),
                "reach_m": d[4] * 0.001,
            }
            req = path(rev, cal, q, arm, g)
            score = round(max(0, hit["error_mm"] - 0.35) * 2 + i * 0.11, 4)
            rows.append(
                {
                    "index": i,
                    "delta": d,
                    "score": score,
                    "request": req,
                    "pads_mm": hit["pads_mm"],
                    "offsets_mm": hit["offsets_mm"],
                }
            )
        except ValueError as exc:
            rejected.append({"index": i, "delta": d, "reason": str(exc)})
    rows.sort(key=lambda x: x["score"])
    return rows, rejected


if __name__ == "__main__":
    generate(
        Path(sys.argv[1]).resolve(),
        Path(sys.argv[2]).resolve(),
        read(Path(sys.argv[3])) if len(sys.argv) > 3 else None,
    )
