"""Bind a reusable local grasp to a fixed X5 scene and an explicit task."""

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.motion.controller import Solver, waypoint
from real2sim.motion.io import read
from real2sim.robots.kinematics import forward
from real2sim.robots.x5 import TCP

from .affordance import STRATEGIES, bounds, jaw, local_regions, profile, require, rot
from .paths import bend, build, recipe


def inside_polygon(xy, polygon, radius):
    p = np.asarray(polygon)
    d = np.roll(p, -1, axis=0) - p
    v = xy - p
    side = (d[:, 0] * v[:, 1] - d[:, 1] * v[:, 0]) / np.linalg.norm(d, axis=1)
    return bool((side >= radius).all() or (side <= -radius).all())


def operation(scene, raw):
    require(isinstance(raw, dict), "operation object required")
    kind = raw.get("kind")
    require(kind in ("pick", "place_in", "place_on"), "unknown operation")
    require(raw.get("arm", "left") in ("left", "right"), "invalid arm")
    if "object_name" in raw:
        import re

        require(
            isinstance(raw["object_name"], str)
            and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9 -]{0,59}", raw["object_name"]),
            "bad object name",
        )
    keys = {
        "object_name",
        "arm",
        "kind",
        "target",
        "source",
        "strategy",
        "region",
        "offset_m",
        "inventory_pose",
        "stored_grasp",
        "jaw_yaw_deg",
        "profile",
    }
    if "shelf_exit_m" in raw:
        distance = raw["shelf_exit_m"]
        require(
            raw.get("inventory_pose") is True and raw.get("strategy") == "side"
            and "pick_lift_m" in raw and type(distance) in (float, int)
            and 0.01 <= distance <= 0.16,
            "shelf withdrawal requires a saved side pick, explicit lift and 10–160 mm exit",
        )
        keys.add("shelf_exit_m")
        if "shelf_clearance_m" in raw:
            height = raw["shelf_clearance_m"]
            require(
                type(height) in (float, int) and 0.01 <= height <= 0.05,
                "initial shelf clearance must be 10–50 mm",
            )
            keys.add("shelf_clearance_m")
    if "box_tilt_deg" in raw:
        angle = raw["box_tilt_deg"]
        require(
            "box_z_m" in raw and raw.get("strategy") == "oblique"
            and type(angle) in (float, int) and 20 <= angle <= 55,
            "explicit box tilt requires oblique box pick between 20 and 55 degrees",
        )
        keys.add("box_tilt_deg")
        if "box_opposite" in raw:
            require(type(raw["box_opposite"]) is bool, "expected a boolean box approach flag")
            keys.add("box_opposite")
        if "box_shelf_entry_m" in raw:
            distance = raw["box_shelf_entry_m"]
            rise = raw.get("box_shelf_rise_m", 0.0)
            require(
                raw.get("box_opposite") is True
                and type(distance) in (int, float) and 0.08 <= distance <= 0.18
                and type(rise) in (int, float) and 0 <= rise <= 0.04
                and type(raw.get("pick_lift_m")) in (int, float) and 0.07 <= raw["pick_lift_m"] <= 0.1,
                "box shelf entry requires a reversed approach, 80–180 mm setback, 0–40 mm rise and 70–100 mm lift",
            )
            keys.update(("box_shelf_entry_m", "box_shelf_rise_m"))
    if "pick_lift_m" in raw or "box_z_m" in raw:
        require(
            kind == "pick"
            and not {"stored_grasp", "source"}.intersection(raw)
            and (
                "inventory_pose" not in raw
                or (raw.get("strategy") == "side" and "box_z_m" not in raw)
            ),
            "explicit height requires a free-standing pick",
        )
        keys.update(("pick_lift_m", "box_z_m"))
        for field, lo, hi in (("pick_lift_m", 0.065, 0.135), ("box_z_m", -0.04, 0.04)):
            if field in raw:
                value = raw[field]
                require(type(value) in (float, int) and lo <= value <= hi, "invalid " + field)
        if "box_z_m" in raw:
            require("offset_m" not in raw and "jaw_yaw_deg" not in raw, "conflicting box offsets")
    if kind == "pick" and "hold_seconds" in raw:
        from real2sim.tasks.trace import LIMITS

        require(raw["hold_seconds"] == LIMITS["hold"], "unsupported pick hold duration")
        keys.add("hold_seconds")
    if kind != "pick":
        keys.add("destination")
    if kind == "place_on":
        keys.add("xy_base_m")
    require(set(raw) <= keys, "unknown operation fields")
    spec = read(scene / "scene_spec.json")
    name = raw.get("target")
    require(isinstance(name, str) and name in spec["instances"], "missing target")
    dst = raw.get("destination")
    if kind == "place_in":
        require(dst in spec["cavities"] and dst != name, "invalid target container")
    if kind == "place_on":
        require(dst == "table", "place_on requires table")
        pt = raw.get("xy_base_m")
        require(
            isinstance(pt, list)
            and len(pt) == 2
            and all(type(x) in (int, float) and np.isfinite(x) for x in pt),
            "two Base metres required",
        )
    if "source" in raw:
        require(
            raw["source"] in spec["cavities"] and raw["source"] not in (name, dst),
            "bad source",
        )
    require(raw.get("strategy", "top") in STRATEGIES, "unknown strategy")
    require(
        type(raw.get("offset_m", 0)) in (float, int)
        and np.isfinite(raw.get("offset_m", 0)),
        "bad offset",
    )
    if "jaw_yaw_deg" in raw:
        deg = raw["jaw_yaw_deg"]
        require(
            kind == "pick"
            and type(deg) in (int, float)
            and -180 <= deg <= 180
            and "inventory_pose" not in raw,
            "invalid base jaw angle",
        )
    if "inventory_pose" in raw:
        require(
            kind == "pick"
            and raw["inventory_pose"] is True
            and {"arm", "region", "strategy"} <= raw.keys()
            and "offset_m" not in raw,
            "fixed inventory Pick pose required",
        )
    meta = profile(scene, name)
    if "profile" in raw:
        require(raw["profile"] == meta, "stale asset profile")
    if "stored_grasp" in raw:
        from real2sim.geometry.stock import stored

        require(
            kind == "pick"
            and not (
                set(raw)
                - {
                    "kind",
                    "target",
                    "arm",
                    "object_name",
                    "profile",
                    "hold_seconds",
                    "stored_grasp",
                }
            ),
            "stored pose cannot be combined with overrides",
        )
        row = stored(scene, name, raw["stored_grasp"])
        require(raw.get("arm", row["arm"]) == row["arm"], "stored pose is arm-specific")
        return dict(raw, arm=row["arm"], profile=meta)
    require(local_regions(meta, raw.get("region")), "unknown or unsupported region")
    return {**raw, "profile": meta, "strategy": raw.get("strategy", "top")}


