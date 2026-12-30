"""A release exists only after the independent observations, states and previews agree."""

import csv
import io
import subprocess
from concurrent.futures import ThreadPoolExecutor

import imageio_ffmpeg as ff
import numpy as np
from PIL import Image

from .engine import read, write
from .measure import derive, poses
from .robots.kinematics import forward
from .robots.x5 import CAMERAS, FPS, HEIGHT, SIDES, WIDTH
from .scenes.checks import checked_scene


def require(condition, message):
    if not condition:
        raise ValueError(message)


def states(folder):
    physics = folder / "physics"
    cfg = read(physics / "calibration.json")
    report = read(physics / "validation.json")
    require(report["task_pass"], "Rejected physics")
    computed_cfg, computed, measurements = derive(folder)
    require(computed_cfg == cfg and computed["task_pass"], "Stale task or calibration")
    require(
        read(physics / "bodies.json") == read(folder / "scene/bodies.json"),
        "Wrong body mapping",
    )
    for key, value in computed.items():
        saved = report.get(key)
        if isinstance(value, (float, list)):
            require(
                saved is not None and np.allclose(saved, value, atol=1e-9, rtol=1e-9),
                "Stale metric " + key,
            )
        else:
            require(saved == value, "Stale report " + key)

    require(
        tuple(cfg["camera_order"]) == CAMERAS
        and tuple(cfg["arm_order"]) == SIDES
        and cfg["fps"] == FPS
        and cfg["size_wh"] == [WIDTH, HEIGHT],
        "Wrong rig",
    )
    for key, v in read(folder / "scene/calibration.json").items():
        require(cfg[key] == v, "Calibration mismatch " + key)
    with (
        np.load(physics / "physics_500hz.npz") as full,
        np.load(physics / "trajectory_25hz.npz") as sampled,
        np.load(folder / "plan/commands.npz") as plan,
        np.load(physics / "raw.npz") as raw,
    ):
        a = dict(sampled)
        require(set(a) == set(full.files), "Different state fields")
        for key in full.files:
            x = full[key]
            require(
                key in measurements
                and np.allclose(x, measurements[key], atol=1e-9, rtol=1e-9),
                "State differs from measurements " + key,
            )
            require(
                np.isfinite(x).all() and np.array_equal(x[::20], a[key]),
                "Subsampling mismatch " + key,
            )
            if key in raw:
                require(np.array_equal(x, raw[key]), "Modified measured state " + key)
        require(
            np.array_equal(plan["ctrl"], full["ctrl"])
            and np.array_equal(plan["t"], full["t"]),
            "Control history mismatch",
        )
        require(
            len(full["t"]) == 20 * (len(a["t"]) - 1) + 1, "Missing terminal observation"
        )
    n = len(a["t"])
    require(
        a["eef_base"].shape == (n, 2, 7) and a["T_base_camera"].shape == (n, 3, 4, 4),
        "Bad state shapes",
    )
    require(
        np.array_equal(a["step"], np.arange(n) * 20)
        and np.allclose(a["t"], np.arange(n) / FPS, rtol=0, atol=1e-10),
        "Clock mismatch",
    )
    require(
        np.allclose(a["T_world_base"], cfg["T_world_base"], atol=1e-7, rtol=0),
        "Base drift",
    )
    require(
        np.allclose(a["T_base_camera"][:, 0], cfg["T_base_head_cv"], atol=1e-7, rtol=0),
        "Head drift",
    )
    link, tool = forward(a["qpos"], cfg["T_base_arm_mount"])
    require(
        abs(link @ cfg["T_link6_wrist_cv"] - a["T_base_camera"][:, 1:]).max() < 1e-5,
        "Wrist mount drift",
    )
    require(
        abs(tool - a["T_base_eef"]).max() < 1e-5
        and np.allclose(poses(a["T_base_eef"]), a["eef_base"], atol=1e-7, rtol=0),
        "EEF mismatch",
    )
    return cfg, a, report


def path(camera, i):
    return f"rgb/{camera}/{i:04d}.png"


def observations(a):
    handle = io.StringIO(newline="")
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(
        [
            "frame",
            "step",
            "t",
            *CAMERAS,
            *[
                s + "_" + v
                for s in SIDES
                for v in ("x", "y", "z", "qw", "qx", "qy", "qz")
            ],
            "left_opening_m",
            "right_opening_m",
        ]
    )
    for i, t in enumerate(a["t"]):
        writer.writerow(
            [
                i,
                a["step"][i],
                t,
                *[path(cam, i) for cam in CAMERAS],
                *a["eef_base"][i].ravel(),
                *a["gripper_width"][i],
            ]
        )
    return handle.getvalue()


