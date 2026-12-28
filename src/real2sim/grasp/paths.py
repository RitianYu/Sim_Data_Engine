"""Shared X5 planning scene, path sampling and wrist transforms."""

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.robots.kinematics import forward
from real2sim.robots.x5 import robot_assets, TCP

# Stratify feasible top grasps independently of the solver seed. Lengths are in m.
# Signed offsets follow the normal to each leg in the Base XY plane.
_YAWS = (0, 12, -12, 24, -24, 6, -6, 18, -18, 30, -30)
VARIANTS = len(_YAWS)


def recipe(index):
    if type(index) is not int or not 0 <= index < VARIANTS:
        raise ValueError(f"variant must be an integer in [0, {VARIANTS})")
    if index == 0:
        return {
            "yaw_deg": 0,
            "inbound_m": 0.0,
            "transit_m": 0.0,
            "overhead_m": 0.0,
            "rise_m": 0.0,
        }

    # A different ordering of corridor, height and grasp avoids a single sweep.
    def stratify(stride):
        return ((index - 1) * stride % 10 + 0.5) / 10

    return {
        "yaw_deg": _YAWS[index],
        "inbound_m": 0.14 * (stratify(7) - 0.5),
        "transit_m": 0.14 * (0.5 - stratify(3)),
        "overhead_m": 0.102 + 0.09 * stratify(3),
        "rise_m": 0.041 * stratify(7),
    }


def bend(start, end, offset):
    x, y = end - start
    length = np.hypot(x, y)
    if length < 0.001:
        raise ValueError("coincident corridor endpoints")
    return (start + end) / 2 + np.array([-y, x]) * (offset / length)


def build(cal, panels, q, route, arm="left"):
    j = ("left", "right").index(arm)
    W = np.linalg.inv(cal["T_world_base"])
    home = forward(q[None, :], cal["T_base_arm_mount"])[1][0]
    M = np.linalg.inv(cal["T_base_arm_mount"][j])

    def pose(t):
        return [
            *t[:3, 3].tolist(),
            *np.roll(Rotation.from_matrix(t[:3, :3]).as_quat(), 1).tolist(),
        ]

    boxes = {}
    for p in panels:
        corners = np.array(p["polygon"])
        lo, hi = corners.min(0), corners.max(0)
        t = np.eye(4)
        t[:3, 3] = np.r_[(lo + hi) / 2, p["z"] - p["thickness"] / 2]
        boxes[p["id"]] = {
            "dims": np.r_[hi - lo, p["thickness"]].tolist(),
            "pose": pose(M @ W @ t),
        }
    if not boxes:
        raise ValueError("no support geometry")
    # Include the parked wrist. Moving fruit and concave bowls require contact in PhysX.
    wrist = np.eye(4)
    wrist[:3, 3] = home[1 - j, :3, 3] + [0, 0, 0.11]
    boxes["parked_wrist"] = {"dims": [0.13, 0.14, 0.22], "pose": pose(M @ wrist)}
    goals = []

    def add(stage, tcp):
        t = tcp.copy()
        t[:3, 3] -= TCP * t[:3, 0]
        p = pose(M @ t)
        goals.append({"stage": stage, "position": p[:3], "wxyz": p[3:]})

    def move(stage, xy, z, tilt=0, yaw=0):
        t = np.eye(4)
        t[:3, 3] = np.r_[xy, z]
        t[:3, :3] = (
            Rotation.from_euler("xyz", [tilt, 0, yaw]).as_matrix()
            @ np.asarray(cal["R_link6_gripper"]).T
        )
        add(stage, t)

    route(home[j], move, add)
    return {
        "asset": str(robot_assets()),
        "arm": arm,
        "initial": q.reshape(2, 8)[j, :6].tolist(),
        "opening_cm": float(q.reshape(2, 8)[j, 6:].sum() * 100),
        "world": {"cuboid": boxes},
        "goals": goals,
    }