def explicit_yaw(region, rotation, canonical, op, variant):
    """Parallel jaws may swap fingers around a fixed top-down grasp axis."""
    require(variant == 0, "explicit yaw requires the direct route")
    angle = np.deg2rad(op["jaw_yaw_deg"])
    if region["kind"] == "box":
        require(
            op["strategy"] == "top" and "source" not in op
            and abs(np.sin(angle - canonical)) < 1e-6,
            "explicit box yaw must preserve the free-standing top grasp axis",
        )
    else:
        require(
            region["kind"] == "cylinder" and abs((rotation @ region["axis"])[2]) > 0.94,
            "arbitrary yaw requires an upright cylinder",
        )
    return angle


def box_height_shift(meta, region, rotation, height):
    """Offset a jaw contact along the long upright face of a single box."""
    parts = meta["colliders"]
    require(
        len(parts) == 1 and parts[0]["shape"] == "box" and region["kind"] == "box",
        "height requires a single box collider",
    )
    box = parts[0]
    up = (rotation @ rot(box["quat_wxyz"]))[:, 2]
    require(up[2] >= 0.99, "tilted box")
    require(abs(height) + 0.012 <= box["size_m"][2], "height outside box face")
    return height * up


def check_path(req, cal, q):
    j = ("left", "right").index(req["arm"])
    solver = Solver(cal)
    prev = forward(q[None, :], cal["T_base_arm_mount"])[1][0, j]
    position = q.reshape(2, 8)[j, :6].copy()
    for g in req["goals"]:
        t = np.eye(4)
        t[:3, 3] = g["position"]
        t[:3, :3] = rot(g["wxyz"])
        t = np.array(cal["T_base_arm_mount"][j]) @ t
        t[:3, 3] += TCP * t[:3, 0]
        for k in range(1, 13):
            position = solver.solve(j, position, waypoint(prev, t, k / 12))
            require(position is not None, "local IK preflight failed at " + g["stage"])
        prev = t


