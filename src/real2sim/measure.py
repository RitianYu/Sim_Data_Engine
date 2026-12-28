import json
import shutil

import numpy as np
from scipy.spatial.transform import Rotation as R

from .robots.kinematics import forward
from .tasks import plugin


def poses(matrices):
    shape = matrices.shape[:-2]
    q = (
        R.from_matrix(matrices[..., :3, :3].reshape(-1, 3, 3))
        .as_quat(scalar_first=True)
        .reshape(*shape, 4)
    )
    neg = (q[1:] * q[:-1]).sum(-1) < 0
    q[1:] *= np.cumprod(np.where(neg, -1.0, 1.0), axis=0)[..., None]
    return np.concatenate([matrices[..., :3, 3], q], axis=-1)


def mat(p, q):
    T = np.broadcast_to(np.eye(4), (*p.shape[:-1], 4, 4)).copy()
    T[..., :3, 3] = p
    T[..., :3, :3] = (
        R.from_quat(np.roll(q.reshape(-1, 4), -1, axis=-1))
        .as_matrix()
        .reshape(*p.shape[:-1], 3, 3)
    )
    return T


def measured_frames(a, cfg, names):
    """Attach measured TCPs and camera transforms to a complete physical trace."""
    L = len(a["t"])
    T = mat(a["xpos"], a["xquat"])
    W = T[:, names.index("x5_base")]
    H = np.linalg.inv(W)
    mount = H[:, None] @ T[:, [names.index(s + "_base_link") for s in cfg["arm_order"]]]
    link = H[:, None] @ T[:, [names.index(s + "_link6") for s in cfg["arm_order"]]]
    tool = link.copy()
    tool[:, :, :3, 3] += link[:, :, :3, 0] * cfg["tcp_m"]
    cams = np.zeros((L, 3, 4, 4))
    cams[:, 0] = cfg["T_base_head_cv"]
    cams[:, 1:] = link @ cfg["T_link6_wrist_cv"]
    a.update(
        T_world_base=W,
        T_base_link6=link,
        T_base_eef=tool,
        T_base_camera=cams,
        eef_base=poses(tool),
        link6_base=poses(link),
        eef_arm=poses(np.linalg.inv(mount) @ tool),
        gripper_width=a["qpos"][:, [6, 14]]
        + a["qpos"][:, [7, 15]]
        + cfg.get("finger_gap_offset_m", 0.000816),
    )
    fk, ft = forward(a["qpos"], cfg["T_base_arm_mount"])
    err = float(abs(ft - tool).max())
    base = float(abs(mount - cfg["T_base_arm_mount"]).max())
    if err >= 1e-4 or base >= 1e-5 or abs(W - cfg["T_world_base"]).max() >= 1e-6:
        raise ValueError("FK or fixed mount mismatch")
    return T, tool, base, err


def derive(folder):
    scene, d = folder / "scene", folder / "physics"
    task = json.loads((folder / "scene_spec.json").read_text())["task"]
    checks = plugin(task, "validation")
    if (folder / "work/simulate/exit").read_text().strip() != "0":
        raise ValueError("Physics process failed")

    a = dict(np.load(d / "raw.npz"))
    secs = float(a.pop("seconds"))
    contacts = dict(np.load(d / "contacts.npz"))
    cfg = json.loads((scene / "calibration.json").read_text())
    names = json.loads((scene / "bodies.json").read_text())
    if not all(np.isfinite(x).all() for x in a.values()):
        raise ValueError("Non-finite state")
    L = len(a["t"])
    with np.load(folder / "plan/commands.npz") as plan:
        if not np.array_equal(plan["ctrl"], a["ctrl"]) or not np.array_equal(
            plan["t"], a["t"]
        ):
            raise ValueError("Incomplete or mismatched physics execution")
    if (
        L < 2
        or (L - 1) % 20
        or not np.allclose(a["t"], np.arange(L) / 500, atol=1e-9, rtol=0)
    ):
        raise ValueError("Unexpected clock")

    a["step"] = np.arange(L)
    T, tool, base, err = measured_frames(a, cfg, names)
    events = json.loads((d / "events.json").read_text())
    feedback = plugin(task, "feedback")
    if any(value.shape != (L,) for value in contacts.values()):
        raise ValueError("Bad contact timeline")
    recomputed = [
        feedback.gate(i, names, a["xpos"][i], a["xpos"][0], contacts)
        for i in feedback.CHECKPOINTS
    ]
    if recomputed != events:
        raise ValueError("Feedback disagrees with physical evidence")
    report = checks.evaluate(T, names, a, contacts, events)
    report.update(
        physics_wall_s=secs,
        urdf_fk_max_error=err,
        mount_max_error=base,
        arm_path_m=np.linalg.norm(np.diff(tool[:, :, :3, 3], axis=0), axis=-1)
        .sum(axis=0)
        .tolist(),
    )
    cfg.update(contact=checks.CONTACTS, source="Isaac Sim 5.1 PhysX CPU TGS")
    return cfg, report, a


def analyze(folder):
    scene, d = folder / "scene", folder / "physics"
    cfg, report, a = derive(folder)
    (d / "calibration.json").write_text(json.dumps(cfg, indent=2))
    shutil.copyfile(scene / "bodies.json", d / "bodies.json")
    (d / "validation.json").write_text(json.dumps(report, indent=2))
    if not report["task_pass"]:
        raise RuntimeError("Physical validation failed. See physics/validation.json")
    np.savez(d / "physics_500hz.npz", **a)
    np.savez(d / "trajectory_25hz.npz", **{k: v[::20] for k, v in a.items()})
    return report
