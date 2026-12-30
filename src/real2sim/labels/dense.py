"""Build 25 Hz RGB observations from the actual 250 Hz traces, never a new rollout."""

import argparse
import hashlib
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

from real2sim import cycles
from real2sim.motion.io import read, save_arrays, turn, write
from real2sim.motion.protocol import CAMERAS
from real2sim.motion.replay import verify
from real2sim.motion.session import worker
from real2sim.motion.verify import check


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def trace(root, n):
    segments = [dict(np.load(turn(root, i) / "states.npz")) for i in range(n)]
    raw = {
        k: np.concatenate([a[k][int(j > 0) :] for j, a in enumerate(segments)])
        for k in segments[0]
    }
    check(
        np.allclose(
            raw["t"], (1500 + np.arange(len(raw["t"]))) / 250, rtol=0, atol=1e-8
        ),
        "physical clock",
    )
    check((len(raw["t"]) - 1) % 10 == 0, "25 Hz boundary")
    return raw


def render(job):
    d, scene, gpu, items = job
    write(d / "session.json", dict(scene=str(scene), timeout=360))
    for j, (k, raw) in enumerate(items):
        p = turn(d, j)
        write(p / "obs.json", dict(step=1500 + k))
        save_arrays(
            p / "snapshot.npz",
            **{
                key: raw[key][k : k + 1]
                for key in ("t", "xpos", "xquat", "qpos", "ctrl")
            },
        )
        write(p / "command.json", dict(finish=j == len(items) - 1))
    proc = worker(d, scene, "render", gpu)
    print("START", gpu, len(items), proc.pid, flush=True)
    status = proc.wait()
    check(
        status == 0
        and read(d / "work/render/complete.json")
        == dict(role="render", turns=len(items) - 1),
        "PT worker " + str(gpu),
    )
    print("DONE", gpu, len(items), flush=True)
    return [(k, turn(d, j)) for j, (k, _) in enumerate(items)]


def measure_frame(raw, k, cal, path):
    frame = read(path / "frame.json")
    s = frame["settings"]
    check(
        frame["step"] == 1500 + k
        and s["/rtx/rendermode"] == "PathTracing"
        and s["/rtx/pathtracing/spp"] == s["/rtx/pathtracing/totalSpp"] == 16
        and s["/rtx/pathtracing/maxBounces"] == 6,
        "PT clock/settings",
    )
    cam = raw["T_world_base"][k] @ raw["T_base_camera"][k] @ cal["T_cv_gl"]
    check(abs(cam - frame["cameras"]).max() < 1e-5, "camera transform")
    snap = dict(np.load(path / "snapshot.npz"))
    for key in ("t", "xpos", "xquat", "qpos", "ctrl"):
        check(np.array_equal(raw[key][k], snap[key][0]), "snapshot " + key)
    return frame


def reusable(d, scene, items):
    slot = d / "work/render"
    check(read(d / "session.json")["scene"] == str(scene), "wrong scene")
    end = time.monotonic() + 900
    while not (slot / "exit").is_file():
        if time.monotonic() > end:
            raise TimeoutError(slot)
        time.sleep(3)
    check(
        (slot / "exit").read_text().strip() == "0"
        and read(slot / "complete.json") == dict(role="render", turns=len(items) - 1),
        "incomplete shard",
    )
    return [(k, turn(d, j)) for j, (k, _) in enumerate(items)]


def isaac_points(root, n, raw, out, scene, gpus, reuse):
    points = {
        read(turn(root, i) / "obs.json")["step"] - 1500: turn(root, i)
        for i in range(n + 1)
    }
    missing = [(k, raw) for k in range(0, len(raw["t"]), 10) if k not in points]
    work = [
        (out / "work" / str(g), scene, g, missing[j :: len(gpus)])
        for j, g in enumerate(gpus)
        if missing[j :: len(gpus)]
    ]
    with ThreadPoolExecutor(len(gpus)) as pool:
        futures = []
        for job in work:
            _, _, gpu, items = job
            if reuse and (reuse / "work" / str(gpu)).is_dir():
                futures.append(
                    pool.submit(reusable, reuse / "work" / str(gpu), scene, items)
                )
            else:
                futures.append(pool.submit(render, job))
        extra = dict(pair for fut in futures for pair in fut.result())

    return points, extra


RENDERERS = ("blender", "isaac")


