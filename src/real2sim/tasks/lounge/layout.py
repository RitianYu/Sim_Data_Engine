"""Editable regions for the 1.5 m walnut table. Distances in metres."""

from math import sin, cos, pi
from xml.etree import ElementTree as ET
import numpy as np
from real2sim.robots.kinematics import chain, solve
from real2sim.robots.x5 import robot_assets
from real2sim.schemas.scene import check
from real2sim.scenes.placement import Shape

# In addition to the footprint of the bolted base, reserve the visual-only props.
FIXED = [
    Shape(0, -0.45, 0.39, 0.066),
    Shape(-0.54, 0.148, 0.061),
    Shape(0.449, 0.307, 0.156, 0.172),
    Shape(0.13, 0.254, 0.069, 0.031, -0.28),
    Shape(-0.589, -0.179, 0.027, 0.094, -0.36),
    Shape(-0.222, 0.32, 0.09, 0.078),  # postcard stack, below the pencil overhang
    Shape(-0.312, 0.172, 0.063, 0.098, 0.29),
    Shape(-0.008, 0.133, 0.075),
]
# Lying-bottle candidates. In the isolated 6 s screening run, each drifted <13.5 mm.
# These are only proposals. The complete scene must pass the original checks.
BOTTLE_SLOTS = (
    (-0.539, -0.27, -0.34),
    (-0.311, -0.27, 2.8015926535897933),
    (0.28439, -0.18061, 0.44539816339744825),
    (0.44561, -0.01939, 3.5869908169872415),
    (0.40739, -0.10161, 0.44539816339744825),
    (0.56861, 0.05961, 3.5869908169872415),
    (0.50439, -0.18261, 0.44539816339744825),
    (0.66561, -0.02139, 3.5869908169872415),
    (0.276, -0.249, -0.34),
    (0.504, -0.249, 2.8015926535897933),
)
BOUNDS = (0.75, 0.5)
MOVABLE = ("fruit_bowl", "empty_bowl", "rag", "cola", "blue_mug", "pencil_cup")
TARGETS = ("fruit_bowl", "empty_bowl", "apple", "pear")


def footprint(key, x, y, theta):
    if key in MOVABLE[:2]:
        return Shape(x, y, 0.101)
    if key == "rag":
        return Shape(x, y, 0.136, 0.104, theta - 0.28)
    if key == "cola":
        a = theta + 0.34
        return Shape(x + 0.114 * cos(a), y + 0.114 * sin(a), 0.116, 0.036, a)
    if key == "blue_mug":
        return Shape(x, y, 0.084)
    if key == "pencil_cup":
        return Shape(x, y, 0.045)
    raise ValueError("Not an independently movable root " + key)


def admissible(shapes, shape):
    return shape.inside(BOUNDS, 0.01) and all(
        shape.clearance(other) > 0.009 for other in shapes
    )


def validate(poses):
    check(set(poses) == set(MOVABLE), "Missing prop group")
    placed = list(FIXED)
    for name in MOVABLE:
        shape = footprint(name, *poses[name])
        check(admissible(placed, shape), "Outside table or overlapping " + name)
        placed.append(shape)


def sample(rng, base, previous, index):
    # Stratify the source side while varying depth, lateral offset and bowl orientation.
    side = (-1, 1)[index % 2]
    for _ in range(160):
        x = side * rng.uniform(0.015, 0.224)
        y = rng.uniform(-0.26, 0.012)
        x2 = rng.uniform(-0.245, 0.245)
        y2 = rng.uniform(-0.265, 0.015)
        centers = np.array([x, y, x2, y2])
        if np.hypot(x - x2, y - y2) < 0.228 or any(
            np.linalg.norm(centers - p) < 0.10 for p in previous
        ):
            continue
        if min(abs(x), abs(x2)) < 0.03 and max(y, y2) > -0.04:
            continue
        a = rng.uniform(-pi, pi)
        # The front strip puts the apple behind the bowl wall at shallow incidence.
        apple_y = y + 0.036 * sin(a) - 0.017 * cos(a)
        if apple_y < -0.274:
            continue
        poses = {"fruit_bowl": [x, y, a], "empty_bowl": [x2, y2, rng.uniform(-pi, pi)]}
        placed = list(FIXED)
        for k in MOVABLE:
            if k in poses:
                candidate = footprint(k, *poses[k])
                if not admissible(placed, candidate):
                    break
                placed.append(candidate)
                continue
            if k == "cola":
                # This freely rolling proxy needs a larger buffer than the other props.
                candidates = [
                    slot
                    for slot in BOTTLE_SLOTS
                    if all(
                        footprint("cola", *slot).clearance(q) > 0.022 for q in placed
                    )
                ]
                if not candidates:
                    break
                args = list(candidates[int(rng.integers(len(candidates)))])
                poses[k] = args
                placed.append(footprint(k, *args))
                continue
            for _ in range(220):
                args = [
                    rng.uniform(-0.686, 0.686),
                    rng.uniform(-0.396, 0.419),
                    rng.uniform(-pi, pi),
                ]
                candidate = footprint(k, *args)
                if not admissible(placed, candidate):
                    continue
                if (
                    "cola" in poses
                    and candidate.clearance(footprint("cola", *poses["cola"])) < 0.022
                ):
                    continue
                if k == "pencil_cup" and (abs(args[0]) < 0.37 and args[1] < 0.10):
                    continue
                if k == "blue_mug" and abs(args[0]) < 0.24 and args[1] < -0.12:
                    continue
                placed.append(candidate)
                poses[k] = args
                break
            else:
                break
        else:
            return poses
    raise ValueError("Layout space exhausted")


class Reach:
    """One arm must have a vertical IK solution at all three points. Not a path planner."""

    def __init__(self, cfg, home):
        self.mounts = np.array(cfg["T_world_base"]) @ np.array(cfg["T_base_arm_mount"])
        self.home = home.reshape(2, 8)[:, :6]
        self.links = chain()
        robot = ET.parse(robot_assets() / "X5A.urdf")
        self.limits = np.array(
            [
                [
                    float(robot.find(f"./joint[@name='joint{i}']/limit").get(k))
                    for k in ("lower", "upper")
                ]
                for i in range(1, 7)
            ]
        )

    def check(self, apple, bowl, *, clearance_z=None):
        targets = [
            apple,
            [*apple[:2], clearance_z or 0.875],
            [*bowl[:2], clearance_z or 0.879],
        ]
        for arm in np.argsort(abs(self.mounts[:, 0, 3] - apple[0])):
            m = self.mounts[arm]
            try:
                solutions = []
                for t in targets:
                    q = solve(self.links, m, self.home[arm].copy(), np.asarray(t))
                    if not ((q >= self.limits[:, 0]) & (q <= self.limits[:, 1])).all():
                        raise ValueError("Joint limit")
                    solutions.append(q.tolist())
            except ValueError:
                continue
            return dict(
                side=("left", "right")[arm],
                targets_m=np.array(targets).tolist(),
                q_rad=solutions,
            )
        raise ValueError("No shared X5 arm can reach all waypoints")
