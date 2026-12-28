"""Static arm configurations for sensor checks. Never build motion labels here."""

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.robots.kinematics import chain, transform
from real2sim.schemas.scene import check, identifier, vector
from real2sim.tasks.lounge.layout import Reach


def validate(poses):
    check(isinstance(poses, dict) and poses, "Specify named inspection poses")
    for key, q in poses.items():
        check(
            identifier(key) and vector(q, 12),
            "Need two groups of six joint angles (rad)",
        )


def snapshot(raw, cal, names, q):
    from real2sim.measure import mat, measured_frames

    sample = {k: raw[k][-1:].copy() for k in ("t", "xpos", "xquat", "qpos")}
    arms = Reach(cal, sample["qpos"][0])
    q = np.asarray(q).reshape(2, 6)
    check(
        np.isfinite(q).all()
        and (q >= arms.limits[:, 0]).all()
        and (q <= arms.limits[:, 1]).all(),
        "Inspection joint outside limits",
    )
    body = mat(sample["xpos"], sample["xquat"])[0]
    for j, side in enumerate(cal["arm_order"]):
        parent = arms.mounts[j]
        before = body[names.index(side + "_link6")].copy()
        for i, (offset, axis) in enumerate(chain()):
            parent = (
                parent
                @ offset
                @ transform(
                    np.zeros(3), Rotation.from_rotvec(q[j, i] * axis).as_matrix()
                )
            )
            body[names.index(f"{side}_link{i + 1}")] = parent
        delta = parent @ np.linalg.inv(before)
        for i in (7, 8):
            ix = names.index(f"{side}_link{i}")
            body[ix] = delta @ body[ix]
        sample["qpos"][0, 8 * j : 8 * j + 6] = q[j]
    sample["xpos"][0] = body[:, :3, 3]
    sample["xquat"][0] = np.roll(
        Rotation.from_matrix(body[:, :3, :3]).as_quat(), 1, axis=1
    )
    measured_frames(sample, cal, names)
    return sample


def verify(folder, poses, raw, cal, names, settings):
    """Validate records against requested FK and the actual robot camera order."""
    from PIL import Image

    from real2sim.engine import read

    validate(poses)
    parent = folder / "preview/inspection"
    check(
        {p.name for p in parent.iterdir()} == set(poses), "Incomplete inspection poses"
    )
    for label, angles in poses.items():
        sub = parent / label
        info = read(sub / "capture.json")
        sample = snapshot(raw, cal, names, angles)
        expected = (
            sample["T_world_base"][0] @ sample["T_base_camera"][0] @ cal["T_cv_gl"]
        )
        check(
            info["source"] == "inspection_fk"
            and info["task_verified"] is False
            and info["camera_order"] == cal["camera_order"]
            and info["settings"] == settings
            and np.allclose(info["qpos"], sample["qpos"][0], atol=1e-6, rtol=0)
            and np.asarray(info["T_world_gl"]).shape == expected.shape
            and np.allclose(info["T_world_gl"], expected, atol=1e-5, rtol=0),
            "Invalid inspection capture " + label,
        )
        for cam in cal["camera_order"]:
            with Image.open(sub / (cam + ".png")) as im:
                check(
                    im.size == tuple(cal["size_wh"]) and im.mode == "RGB",
                    "Inspection camera format",
                )
                im.verify()
