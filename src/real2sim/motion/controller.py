"""Base-frame tool increments. No object geometry enters the controller."""

from xml.etree import ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.robots import dojo, kinematics
from real2sim.robots.x5 import robot_assets, TCP

from .protocol import AXES, SIDES, quantities


def rpy(matrix):
    s = float(np.clip(-matrix[2, 0], -1, 1))
    pitch = np.arcsin(s)
    if abs(s) >= 1 - 1e-9:
        return [0.0, pitch, np.arctan2(-matrix[0, 1], matrix[1, 1])]
    return [
        np.arctan2(matrix[2, 1], matrix[2, 2]),
        pitch,
        np.arctan2(matrix[1, 0], matrix[0, 0]),
    ]


def vector(tool, cal):
    return np.r_[tool[:3, 3] * 100, rpy(tool[:3, :3] @ cal["R_link6_gripper"])]


def state(tools, q, cal):
    obj = {}
    for j, side in enumerate(SIDES):
        row = vector(tools[j], cal)
        obj[side + "_arm"] = {
            a: round(float(x), 1 if i < 3 else 2) + 0.0
            for i, (a, x) in enumerate(zip(AXES, row))
        }
        obj[side + "_gripper"] = {
            "width": round(max(0.0, float(q[j, 6:].sum()) * 100), 1)
        }
    return quantities(obj)


def target(tool, delta, cal):
    v = vector(tool, cal) + delta
    t = np.eye(4)
    t[:3, 3] = v[:3] * 0.01
    t[:3, :3] = (
        Rotation.from_euler("xyz", v[3:]).as_matrix()
        @ np.array(cal["R_link6_gripper"]).T
    )
    return t


def difference(to, start):
    return np.r_[
        to[:3, 3] - start[:3, 3],
        Rotation.from_matrix(to[:3, :3] @ start[:3, :3].T).as_rotvec(),
    ]


def distance(to, start):
    diff = difference(to, start)
    return np.array([np.linalg.norm(diff[:3]), np.linalg.norm(diff[3:])])


def waypoint(start, end, f):
    diff = difference(end, start) * f
    result = start.copy()
    result[:3, 3] += diff[:3]
    result[:3, :3] = Rotation.from_rotvec(diff[3:]).as_matrix() @ start[:3, :3]
    return result


class Solver:
    """Local damped geometric Jacobian IK seeded from measured joints."""

    def __init__(self, cal):
        self.chain = kinematics.chain()
        self.mounts = np.asarray(cal["T_base_arm_mount"])
        urdf = ET.parse(robot_assets() / "X5A.urdf")
        self.limits = np.array(
            [
                [
                    float(urdf.find(f"./joint[@name='joint{i}']/limit").get(k))
                    for i in range(1, 7)
                ]
                for k in ("lower", "upper")
            ]
        )
        offset = np.arctan2(0.056, 0.245)
        self.limits[:, 2] = [-offset, np.pi - offset]
        if not np.isclose(cal["tcp_m"], TCP):
            raise ValueError("unexpected TCP")

    def solve(self, j, start, goal):
        q = start.astype(float).copy()
        for _ in range(48):
            T = self.mounts[j].copy()
            origins, axes = [], []
            for a, (offset, axis) in zip(q, self.chain):
                T = T @ offset
                origins.append(T[:3, 3].copy())
                axes.append(T[:3, :3] @ axis)
                T[:3, :3] = T[:3, :3] @ Rotation.from_rotvec(axis * a).as_matrix()
            T[:3, 3] += T[:3, 0] * TCP
            err = difference(goal, T)
            if np.linalg.norm(err) < 2e-6:
                jump = float(np.abs(q - start).max())
                if jump > 1 or (q < self.limits[0]).any() or (q > self.limits[1]).any():
                    return None
                return start + (q - start) / max(1.0, jump / 0.30)
            J = np.hstack([np.cross(axes, T[:3, 3] - np.array(origins)), axes]).T
            dq = J.T @ np.linalg.solve(J @ J.T + 1e-6 * np.eye(6), err)
            q += dq / max(1.0, np.linalg.norm(dq) / 0.2)
        return None


