"""URDF-derived geometric Jacobian, TCP geometry and nominal X5 transforms."""

import json
from xml.etree import ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation as R

from .x5 import (
    CAMERAS,
    FOCAL,
    FPS,
    GRASP,
    HEIGHT,
    robot_assets,
    SIDES,
    TCP,
    WIDTH,
    origin,
    vec,
)


def transform(p, r):
    t = np.eye(4)
    t[:3, 3] = p
    t[:3, :3] = r
    return t


def local(node):
    rot = R.from_quat(np.roll(vec(node.get("quat", "1 0 0 0")), -1)).as_matrix()
    return transform(vec(node.get("pos", "0 0 0")), rot)


def calibrate(root):
    base = root.find('./worldbody/body[@name="x5_base"]')
    W = local(base)
    mounts = [local(b) for b in base.findall("body")]
    cv = np.diag([1.0, -1.0, -1.0, 1.0])
    cameras = [local(base.find(f".//camera[@name='{name}']")) @ cv for name in CAMERAS]
    return dict(
        camera_order=CAMERAS,
        arm_order=SIDES,
        model="ARX X5A pair",
        fps=FPS,
        size_wh=[WIDTH, HEIGHT],
        K=[[[f, 0, WIDTH / 2], [0, f, HEIGHT / 2], [0, 0, 1]] for f in FOCAL],
        projection="pinhole, pixel-corner origin, zero distortion",
        T_world_base=W.tolist(),
        T_base_arm_mount=np.array(mounts).tolist(),
        T_base_head_cv=cameras[0].tolist(),
        T_link6_wrist_cv=np.array(cameras[1:]).tolist(),
        T_cv_gl=cv.tolist(),
        camera_axes="OpenCV +x right +y down +z forward",
        pose="x y z qw qx qy qz, metres",
        base="mount midpoint, x forward y left z up",
        eef="link6 offset +X in m",
        tcp_m=TCP,
        grasp_center_m=GRASP,
        joint_order=[j.get("joint") for j in root.find("actuator")],
    )


def initial(root, folder, home):
    cfg = calibrate(root)
    angles = dict(zip(cfg["joint_order"], home, strict=True))
    world = {"world": np.eye(4)}

    def visit(node, T):
        T = T @ local(node)
        j = node.find("joint")
        if j is not None:
            delta = vec(j.get("axis")) * angles[j.get("name")]
            if j.get("type") == "slide":
                T[:3, 3] += T[:3, :3] @ delta
            else:
                T[:3, :3] = T[:3, :3] @ R.from_rotvec(delta).as_matrix()
        world[node.get("name")] = T
        for child in node.findall("body"):
            visit(child, T)

    for b in root.findall("./worldbody/body"):
        visit(b, np.eye(4))
    matrices = np.stack(list(world.values()))
    np.savez(
        folder / "initial.npz",
        xpos=matrices[None, :, :3, 3],
        xquat=R.from_matrix(matrices[:, :3, :3]).as_quat(scalar_first=True)[None],
        qpos=home,
    )
    (folder / "bodies.json").write_text(json.dumps(list(world), indent=2))
    (folder / "calibration.json").write_text(json.dumps(cfg, indent=2))


def chain():
    robot = ET.parse(robot_assets() / "X5A.urdf")
    joints = []
    for i in range(1, 7):
        j = robot.find(f"./joint[@name='joint{i}']")
        pos, rot = origin(j)
        joints.append((transform(pos, rot.as_matrix()), vec(j.find("axis").get("xyz"))))
    return joints


def solve(joints, mount, q, target, *, desired=None, tip_m=GRASP):
    if desired is None:
        desired = R.from_euler("ZY", [np.pi / 2, np.pi / 2]).as_matrix()
    for _ in range(90):
        T = mount.copy()
        axes = []
        origins = []
        for angle, (offset, axis) in zip(q, joints, strict=True):
            T = T @ offset
            origins.append(T[:3, 3].copy())
            axes.append(T[:3, :3] @ axis)
            T[:3, :3] = T[:3, :3] @ R.from_rotvec(axis * angle).as_matrix()
        tip = T[:3, 3] + T[:3, 0] * tip_m
        err = np.r_[target - tip, R.from_matrix(desired @ T[:3, :3].T).as_rotvec()]
        if np.linalg.norm(err) < 2e-7:
            return q
        J = np.hstack([np.cross(axes, tip - np.array(origins)), axes]).T
        delta = J.T @ np.linalg.solve(J @ J.T + 1e-7 * np.eye(6), err)
        q = q + delta / max(1, np.linalg.norm(delta) / 0.20)
    raise ValueError(f"Unreachable wrist target {target}")


def forward(qpos, mounts):
    T = np.tile(np.asarray(mounts)[None], (len(qpos), 1, 1, 1))
    for i, (offset, axis) in enumerate(chain()):
        rotation = R.from_rotvec(qpos[:, [i, i + 8]].reshape(-1, 1) * axis).as_matrix()
        T = T @ offset
        T[:, :, :3, :3] = T[:, :, :3, :3] @ rotation.reshape(-1, 2, 3, 3)
    tool = T.copy()
    tool[:, :, :3, 3] += T[:, :, :3, 0] * TCP
    return T, tool
