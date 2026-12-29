"""Static, target-free X5 pick screening. Neither a planner nor a grasp verifier."""

from collections import Counter
from copy import copy

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.grasp.affordance import bounds, describe, jaw, local_regions, rot
from real2sim.robots.kinematics import solve
from real2sim.robots.x5 import TCP
from real2sim.tasks.lounge.layout import Reach

MIN_PIXELS = 100
PREGRASP = 0.127


def boxes(parts, R, origin):
    for p in parts:
        if p["shape"] == "prism":
            xy = np.asarray(p["polygon"])
            yield np.r_[xy.min(0), p["z"] - p["thickness"]], np.r_[xy.max(0), p["z"]]
        else:
            lo, hi = bounds([p], R)
            yield origin + lo, origin + hi


def blocked(point, axis, obstacles):
    # Open pads sweep down from the pre-grasp. Keep a separate palm envelope.
    for key, (lo, hi) in obstacles:
        if hi[2] < point[2] - 0.007 or lo[2] > point[2] + PREGRASP + TCP:
            continue
        uv = np.clip(point[:2], lo[:2], hi[:2])
        if hi[2] >= point[2] + 0.070 and np.linalg.norm(uv - point[:2]) < 0.057:
            return key
        for sign in (-1, 1):
            xy = (point + sign * 0.049 * axis)[:2]
            if np.linalg.norm(xy - np.clip(xy, lo[:2], hi[:2])) < 0.007:
                return key


def endpoints(reach, j, point, rotation, outward=None):
    q = reach.home[j].copy()
    out = []
    if outward is None:
        outward = np.array([0.0, 0.0, 1.0])
    for dz in (PREGRASP, 0):
        q = solve(
            reach.links,
            reach.mounts[j],
            q,
            point + outward * dz,
            desired=rotation,
            tip_m=TCP,
        )
        if ((q < reach.limits[:, 0]) | (q > reach.limits[:, 1])).any():
            raise ValueError("joint limit")
        out.append(q.round(7).tolist())
    return out


def swept_hand(point, axis, outward, obstacles):
    # Conservative swept boxes for two open fingers and palm, in world axes.
    cross = np.cross(axis, outward)
    for start, end, width, depth in (
        (0.064, TCP + 0.054, 0.09, 0.037),
        (-0.007, 0.069, 0.008, 0.016),
    ):
        extent = (
            np.abs(outward) * (end + PREGRASP - start) / 2
            + np.abs(axis) * width
            + np.abs(cross) * depth
        )
        for side in [0] if start > 0 else [-0.049, 0.049]:
            c = point + side * axis + outward * (start + end + PREGRASP) / 2
            for name, (lo, hi) in obstacles:
                if (hi >= c - extent).all() and (lo <= c + extent).all():
                    return name


def screen(bundle, cal, names, raw, pixels, *, enclosed=False):
    args = (bundle, cal, names, raw, pixels)
    first = _screen(*args, enclosed=enclosed, fitted=False)
    if first["eligible"]:
        return first
    # A sole is only a support proxy. Retry empty inventories using a continuous
    # sidewall region with identical pixel, obstacle, jaw and IK checks.
    return _screen(*args, enclosed=enclosed, fitted=True)


