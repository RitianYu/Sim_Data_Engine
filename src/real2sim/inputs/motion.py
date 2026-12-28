"""Time-resample already registered X5 TCP annotations. No implicit camera-to-base guess."""

import hashlib

import numpy as np
from scipy.spatial.transform import Rotation


def guidance(ref, cfg, grid):
    if not ref or ref.get("frame") != "x5_base" or ref.get("point") != "tcp":
        raise NotImplementedError(
            "Supply time-aligned dual TCP pose annotations retargeted to x5_base before planning"
        )
    with open(ref["path"], "rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != ref["sha256"]:
            raise ValueError("Motion reference changed after ingestion")
        f.seek(0)
        with np.load(f, allow_pickle=False) as data:
            t = np.asarray(data["t"], dtype=float)
            eef = np.asarray(data["eef_base"], dtype=float)
    if (
        t.ndim != 1
        or len(t) < 2
        or not np.isfinite(t).all()
        or not np.all(np.diff(t) > 0)
    ):
        raise ValueError("Motion requires increasing finite timestamps")
    if (
        eef.shape != (len(t), 2, 7)
        or not np.isfinite(eef).all()
        or not np.allclose(np.linalg.norm(eef[:, :, 3:], axis=-1), 1, atol=1e-4)
    ):
        raise ValueError("Expected two XYZ WXYZ poses at each time")
    world = np.asarray(cfg["T_world_base"])
    # Use the observed grasp center, while the kitchen expert retains tool orientation and grip timing.
    axis = (
        Rotation.from_quat(np.roll(eef[:, :, 3:].reshape(-1, 4), -1, axis=1))
        .as_matrix()[:, :, 0]
        .reshape(len(t), 2, 3)
    )
    centers = eef[:, :, :3] + axis * (cfg["grasp_center_m"] - cfg["tcp_m"])
    xyz = centers @ world[:3, :3].T + world[:3, 3]
    query = t[0] + (t[-1] - t[0]) * grid / grid[-1]
    return np.stack(
        [np.interp(query, t, x) for x in xyz.reshape(len(t), 6).T], axis=-1
    ).reshape(len(grid), 2, 3)