def plan(scene, cal, op, variant):
    op = operation(scene, op)
    if "stored_grasp" in op:
        from real2sim.geometry.stock import request_for

        return request_for(scene, cal, op, variant)
    root = scene / "scene"
    names = read(root / "bodies.json")
    with np.load(root / "settle/raw.npz") as d:
        xyz, quat, q = (d[k][-1] for k in ("xpos", "xquat", "qpos"))
    W = np.linalg.inv(cal["T_world_base"])
    pos = {k: (W @ np.r_[v, 1])[:3] for k, v in zip(names, xyz, strict=True)}
    obj = op["target"]
    R = W[:3, :3] @ rot(quat[names.index(obj)])
    meta = op["profile"]
    lo, hi = bounds(meta["colliders"], R)
    midpoint = (lo + hi) / 2
    original = pos[obj] + midpoint
    params = recipe(variant)
    spec = read(scene / "scene_spec.json")
    panels = read(scene / "support.json")["panels"]
    src = op.get("source")
    dst = op.get("destination")
    kind = op["kind"]
    base_rim = (
        pos[src][2] + spec["cavities"][src]["height_m"]
        if src
        else original[2] - (hi[2] - lo[2]) / 2
    )
    if src:
        require(
            np.linalg.norm((original - pos[src])[:2])
            < spec["cavities"][src]["radius_m"],
            "outside source",
        )
    goal = None
    rim = base_rim
    if kind == "place_in":
        cavity = spec["cavities"][dst]
        require(
            np.max(hi[:2] - lo[:2]) * 0.5 + 0.003 < cavity["radius_m"],
            "too wide for destination",
        )
        goal = pos[dst][:2] + [-0.010, 0.003]
        floor = pos[dst][2] + cavity["floor_m"]
        rim = pos[dst][2] + cavity["height_m"]
    if kind == "place_on":
        goal = np.asarray(op["xy_base_m"], float)
        world = (np.asarray(cal["T_world_base"]) @ np.r_[goal, 0, 1])[:2]
        valid = [
            p
            for p in panels
            if inside_polygon(world, p["polygon"], max(hi[:2] - lo[:2]) * 0.5 + 0.01)
        ]
        require(len(valid) == 1, "unsupported target footprint")
        floor = rim = valid[0]["z"] + W[2, 3]
    if goal is not None:
        require(
            np.linalg.norm(goal - original[:2]) > 0.06,
            "destination too close to source",
        )
    errors = {}
    proxies_by_asset = read(root / "physics_spec.json")["assets"]

    def candidate(r):
        offset, yaw = jaw(r, R, np.deg2rad(params["yaw_deg"]), op.get("offset_m", 0.0))
        if "jaw_yaw_deg" in op:
            yaw = explicit_yaw(r, R, yaw, op, variant)
        if "box_z_m" in op:
            offset = offset + box_height_shift(meta, r, R, op["box_z_m"])
        center = pos[obj] + offset
        center[2] += 0.002
        strategy = op["strategy"]
        tilt = {"top": 0.0, "oblique": -0.22, "side": -np.pi / 2}[strategy]
        if "box_tilt_deg" in op:
            require(variant == 0, "explicit box tilt requires direct route")
            # Mirror the approach about the same closing axis, keeping both jaws on the selected faces.
            sign = 1 if op.get("box_opposite", False) else -1
            tilt = sign * np.deg2rad(op["box_tilt_deg"])
        if op.get("inventory_pose"):
            saved = read(scene / "pick_inventory.json")["objects"][obj]["arms"][
                op["arm"]
            ]
            require(
                saved["region"] == r["id"] and saved["approach"] == strategy,
                "mismatched inventory pose",
            )
            angle = saved["yaw_world_rad"]
            axis = W[:3, :3] @ np.array([np.cos(angle), np.sin(angle), 0])
            require(abs(axis[2]) < 1e-5, "non-horizontal jaw")
            yaw = np.arctan2(axis[1], axis[0])
            v = W[:3, :3] @ np.asarray(saved["outward_world"])
            tilt = np.arctan2(v[0] * np.sin(yaw) - v[1] * np.cos(yaw), v[2])
            require(
                np.allclose(
                    Rotation.from_euler("xyz", [tilt, 0, yaw]).as_matrix()[:, 2],
                    v,
                    atol=1e-5,
                ),
                "invalid approach",
            )
            center = (W @ np.r_[saved["center_world_m"], 1])[:3]
        approach = Rotation.from_euler("xyz", [tilt, 0, yaw]).as_matrix()[:, 2]
        pre = center + approach * 0.127
        require(
            strategy != "side" or (not src and center[2] - base_rim > 0.046),
            "side blocked by support or rim",
        )
        require(
            abs(tilt) < 1 or kind == "pick",
            "side carry needs its own transport adapter",
        )
        # Check open finger pads against neighboring compact obstacles at contact.
        axis = np.array([np.cos(yaw), np.sin(yaw), 0.0])
        for k, v in spec["instances"].items():
            if k in (obj, src, "table") or k not in pos:
                continue
            proxies = proxies_by_asset[v["asset_id"]]["colliders"]
            for c in proxies:
                if c["shape"] != "sphere":
                    continue
                point = pos[k] + W[:3, :3] @ rot(quat[names.index(k)]) @ c["pos_m"]
                require(
                    min(
                        np.linalg.norm(point - center - s * 0.046 * axis)
                        for s in (-1, 1)
                    )
                    > c["size_m"][0] + 0.003,
                    "finger blocked by " + k,
                )
        top = max(base_rim + 0.055, rim + 0.051, center[2] + 0.135)

        if "pick_lift_m" in op:
            require(variant == 0, "explicit pick lift requires direct route")
            top = center[2] + op["pick_lift_m"]
            require(top >= base_rim + 0.055, "insufficient clearance over support")

        def route(home, move, add):
            if variant:
                move(
                    "inbound",
                    bend(home[:2, 3], pre[:2], params["inbound_m"]),
                    max(pre[2] + 0.02, params["overhead_m"]),
                    tilt / 2,
                    (np.pi / 2 + yaw) / 2,
                )
            if "box_shelf_entry_m" in op:
                # Pull away from the upper shelf before turning the wrist toward the opening.
                front = W[:3, :3] @ np.array([0.0, -1.0, 0.0])
                require(front[0] < -0.95 and abs(front[2]) < 1e-5 and approach @ front > 0.5,
                        "expected a front-facing shelf and an outward pregrasp")
                entry = home[:3, 3] + front * op["box_shelf_entry_m"]
                move("inbound", entry[:2], home[2, 3] + op.get("box_shelf_rise_m", 0.0), 0, 0)
                move("align", [entry[0], pre[1]], pre[2] + 0.045, tilt, yaw)
            move("approach", pre[:2], pre[2], tilt, yaw)
            move("pick", center[:2], center[2], tilt, yaw)
            if "shelf_exit_m" in op:
                # Follow the stored approach out of the bay before the final lift.
                require(abs(approach[2]) < 1e-5, "horizontal shelf approach required")
                outside = center[:2] + approach[:2] * op["shelf_exit_m"]
                clear_z = center[2] + op.get("shelf_clearance_m", 0.024)
                if "shelf_clearance_m" in op:
                    move("unseat", center[:2], clear_z, tilt, yaw)
                move("withdraw", outside, clear_z, tilt, yaw)
                move("lift", outside, top, tilt, yaw)
            elif "box_shelf_entry_m" in op:
                move("unseat", center[:2], center[2] + 0.042, tilt, yaw)
                move("lift", center[:2] + front[:2] * 0.08, top, tilt, yaw)
            elif op.get("inventory_pose") and strategy == "oblique":
                move("lift", pre[:2], pre[2], tilt, yaw)
            else:
                move("lift", center[:2], top + params["rise_m"] * 0.5, tilt, yaw)
            if kind == "pick":
                return
            release_tilt = -0.52 if kind == "place_in" else 0.0
            drop = (
                floor
                + center[2]
                - pos[obj][2]
                - lo[2]
                + (0.019 if kind == "place_in" else 0.008)
            )
            if variant:
                move(
                    "transit",
                    bend(center[:2], goal, params["transit_m"]),
                    top + params["rise_m"],
                    (tilt + release_tilt) / 2,
                    yaw / 2,
                )
            move("carry", goal, top, release_tilt)
            move("place", goal, drop, release_tilt)
            move("withdraw", goal, top + 0.006, release_tilt)
            add("home", home)

        req = build(cal, panels, q, route, op.get("arm", "left"))
        check_path(req, cal, q)
        req["grasp"] = {
            "region": r["id"],
            "strategy": strategy,
            "center_base_m": center.tolist(),
            "yaw_rad": float(yaw),
            "tilt_rad": tilt,
            "span_m": r["span_m"],
            "rejected": errors,
        }
        return req

    for r in local_regions(meta, op.get("region")):
        try:
            return candidate(r)
        except ValueError as err:
            errors[r["id"]] = str(err)
    raise ValueError("no feasible grasp: " + str(errors))