def _screen(bundle, cal, names, raw, pixels, *, enclosed, fitted):
    reach = Reach(cal, raw["qpos"][-1])
    origin = {k: raw["xpos"][-1, i] for i, k in enumerate(names)}
    R = {k: rot(raw["xquat"][-1, i]) for i, k in enumerate(names)}
    obstacles = []
    dynamic = {}
    for k, obj in bundle.instances.items():
        physics = bundle.body(k)
        if physics["body"] == "dynamic":
            asset = obj["asset_id"]
            dynamic[k] = describe(asset, bundle.assets[asset], physics)
        for box in boxes(
            physics["colliders"], R.get(k, np.eye(3)), origin.get(k, np.zeros(3))
        ):
            obstacles.append((k, box))

    rows = {}
    for k, profile in dynamic.items():
        obj = bundle.instances[k]
        role = obj.get("role", "manipulable")
        row = rows[k] = dict(
            support=obj.get("panel", obj.get("support")),
            role=role,
            pixels=pixels[k],
            arms={},
            rejected={},
        )
        if role != "manipulable" or pixels[k] < MIN_PIXELS:
            row["reason"] = "clutter" if role != "manipulable" else "visibility"
            continue
        errors = Counter()
        nearby = [(n, b) for n, b in obstacles if n != k]
        regions = []
        selected = local_regions(profile, "taper-body") if fitted else []
        for region in selected or local_regions(profile, None):
            if (
                k in bundle.spec["cavities"]
                and region["kind"] == "box"
                and not region["id"].startswith("handle")
            ):
                errors["unsupported container wall"] += 1
                continue
            regions.append(region)
            # Also test a higher band on round fruit to clear a low bowl rim.
            if region["kind"] == "sphere":
                upper = copy(region)
                upper["offset_m"] = 0.18 * region["span_m"]
                regions.append(upper)
        for region in regions:
            if region["span_m"] < 0.012:
                errors["thin proxy"] += 1
                continue
            seen = set()
            for degrees in (0, 30, -30, 60, -60, 90):
                try:
                    d, yaw = jaw(
                        region, R[k], np.deg2rad(degrees), region.get("offset_m", 0)
                    )
                except ValueError as e:
                    errors[str(e)] += 1
                    break
                if yaw in seen:
                    continue
                seen.add(yaw)
                point = origin[k] + d + [0, 0, 0.002]
                axis = np.array([np.cos(yaw), np.sin(yaw), 0.0])
                approaches = [("top", 0.0)]
                if enclosed:
                    approaches += [
                        ("side", np.pi / 2),
                        ("oblique", np.pi / 3),
                        ("side", -np.pi / 2),
                        ("oblique", -np.pi / 3),
                    ]
                for strategy, angle_offset in approaches:
                    tilt = Rotation.from_rotvec(axis * angle_offset).as_matrix()
                    outward = tilt[:, 2]
                    hit = (
                        swept_hand(point, axis, outward, nearby)
                        if enclosed
                        else blocked(point, axis, nearby)
                    )
                    if hit:
                        errors["blocked by " + hit] += 1
                        continue
                    for j, arm in enumerate(("left", "right")):
                        if arm in row["arms"]:
                            continue
                        if np.linalg.norm(point - reach.mounts[j, :3, 3]) > 0.78:
                            errors["reach"] += 1
                            continue
                        for angle in (yaw, yaw + np.pi):
                            desired = (
                                tilt
                                @ Rotation.from_euler("z", angle).as_matrix()
                                @ np.asarray(cal["R_link6_gripper"]).T
                            )
                            try:
                                q = endpoints(reach, j, point, desired, outward)
                            except ValueError:
                                errors["ik_or_limits"] += 1
                                continue
                            row["arms"][arm] = dict(
                                **(
                                    dict(
                                        approach=strategy,
                                        outward_world=outward.round(7).tolist(),
                                    )
                                    if enclosed
                                    else {}
                                ),
                                region=region["id"],
                                span_m=region["span_m"],
                                yaw_world_rad=float(angle),
                                center_world_m=point.round(7).tolist(),
                                pregrasp_and_contact_q_rad=q,
                            )
                            break
                if len(row["arms"]) == 2:
                    break
            if len(row["arms"]) == 2:
                break
        row["rejected"] = dict(errors)
        if not row["arms"]:
            row["reason"] = (
                errors.most_common(1)[0][0] if errors else "no supported region"
            )
    return dict(
        stage="static_screen",
        task_verified=False,
        min_pixels=MIN_PIXELS,
        pregrasp_m=PREGRASP,
        eligible=sorted(k for k, v in rows.items() if v["arms"]),
        objects=rows,
    )
