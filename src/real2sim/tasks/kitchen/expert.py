import numpy as np

from real2sim.inputs.motion import guidance
from real2sim.robots.kinematics import chain, solve


def table_height(bundle):
    return (
        bundle.instances["table"]["position_m"][2]
        + bundle.geometry("table")["size_m"][2] / 2
    )


DURATION = 8.0
GOAL = (0.0163, -0.18)


def phases(bundle):
    a = bundle.instances[bundle.spec["target"]]["position_m"][:2]
    return [
        [
            (0.0, -0.252, -0.222, 0.175, 0.030),
            (0.30, -0.252, -0.222, 0.175, 0.030),
            (1.05, -0.206, -0.18, 0.135, 0.005),
            (1.70, -0.206, -0.18, 0.063, 0.005),
            (2.02, -0.171, -0.18, 0.063, 0.005),
            (3.18, -0.103, -0.18, 0.063, 0.005),
            (3.34, -0.103, -0.18, 0.063, 0.005),
            (3.85, -0.150, -0.18, 0.069, 0.008),
            (4.67, -0.200, -0.21, 0.151, 0.030),
            (6.0, -0.21, -0.20, 0.174, 0.032),
            (8.0, -0.21, -0.20, 0.174, 0.032),
        ],
        [
            (0.0, 0.253, -0.218, 0.179, 0.041),
            (0.52, 0.253, -0.218, 0.179, 0.041),
            (1.80, *a, 0.149, 0.041),
            (2.64, *a, 0.031, 0.041),
            (2.88, *a, 0.031, 0.041),
            (3.27, *a, 0.031, 0.0285),
            (3.55, *a, 0.031, 0.0285),
            (4.51, *a, 0.185, 0.0285),
            (5.65, *GOAL, 0.185, 0.0285),
            (6.25, *GOAL, 0.101, 0.0285),
            (6.46, *GOAL, 0.101, 0.0285),
            (6.77, *GOAL, 0.101, 0.042),
            (7.08, *GOAL, 0.101, 0.042),
            (7.59, *GOAL, 0.17, 0.042),
            (8.0, 0.058, -0.168, 0.19, 0.042),
        ],
    ]


def plan(cfg, bundle, dt=0.002):
    mounts = np.asarray(cfg["T_world_base"]) @ np.array(cfg["T_base_arm_mount"])

    surface = table_height(bundle)
    t = np.arange(round(DURATION / dt) + 1) * dt
    controls = np.empty((len(t), 16))
    joints = chain()
    grid = t[::5]
    guide = None
    if bundle.spec["demonstration_policy"] == "motion_guided":
        guide = guidance(bundle.spec["motion_reference"], cfg, grid)
    waypoints = {
        "policy": bundle.spec["demonstration_policy"],
        "phases": phases(bundle),
    }
    if guide is not None:
        waypoints.update(
            reference=bundle.spec["motion_reference"],
            grid_s=grid.tolist(),
            reference_grasp_world_m=guide.tolist(),
            blend=0.5,
            ramp_s=0.3,
        )
    for arm, path in enumerate(phases(bundle)):
        q = np.array([0.0, 1.94, 1.18, -0.81, 0.0, 0.0])
        keys = np.array(path)
        indices = np.clip(np.searchsorted(keys[:, 0], grid) - 1, 0, len(path) - 2)
        a, b = keys[indices], keys[indices + 1]
        u = (grid - a[:, 0]) / (b[:, 0] - a[:, 0])
        u = u**3 * (10 + u * (-15 + 6 * u))
        knots = a[:, 1:] + u[:, None] * (b[:, 1:] - a[:, 1:])
        if guide is not None:
            ref = guide[:, arm].copy()
            ref[:, 2] -= surface
            weight = 0.5 * np.clip(grid / 0.3, 0, 1)
            knots[:, :3] += weight[:, None] * (ref - knots[:, :3])
        targets = []
        for x, y, z, g in knots:
            q = solve(joints, mounts[arm], q, np.array([x, y, surface + z]))
            targets.append([*q, g, g])
        for j, val in enumerate(np.transpose(targets)):
            controls[:, arm * 8 + j] = np.interp(t, grid, val)
    return t, controls, waypoints
