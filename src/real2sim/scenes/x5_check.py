"""Recompute physical acceptance and action equivalence without either Kit process."""

from pathlib import Path
import shutil
import numpy as np
from PIL import Image
from real2sim.engine import read, write
from real2sim.measure import measured_frames, mat
from real2sim.robots.dojo import diagnostic, SIDES
from real2sim.robots.x5 import robot_assets
from real2sim.schemas.scene import Scene, check
from real2sim.tasks.lounge.layout import Reach
from . import settle
from .review_layouts import REQUIRED

STEPS = (1500, 2650, 2840)


def maximum(value):
    return float(np.max(np.abs(value)))


def cameras(path, raw, cfg, cal):
    preview = path / "preview"
    report = read(preview / "capture.json")
    settings = report["settings"]
    check(
        settings["/rtx/rendermode"] == "PathTracing"
        and settings["/rtx/pathtracing/maxBounces"] == 6
        and settings["/rtx/pathtracing/spp"]
        == settings["/rtx/pathtracing/totalSpp"]
        == 16
        and settings["/rtx/pathtracing/clampSpp"] == 0,
        "wrong PT",
    )
    for t in STEPS:
        check(
            np.array_equal(report["poses"][str(t)], raw["camera_gl"][t // 10 - 1]),
            "stale camera",
        )
        for name in cal["camera_order"]:
            with Image.open(preview / f"{t}-{name}.png") as im:
                check(
                    im.size == (640, 480)
                    and im.mode == "RGB"
                    and np.asarray(im).std() > 5,
                    "invalid view",
                )
    labels = read(preview / "labels.json")
    ids = np.load(preview / "instances.npz")["ids"]
    counts = {
        k: int(
            np.isin(
                ids,
                [
                    int(i)
                    for i, label in labels.items()
                    if label.startswith(f"/Props/{k}/")
                ],
            ).sum()
        )
        for k in REQUIRED
    }
    check(all(counts[k] >= limit for k, limit in REQUIRED.items()), "occlusion")
    for n, key in enumerate(cal["camera_order"]):
        c = cfg["cameras"][key]
        check(
            np.allclose(c["K"], cal["K"][n], atol=1e-6, rtol=0),
            "wrong camera intrinsics",
        )
    expected = (
        raw["T_world_base"][10::10, None]
        @ raw["T_base_camera"][10::10]
        @ cal["T_cv_gl"]
    )
    err = maximum(expected - raw["camera_gl"])
    check(err < 1e-5, "wrist attachment error")
    return counts, err


def analyze(root, key, save=False):
    source = Path((root / "source").read_text().strip()) / key
    case = root / key
    src = source / "scene"
    scene = case / "scene"
    dst = scene / "settle"
    bundle = Scene.load(source)
    names = read(src / "bodies.json")
    cal = read(src / "calibration.json")
    initial = dict(np.load(src / "initial.npz"))
    actions = read(case / "actions.json")
    ik = bundle.spec["variation"]["ik"]
    check(actions == diagnostic(initial["qpos"], ik), "changed action stream")
    count = 1501 + 10 * len(actions)
    data = {}
    records = {}
    meta = {}
    for engine in ["real", "dojo"]:
        p = case / engine
        a = dict(np.load(p / "states.npz"))
        cfg = read(p / "config.json")
        check(
            cfg["dt"] == 0.004 and cfg["device"] == "cpu" and len(cfg["arms"]) == 2,
            "simulator mismatch",
        )
        for arm in cfg["arms"]:
            asset = Path(arm["asset"])
            if engine == "real":
                check(asset == robot_assets() / "ARX.usd", "wrong asset")
            else:
                check(
                    asset.read_bytes() == (robot_assets() / "ARX.usd").read_bytes(),
                    "reference asset mismatch",
                )
            check(
                arm["solver"] == [True, 8, 0]
                and arm["stiffness"] == [4400] * 6 + [2300] * 2
                and arm["damping"] == [40] * 6 + [100] * 2
                and arm["velocity"][:6] == [5] * 6
                and arm["effort"] == [100] * 8
                and np.allclose(arm["armature"][:6], 0.01),
                "wrong actuator",
            )
            del arm["asset"]
        check(
            a["qpos"].shape == a["ctrl"].shape == (count, 16)
            and a["xpos"].shape == (count, len(names), 3)
            and np.array_equal(a["t"], np.arange(count) * 0.004)
            and all(np.isfinite(x).all() for x in a.values()),
            "bad trace",
        )
        check(
            maximum(a["qpos"][0] - initial["qpos"]) < 1e-6
            and maximum(a["xpos"][0, 20:] - initial["xpos"][0, 20:]) < 0.002,
            "different initial condition",
        )
        if engine == "real":
            # The benchmark's [0.707,0,0,0.707] is rounded. Record the actual fixed transforms.
            mounted = np.linalg.inv(cal["T_world_base"]) @ mat(
                a["xpos"][0, [2, 11]], a["xquat"][0, [2, 11]]
            )
            check(
                maximum(mounted - cal["T_base_arm_mount"]) < 0.0004,
                "unexpected mounting change",
            )
            cal["nominal_T_base_arm_mount"] = cal["T_base_arm_mount"]
            cal["T_base_arm_mount"] = mounted.tolist()
            cal["physics_hz"] = 250
            cal["finger_gap_offset_m"] = 0.0
            cal["joint_action_keys"] = [
                "left_arm_joint_state",
                "left_ee_joint_state",
                "right_arm_joint_state",
                "right_ee_joint_state",
            ]
            cal["gripper_action_scale_m"] = [-0.01, 0.044]
            cal["R_link6_gripper"] = [
                [0.0, 0.0, -1.0],
                [1.0, 0.0, 0.0],
                [0.0, -1.0, 0.0],
            ]
            cal["profile"] = "robodojo_dual_x5"
            cal["tool_offset_m"] = [0.155, 0, 0]
        _, _, base, fk = measured_frames(a, cal, names)
        check(
            maximum(a["qpos"][1501] - a["qpos"][1500]) > 1e-6, "controller not stepping"
        )
        if engine == "dojo":
            world = mat(a["link6_world"][..., :3], a["link6_world"][..., 3:])
            check(
                maximum(
                    world - a["T_world_base"][10::10, None] @ a["T_base_link6"][10::10]
                )
                < 1e-6,
                "RoboDojo EEF mismatch",
            )
        pixels, camera = cameras(p, a, cfg, cal)
        pairs = dict(np.load(p / "contacts.npz"))
        check(all(x.shape == (count,) for x in pairs.values()), "contacts incomplete")
        target = names.index("apple")
        touch = [
            pairs.get("apple|" + ik["side"] + "_link" + str(i), np.zeros(count)) > 0
            for i in [7, 8]
        ]
        grasp = int(np.count_nonzero(touch[0] & touch[1]))
        rise = 1000 * float(
            a["xpos"][2650:2841, target, 2].max() - a["xpos"][1500, target, 2]
        )
        records[engine] = dict(
            fk=fk,
            mount=base,
            camera=camera,
            pixels=pixels,
            both_fingers_steps=grasp,
            apple_lift_mm=rise,
        )
        a["pairs"] = pairs
        data[engine] = a
        meta[engine] = cfg
    check(meta["real"] == meta["dojo"], "robot and sensor config mismatch")
    a, b = data["real"], data["dojo"]
    delta = {
        k: maximum(a[k] - b[k])
        for k in (
            "ctrl",
            "qpos",
            "xpos",
            "xquat",
            "camera_gl",
            "link6_base",
            "eef_base",
            "gripper_width",
        )
    }
    delta["tcp_m"] = float(
        np.linalg.norm(a["eef_base"][..., :3] - b["eef_base"][..., :3], axis=-1).max()
    )
    delta["contacts_equal"] = a["pairs"].keys() == b["pairs"].keys() and all(
        np.array_equal(x, b["pairs"][k]) for k, x in a["pairs"].items()
    )
    same = (
        all(v < 1e-5 for k, v in delta.items() if k != "contacts_equal")
        and delta["contacts_equal"]
    )
    if save:
        dst.mkdir(parents=True, exist_ok=True)
        for item in [
            "assets.json",
            "physics_spec.json",
            "alignment.json",
            "bodies.json",
        ]:
            shutil.copyfile(src / item, scene / item)
        write(
            case / "scene_spec.json",
            dict(bundle.spec, settle_steps=1500, robot_profile=cal["profile"]),
        )
        write(scene / "calibration.json", cal)
        initial["qpos"] = initial["qpos"].astype("f")
        initial["ctrl"] = a["ctrl"][:1]
        initial["xpos"][0, 2:20] = a["xpos"][0, 2:20]
        initial["xquat"][0, 2:20] = a["xquat"][0, 2:20]
        np.savez(scene / "initial.npz", **initial)
        np.savez(
            dst / "raw.npz",
            **{k: a[k][:1501] for k in ("t", "ctrl", "qpos", "xpos", "xquat")},
        )
        np.savez(
            dst / "contacts.npz",
            **{k: v[:1501] for k, v in a["pairs"].items() if v[:1501].any()},
        )
        tests = read(case / "containers.json")
        joints = {}
        for d, side in enumerate(SIDES):
            q = a["qpos"][:, d * 8 : d * 8 + 8]
            joints[side] = dict(
                travel_rad=float(q[1630, 0] - q[0, 0]),
                return_error_rad=maximum(q[1760] - q[0]),
            )
        write(dst / "probes.json", dict(cavities=tests["cavities"], joints=joints))
        write(dst / "native.json", tests["native"])
    for engine, row in data.items():
        fields = {
            k: row[k]
            for k in (
                "t",
                "T_world_base",
                "link6_base",
                "eef_base",
                "eef_arm",
                "T_base_camera",
                "qpos",
                "ctrl",
            )
        }
        fields["finger_gap_m"] = np.maximum(
            0, row["qpos"][:, [6, 14]] + row["qpos"][:, [7, 15]]
        )
        tcp = row["T_base_eef"]
        gripper_R = tcp[:, :, :3, :3] @ cal["R_link6_gripper"]
        sp = np.clip(-gripper_R[..., 2, 0], -1.0, 1.0)
        lock = abs(sp) >= 1.0 - 1e-9
        roll = np.where(
            lock, 0.0, np.arctan2(gripper_R[..., 2, 1], gripper_R[..., 2, 2])
        )
        yaw = np.where(
            lock,
            np.arctan2(-gripper_R[..., 0, 1], gripper_R[..., 1, 1]),
            np.arctan2(gripper_R[..., 1, 0], gripper_R[..., 0, 0]),
        )
        fields["tcp_cm_rpy_rad"] = np.concatenate(
            [tcp[:, :, :3, 3] * 100, np.stack([roll, np.arcsin(sp), yaw], axis=-1)],
            axis=2,
        )
        fields["T_world_link6"] = row["T_world_base"][:, None] @ row["T_base_link6"]
        fields["observation_index"] = np.arange(1500, count, 10)
        fields["action_index"] = np.maximum(-1, (np.arange(count) - 1501) // 10)
        result = case / engine / "robot.npz"
        if save:
            np.savez_compressed(result, **fields)
        else:
            with np.load(result) as actual:
                check(
                    all(np.array_equal(actual[k], v) for k, v in fields.items()),
                    "stale measured frames",
                )
    check(read(scene / "calibration.json") == cal, "calibration changed")
    report = settle.evaluate(case, bundle, hz=250)
    reach = Reach(cal, initial["qpos"].astype("f"))
    report["ik"] = reach.check(
        *(a["xpos"][1500, names.index(obj)] for obj in ("apple", "empty_bowl"))
    )
    row = dict(
        key=key,
        side=ik["side"],
        actions=len(actions),
        steps=count - 1,
        static=report["passed"],
        same=bool(same),
        peak_mm=1000
        * max(o["peak_displacement_m"] for o in report["objects"].values()),
        support=min(o["contact_fraction"] for o in report["objects"].values()),
        errors=delta,
        measurements=records,
    )
    if save:
        write(dst / "validation.json", report)
        if report["passed"] and same and (scene / "candidate.usdc").exists():
            (scene / "candidate.usdc").rename(scene / "ready.usdc")
    check(
        (
            scene / ("ready.usdc" if report["passed"] and same else "candidate.usdc")
        ).is_file(),
        "missing native layer",
    )
    check(read(dst / "validation.json") == report, "stale static report")
    return row


def audit(root, save=False):
    root = root.resolve()
    keys = read(root / "protocol.json")["keys"]
    rows = [analyze(root, k, save) for k in keys]
    if save:
        write(root / "results.json", rows)
    else:
        check(rows == read(root / "results.json"), "obsolete metrics")
    return rows