def collect(source, out, gpus, reuse=None, *, renderer="blender"):
    """Render all states offline, or reuse the exact live PT frames and fill gaps."""
    start = time.monotonic()
    check(renderer in RENDERERS, "unknown renderer")
    check(
        gpus and min(gpus) >= 0 and len(set(gpus)) == len(gpus),
        "distinct valid GPUs required",
    )
    check(reuse is None or renderer == "isaac", "only Isaac supports PT shard reuse")
    source = source.resolve(strict=True)
    root = source / "run"
    report = verify(root, source / "replay")
    check(report["task_verified"], "requires verified trajectory")
    cfg = read(root / "session.json")
    scene = Path(cfg["scene"])
    cal = read(scene / "scene/calibration.json")
    n = report["turns"]
    out.mkdir(parents=True)
    raw = trace(root, n)
    save_arrays(out / "measured.npz", **raw)
    write(out / "calibration.json", cal)
    if renderer == "blender":
        plan = cycles.render(out, scene, raw, cal, gpus)
    else:
        points, extra = isaac_points(root, n, raw, out, scene, gpus, reuse)
    rows = []
    for k in range(0, len(raw["t"]), 10):
        dst = out / "rgb" / f"{k // 10:04d}"
        if renderer == "isaac":
            p = points.get(k, extra.get(k))
            frame = measure_frame(raw, k, cal, p)
            dst.mkdir(parents=True)
            for name in CAMERAS:
                shutil.copyfile(p / f"cam_{name}.png", dst / f"cam_{name}.png")
            write(dst / "frame.json", frame)
            origin = "original" if k in points else "supplement"
        else:
            origin = "measured"
        images = {c: sha(dst / f"cam_{c}.png") for c in CAMERAS}
        rows.append(
            dict(
                step=1500 + k,
                index=k // 10,
                origin=origin,
                images=images,
                metadata=sha(dst / "frame.json"),
            )
        )
    record = dict(
        source=str(source),
        renderer=renderer,
        frames=rows,
        physics_hz=250,
        rgb_hz=25,
        seconds=time.monotonic() - start,
    )
    if renderer == "blender":
        record["plan"] = plan
    write(out / "frames.json", record)
    count = check_dense(out, root, n)
    print("VERIFIED", out, renderer, count, flush=True)
    return dict(
        source=str(source),
        renderer=renderer,
        frames=count,
        manifest=sha(out / "frames.json"),
    )


def check_dense(folder, root, n):
    data = read(folder / "frames.json")
    # Older native PT manifests predate the renderer field.
    backend = data.get("renderer", "isaac")
    check(backend in RENDERERS, "unknown renderer")
    if backend == "blender":
        scene = Path(read(root / "session.json")["scene"])
        check(data["plan"] == cycles.scene_plan(scene), "wrong Blender scene")
    raw = trace(root, n)
    with np.load(folder / "measured.npz") as archive:
        check(
            set(archive.files) == set(raw)
            and all(np.array_equal(raw[k], archive[k]) for k in raw),
            "measured trace",
        )
    cal = read(folder / "calibration.json")
    check(
        cal
        == read(Path(read(root / "session.json")["scene"]) / "scene/calibration.json"),
        "calibration",
    )
    originals = {
        read(turn(root, i) / "obs.json")["step"]: turn(root, i) for i in range(n + 1)
    }
    check(
        Path(data["source"]) / "run" == root
        and data["physics_hz"] == 250
        and data["rgb_hz"] == 25
        and len(data["frames"]) * 10 == len(raw["t"]) + 9,
        "dense mapping",
    )
    check(
        {p.name for p in (folder / "rgb").iterdir()}
        == {f"{i:04d}" for i in range(len(data["frames"]))},
        "RGB index coverage",
    )
    for i, item in enumerate(data["frames"]):
        k = 10 * i
        pos = 1500 + k
        p = folder / "rgb" / f"{i:04}"
        frame = read(p / "frame.json")
        check(
            frame["step"] == item["step"] == pos and item["index"] == i, "frame timing"
        )
        if "renderer" in data:
            check(item["metadata"] == sha(p / "frame.json"), "changed frame metadata")
        if backend == "blender":
            cycles.validate_frame(frame)
            expected = "measured"
        else:
            s = frame["settings"]
            check(
                s["/rtx/rendermode"] == "PathTracing"
                and s["/rtx/pathtracing/spp"] == s["/rtx/pathtracing/totalSpp"] == 16
                and s["/rtx/pathtracing/maxBounces"] == 6
                and s["/rtx/pathtracing/clampSpp"] == 0,
                "PT settings",
            )
            expected = "original" if pos in originals else "supplement"
        check(np.asarray(frame["cameras"]).shape == (3, 4, 4), "camera count")
        check(
            abs(
                raw["T_world_base"][k] @ raw["T_base_camera"][k] @ cal["T_cv_gl"]
                - frame["cameras"]
            ).max()
            < 1e-5,
            "camera",
        )
        check(
            item["origin"] == expected
            and set(item["images"]) == set(CAMERAS)
            and {x.name for x in p.glob("*.png")}
            == {"cam_" + c + ".png" for c in CAMERAS},
            "frame source",
        )
        for c in CAMERAS:
            f = "cam_" + c + ".png"
            with Image.open(p / f) as img:
                check(
                    img.size == (640, 480)
                    and img.mode == "RGB"
                    and img.format == "PNG",
                    "RGB",
                )
                img.verify()
            check(
                sha(p / f) == item["images"][c]
                and (
                    backend == "blender"
                    or pos not in originals
                    or sha(originals[pos] / f) == item["images"][c]
                ),
                "stale RGB",
            )
    return len(data["frames"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--gpus", nargs="+", type=int, required=True)
    p.add_argument("--reuse", type=Path)
    p.add_argument("--renderer", choices=RENDERERS, default="blender")
    args = p.parse_args()
    if min(args.gpus) < 0 or len(set(args.gpus)) != len(args.gpus):
        p.error("distinct valid GPUs required")
    collect(
        args.source.resolve(),
        args.out.resolve(),
        args.gpus,
        args.reuse,
        renderer=args.renderer,
    )
