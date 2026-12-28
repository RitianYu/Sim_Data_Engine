"""Apple transfer acceptance. Privileged inputs are confined to this module and the verifier."""

from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.tasks.trace import LIMITS, read, runs, trace


def score(a, contacts, names, cavities, shapes, limits=LIMITS):
    n = len(a["t"])
    if n < 2 or not all(np.isfinite(v).all() for v in a.values()):
        raise ValueError("invalid trace")

    def xyz(name):
        return a["xpos"][:, names.index(name)]

    def rotate(name):
        return Rotation.from_quat(
            np.roll(a["xquat"][:, names.index(name)], -1, axis=-1)
        )

    def touch(one, two):
        values = np.zeros(n, bool)
        for k, u, v, c in contacts:
            if {u, v} == {one, two} and c > 0:
                values[k - 1500] = True
        return values

    def local(fruit, bowl):
        return rotate(bowl).inv().apply(xyz(fruit) - xyz(bowl))

    def inside(fruit, bowl):
        p = local(fruit, bowl)
        cav = cavities[bowl]
        return (
            (np.linalg.norm(p[:, :2], axis=1) < cav["radius_m"])
            & (p[:, 2] > cav["floor_m"])
            & (p[:, 2] < cav["height_m"])
        )

    src, dst = "fruit_bowl", "empty_bowl"
    apple = xyz("apple")
    # Evaluate the actual collision proxy's lowest point in the moving source frame.
    rot = rotate(src).inv() * rotate("apple")
    base = local("apple", src)
    lows = []
    for obj in shapes:
        r = obj["size_m"][0]
        if obj["shape"] == "cylinder":
            axis = rot.apply(
                Rotation.from_quat(np.roll(obj["quat_wxyz"], -1)).apply([0.0, 0.0, 1.0])
            )[:, 2]
            r = r * np.sqrt(np.maximum(0.0, 1 - axis**2)) + obj["size_m"][1] * abs(axis)
        elif obj["shape"] != "sphere":
            raise ValueError("unsupported apple proxy")
        lows.append(base[:, 2] + rot.apply(obj["pos_m"])[:, 2] - r)
    clearance = np.min(lows, axis=0) - cavities[src]["height_m"]
    lift = (clearance >= limits["clearance"]) & ~touch("apple", src)
    fingers = {
        side: [touch("apple", side + "_link" + str(k)) for k in (7, 8)]
        for side in ("left", "right")
    }
    any_finger = np.logical_or.reduce(
        [hit for pair in fingers.values() for hit in pair]
    )
    pinch_steps = {}
    first_grasp = None
    first_lift = None
    carry = None
    release = None
    grasp_arm = None
    for side, (l, r) in fingers.items():
        pinch = l & r
        pinch_steps[side] = int(pinch.sum())
        bridged = pinch.copy()
        for x, y in runs(~pinch):
            if x and y < n and y - x <= limits["allowed_dropouts"]:
                bridged[x:y] = True
        for x, y in runs(bridged):
            if pinch[x:y].sum() < limits["min_pinch_steps"]:
                continue
            first_grasp = x if first_grasp is None else min(x, first_grasp)
            airborne = np.flatnonzero(lift[x:y] & pinch[x:y]) + x
            if not len(airborne):
                continue
            t = int(airborne[0])
            first_lift = t if first_lift is None else min(first_lift, t)
            # Require evidence of a carry towards the destination with the same pinch.
            progress = np.linalg.norm(apple[t, :2] - xyz(dst)[t, :2]) - np.linalg.norm(
                apple[t:y, :2] - xyz(dst)[t, :2], axis=1
            )
            moved = np.flatnonzero(
                (progress >= limits["carry_distance"]) & pinch[t:y] & lift[t:y]
            )
            if len(moved):
                carry = t + int(moved[0])
                grasp_arm = side
                release = None
                # A positive opening command is checked separately against the action trace.
                if y < n and not any_finger[-1]:
                    releases = np.flatnonzero(~any_finger[y:]) + y
                    if len(releases):
                        release = int(releases[0])
    w = round(limits["hold"] * limits["hz"])
    tail = slice(-w, None)
    stable_support = touch("apple", dst)
    speed = np.linalg.norm(np.diff(apple, axis=0), axis=1) * limits["hz"]
    tools = a["T_base_eef"]
    back = np.linalg.norm(tools[-1, :, :3, 3] - tools[0, :, :3, 3], axis=1)
    angle = Rotation.from_matrix(
        tools[-1, :, :3, :3] @ np.swapaxes(tools[0, :, :3, :3], 1, 2)
    ).magnitude()
    upright = all((rotate(b).as_matrix()[:, 2, 2] > 0.9).all() for b in (src, dst))
    gates = dict(
        valid_start=inside("apple", src)[0] and not inside("apple", dst)[0],
        pinch=first_grasp is not None,
        lift=first_lift is not None,
        carry=carry is not None,
        release=release is not None,
        inside_target=inside("apple", dst)[-1],
        stable=n > w
        and release is not None
        and release <= n - w
        and inside("apple", dst)[tail].all()
        and stable_support[tail].mean() >= limits["contact_fraction"]
        and not any_finger[tail].any()
        and speed[tail].max() < limits["settled_speed"],
        pear=inside("pear", src).all()
        and touch("pear", src)[tail].mean() >= limits["contact_fraction"],
        upright=upright,
        home=(back <= limits["home_pos"]).all()
        and (angle <= limits["home_angle"]).all(),
    )
    return dict(
        gates={k: bool(v) for k, v in gates.items()},
        arm=grasp_arm,
        steps={
            k: int(v) + 1500 if v is not None else None
            for k, v in dict(
                pinch=first_grasp, lift=first_lift, carry=carry, release=release
            ).items()
        },
        finger_contact_steps=pinch_steps,
        peak_lift_m=float((apple[:, 2] - apple[0, 2]).max()),
        peak_clearance_m=float(clearance.max()),
        final_speed_peak_m_s=float(speed[tail].max()),
        support_fraction=float(stable_support[tail].mean()),
        home_m=back.tolist(),
        home_rad=angle.tolist(),
    )


def evaluate(root, count, *, postroll_steps=0):
    cfg = read(root / "session.json")
    parent = Path(cfg["scene"])
    spec = read(parent / "scene_spec.json")
    if (spec["task"], spec["target"], spec["source_container"], spec["container"]) != (
        "apple_transfer",
        "apple",
        "fruit_bowl",
        "empty_bowl",
    ):
        raise ValueError("task roles")
    geom = read(parent / "scene/physics_spec.json")["assets"][
        spec["instances"]["apple"]["asset_id"]
    ]["colliders"]
    a, contacts = trace(root, count, postroll_steps)
    out = score(a, contacts, read(parent / "scene/bodies.json"), spec["cavities"], geom)
    release = out["steps"]["release"]
    carry = out["steps"]["carry"]
    released = False
    for i in range(count):
        d = root / "turns" / f"{i:04d}"
        result = read(d / "result.json")
        if release and result["end"] >= carry and result["start"] <= release + 25:
            if read(d / "command.json")["action"][out["arm"] + "_gripper"]["width"] > 0:
                released = True
    out["gates"]["opened"] = released
    out["passed"] = all(out["gates"].values())
    return out
