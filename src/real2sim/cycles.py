"""Prepare an offline Cycles render from the frozen physical replay."""

import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from real2sim import engine
from real2sim.measure import measured_frames
from real2sim.motion.io import read, save_arrays, write
from real2sim.motion.protocol import CAMERAS
from real2sim.motion.verify import check

BLENDER = engine.BASE / "backends/blender"


def source(scene):
    request = read(scene / "request.json")
    environment = scene / "world/environment.blend"
    check(
        environment.is_file(),
        "Blender source unavailable. Specify --renderer isaac for USD-only scenes",
    )
    if "master" not in request:
        return dict(
            blend=str(environment),
            layout={"T": np.eye(4).tolist(), "remove": []},
            kind="environment",
        )
    # The scene verifier authenticates the layout, master and assembly inputs.
    layout = read(Path(request["world"]).with_name("layout.json"))
    blend = Path(request["master"]) / "room.blend"
    T = np.asarray(layout["T"])
    check(
        blend.is_file()
        and layout["source"] == str(blend)
        and T.shape == (4, 4)
        and np.allclose(T[3], [0, 0, 0, 1])
        and np.allclose(T[:3, :3].T @ T[:3, :3], np.eye(3))
        and np.linalg.det(T[:3, :3]) > 0,
        "invalid master or assembly transform",
    )
    return dict(
        blend=str(blend),
        layout={"T": layout["T"], "remove": layout["remove"]},
        kind="master",
        version=request["master_version"],
    )


def scene_plan(scene):
    names = read(scene / "scene/bodies.json")
    robot = {"world", "x5_base"}
    for side in ("left", "right"):
        robot.add(side + "_base_link")
        robot.update(f"{side}_link{i}" for i in range(1, 9))
    check(robot.issubset(names) and len(names) == len(set(names)), "X5 body map")
    payloads = [name for name in names if name not in robot]
    check(payloads, "missing physical payloads")
    return dict(scene=str(scene), source=source(scene), payloads=payloads)


def render(out, scene, raw, cal, gpus):
    plan = scene_plan(scene)
    check(
        cal["size_wh"] == [640, 480]
        and cal["camera_order"] == ["cam_" + c for c in CAMERAS]
        and cal["fps"] == 25
        and "zero distortion" in cal["projection"],
        "X5 camera calibration",
    )
    names = read(scene / "scene/bodies.json")
    observed = raw["T_world_base"][:, None] @ raw["T_base_camera"] @ cal["T_cv_gl"]
    # Recompute measured FK and both wrist attachments without changing the stored trace.
    measured = dict(raw)
    bodies, _, _, _ = measured_frames(measured, cal, names)
    cameras = (
        measured["T_world_base"][:, None] @ measured["T_base_camera"] @ cal["T_cv_gl"]
    )
    check(abs(cameras - observed).max() < 1e-5, "wrist attachment")
    work = out / "work"
    write(work / "plan.json", plan)
    save_arrays(work / "poses.npz", body=bodies[::10], camera=cameras[::10])
    engine.kit(out, "rig", gpus[0], "trajectory_rig.py", scene)

    def shard(gpu, indices):
        label = f"cycles-{gpu}"
        path = work / label
        write(path / "indices.json", indices)
        engine.blender(
            out,
            label,
            "--disable-autoexec",
            "-P",
            BLENDER / "trajectory.py",
            "--",
            out,
            path,
            gpu=gpu,
        )
        with (path / "sensor.log").open("x") as log:
            subprocess.run(
                ["/bin/bash", BLENDER / "room_sensor.sh", "--trajectory", out, path],
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        print("DONE", label, len(indices), flush=True)

    order = list(range(len(cameras[::10])))
    with ThreadPoolExecutor(max_workers=len(gpus)) as pool:
        futures = [
            pool.submit(shard, g, order[j :: len(gpus)])
            for j, g in enumerate(gpus)
            if j < len(order)
        ]
        for f in futures:
            f.result()
    return plan


def validate_frame(frame):
    s = frame["settings"]
    check(
        s.get("engine") == "CYCLES"
        and s.get("device") == "GPU"
        and len(s["cuda"]) == 1
        and s.get("spp") == 32
        and s.get("bounces") == 16
        and s.get("denoise") is True
        and s.get("adaptive") is False
        and s.get("seed") == 41
        and s.get("sensor") == "vtt-x5-pinhole-v1"
        and np.isfinite(s["ev"])
        and 0 <= frame["pixel_error"] < 0.003
        and 0 <= frame["body_error"] < 2e-5,
        "Cycles settings, projection or measured body mismatch",
    )
