"""Conservative footprints and rigid subtrees for planar scene edits."""

from dataclasses import dataclass
from math import cos, sin, hypot
from copy import deepcopy
import numpy as np
from scipy.spatial.transform import Rotation
from real2sim.schemas.scene import check


@dataclass(frozen=True)
class Shape:
    x: float
    y: float
    a: float
    b: float = 0.0
    yaw: float = 0.0

    def project(self, c, s):
        if not self.b:
            return self.a
        u, v = cos(self.yaw), sin(self.yaw)
        return self.a * abs(c * u + s * v) + self.b * abs(c * v - s * u)

    def inside(self, bounds, margin):
        return (
            abs(self.x) + self.project(1, 0) + margin < bounds[0]
            and abs(self.y) + self.project(0, 1) + margin < bounds[1]
        )

    def clearance(self, other):
        dx, dy = self.x - other.x, self.y - other.y
        if not self.b and not other.b:
            return hypot(dx, dy) - self.a - other.a
        if not self.b:
            return other.clearance(self)
        if not other.b:
            c, s = cos(self.yaw), sin(self.yaw)
            return (
                hypot(
                    max(0, abs(dx * c + dy * s) - self.a),
                    max(0, abs(dx * s - dy * c) - self.b),
                )
                - other.a
            )
        gap = -float("inf")
        for a in (self.yaw, other.yaw):
            u, v = cos(a), sin(a)
            for c, s in ((u, v), (-v, u)):
                gap = max(
                    gap, abs(dx * c + dy * s) - self.project(c, s) - other.project(c, s)
                )
        return gap


def moved(base, poses):
    out = deepcopy(base)
    for name, inst in out.instances.items():
        if name == "table":
            continue
        root = name
        while base.instances[root]["support"] != "table":
            root = base.instances[root]["support"]
        check(root in poses, "Unspecified table group")
        origin = np.array(base.instances[root]["position_m"])
        x, y, angle = poses[root]
        delta = Rotation.from_euler("z", angle)
        inst["position_m"] = (
            delta.apply(np.array(inst["position_m"]) - origin) + [x, y, origin[2]]
        ).tolist()
        q = Rotation.from_quat(inst["quat_wxyz"], scalar_first=True)
        inst["quat_wxyz"] = (delta * q).as_quat(scalar_first=True).tolist()
    return out.validate()