def images(folder, a):
    records = read(folder / "render.json")
    rows = []
    for job, result in zip(records["jobs"], records["results"], strict=True):
        cfg = result["settings"]
        require(
            cfg["/rtx/rendermode"] == "PathTracing"
            and cfg["/rtx/pathtracing/spp"] == 16
            and cfg["/rtx/pathtracing/maxBounces"] == 6
            and cfg["/rtx/pathtracing/totalSpp"] == 16
            and cfg["/rtx/pathtracing/clampSpp"] == 0,
            "Invalid renderer",
        )
        require(
            [r["index"] for r in result["frames"]]
            == list(range(job["begin"], job["end"])),
            "Frame range mismatch",
        )
        rows.extend(result["frames"])
    n = len(a["t"])
    require([r["index"] for r in rows] == list(range(n)), "Frame coverage mismatch")
    expected = {path(cam, i) for cam in CAMERAS for i in range(n)}
    actual = {str(p.relative_to(folder)) for p in (folder / "rgb").rglob("*.png")}
    require(actual == expected, "Unexpected or missing observations")

    def check(row):
        i = row["index"]
        require(
            row["step"] == a["step"][i] and row["camera_error"] < 1e-6,
            "Camera or step mismatch",
        )
        for cam, mean in zip(CAMERAS, row["mean"], strict=True):
            name = folder / path(cam, i)
            with Image.open(name) as im:
                require(im.size == (WIDTH, HEIGHT) and im.mode == "RGB", str(name))
                x = np.asarray(im)
                require(
                    round(float(x.mean()), 2) == mean and x.std() > 3,
                    f"Wrong or empty image {name}",
                )

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(check, rows))
    return max(r["camera_error"] for r in rows)


def preview(folder, a, create):
    def images(cam, index):
        return folder / "rgb" / cam / f"{index}.png"

    preview_streams(folder / "videos", len(a["t"]), images, create)


def preview_streams(movies, n, images, create):
    """Encode and validate synchronized X5 videos for either PNG layout."""
    if create:
        movies.mkdir(exist_ok=True)
    for label in (*CAMERAS, "three_views"):
        cameras = CAMERAS if label == "three_views" else [label]
        out = movies / (label + ".mp4")
        if create:
            args = [
                ff.get_ffmpeg_exe(),
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-filter_complex_threads",
                "3",
            ]
            for cam in cameras:
                args += [
                    "-framerate",
                    str(FPS),
                    "-start_number",
                    "0",
                    "-threads",
                    "3",
                    "-i",
                    str(images(cam, "%04d")),
                ]
            if len(cameras) > 1:
                args += ["-filter_complex", "[0:v][1:v][2:v]hstack=inputs=3"]
            args += [
                "-an",
                "-c:v",
                "libx264",
                "-threads",
                "6",
                "-preset",
                "veryfast",
                "-crf",
                "16",
                "-g",
                "12",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(out),
            ]
            subprocess.run(args, check=True)
        reader = ff.read_frames(str(out))
        meta = next(reader)
        require(
            meta["fps"] == FPS
            and tuple(meta["size"]) == (WIDTH * len(cameras), HEIGHT),
            "Preview format mismatch",
        )
        count = 0
        for i, frame in enumerate(reader):
            count += 1
            if i in {0, n // 4, 2 * n // 4, 3 * n // 4, n - 1}:
                data = np.frombuffer(frame, np.uint8).reshape(HEIGHT, -1, 3)
                for j, cam in enumerate(cameras):
                    with Image.open(images(cam, f"{i:04d}")) as im:
                        err = np.abs(
                            data[:, WIDTH * j : WIDTH * (j + 1)]
                            - np.asarray(im, dtype=float)
                        ).mean()
                        require(err < 10, "Preview misalignment")
        require(count == n, f"Incomplete preview {label}")


def validate(folder, create=False):
    request = read(folder / "request.json")
    if create or request["version"] == 2:
        bundle = checked_scene(folder, trajectory=True)
        require(
            request["version"] == 2 and request["task"] == bundle.spec["task"],
            "Wrong request",
        )
    else:
        require(
            request["version"] == 1
            and read(folder / "scene_spec.json")["version"] == 1,
            "Bad historical episode",
        )
    _, a, _ = states(folder)
    for file in ["scene/visual.usdc", "scene/scene.blend", "physics/physics.usdc"]:
        require((folder / file).stat().st_size > 0, f"Missing {file}")
    error = images(folder, a)
    csv_path = folder / "observations.csv"
    if create:
        csv_path.write_text(observations(a))
    require(csv_path.read_text() == observations(a), "Observation index mismatch")
    preview(folder, a, create)
    return dict(
        schema_version=request["version"],
        **(
            dict(
                scene="scene_spec.json",
                assets="scene/assets.json",
                physics_spec="scene/physics_spec.json",
                alignment="scene/alignment.json",
                base_scene_id=bundle.spec["base_scene_id"],
            )
            if request["version"] == 2
            else {}
        ),
        task=read(folder / "scene_spec.json")["task"],
        engine="Isaac Sim 5.1 PhysX",
        renderer="PathTracing",
        spp=16,
        samples=len(a["t"]),
        physics_steps=int(a["step"][-1]),
        rgb_count=3 * len(a["t"]),
        fps=FPS,
        cameras=list(CAMERAS),
        measured="physics/trajectory_25hz.npz",
        index="observations.csv",
        physics="physics/validation.json",
        source="request.json",
        status="PASS",
        max_camera_error=error,
    )


def release(folder):
    manifest = validate(folder, create=True)
    write(folder / "manifest.json", manifest)
    return manifest


def verify(folder):
    expected = validate(folder)
    require(read(folder / "manifest.json") == expected, "Stale release")
    return expected