class Control:
    def __init__(self, cal, initial):
        self.cal = cal
        self.solver = Solver(cal)
        self.joints = initial[:, :6].copy()
        low, high = dojo.LIMITS
        self.opening = np.clip((initial[:, 6].astype(float) - low) / (high - low), 0, 1)

    def execute(self, action, plant, *, hold_ticks=1):
        action = quantities(action)
        start = plant.tools().copy()
        goals = start.copy()
        active = set()
        grasp = set()
        for j, side in enumerate(SIDES):
            delta = np.array(list(action[side + "_arm"].values()), float)
            if np.any(abs(delta) > 1e4):
                raise ValueError("command outside numerical domain")
            if delta.any():
                goals[j] = target(start[j], delta, self.cal)
                active.add(j)
            width = action[side + "_gripper"]["width"]
            if width:
                self.opening[j] = float(width > 0)
                grasp.add(j)
        if not 1 <= hold_ticks <= 100:
            raise ValueError("hold ticks")
        minimum = hold_ticks if not active and not grasp else 1
        if not active and not grasp:
            active = {0, 1}
        n = max(
            1,
            int(
                np.ceil(
                    max(
                        np.max(distance(end, begin) / [0.02, np.deg2rad(10)])
                        for end, begin in zip(goals, start)
                    )
                    - 1e-9
                )
            ),
        )
        best = np.full((2, 2), np.inf)
        stalled = [0, 0]
        fingers = plant.q()[:, 6:].copy()
        still = [0, 0]
        misses = [0, 0]
        idx = [0, 0]
        blocked = []
        moves = []
        outcome = "timeout"
        for _ in range(100):
            q = plant.q()
            tools = plant.tools()
            for j in sorted(active):
                wp = waypoint(start[j], goals[j], idx[j] / n)
                if idx[j] < n and np.all(
                    distance(wp, tools[j]) <= [0.02, np.deg2rad(10)]
                ):
                    idx[j] += 1
                    wp = waypoint(start[j], goals[j], idx[j] / n)
                result = self.solver.solve(j, q[j, :6], wp)
                if result is None:
                    misses[j] += 1
                else:
                    self.joints[j] = result
            move = dict(
                zip(
                    dojo.KEYS,
                    [
                        self.joints[0].tolist(),
                        [float(self.opening[0])],
                        self.joints[1].tolist(),
                        [float(self.opening[1])],
                    ],
                )
            )
            plant.advance(move)
            moves.append(move)
            tools = plant.tools()
            q = plant.q()
            for j in sorted(active):
                dist = distance(goals[j], tools[j])
                if np.all(dist <= [0.003, 0.02]):
                    active.remove(j)
                elif np.any(dist < best[j] - [0.001, 0.005]):
                    stalled[j] = 0
                else:
                    stalled[j] += 1
                    if stalled[j] >= 6:
                        active.remove(j)
                        blocked.append(SIDES[j])
                        self.joints[j] = q[j, :6]
                best[j] = np.minimum(best[j], dist)
            for j in grasp:
                still[j] = (
                    still[j] + 1 if abs(q[j, 6:] - fingers[j]).max() < 0.0003 else 0
                )
                fingers[j] = q[j, 6:]
            if (
                len(moves) >= minimum
                and not active
                and all(
                    still[j] >= 3
                    or abs(fingers[j, 0] - dojo.LIMITS[int(self.opening[j])]) <= 0.0025
                    for j in grasp
                )
            ):
                outcome = "stopped" if blocked else "reached"
                break
        for j in active:
            self.joints[j] = q[j, :6]
        return dict(
            outcome=outcome,
            blocked=blocked,
            ik_misses=misses,
            targets=goals.tolist(),
            controls=moves,
            errors_m_rad=[distance(t, m).tolist() for t, m in zip(goals, tools)],
        )
