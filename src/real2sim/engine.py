"""Local file-based workflow. Simulation and rendering run in isolated subprocesses."""

import json
import os
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from .scenes.checks import (
    scene_files,
    TRAJECTORY_FILES,
    visual_files,
    alignment,
    checked_scene,
    digest,
    verify_ready,
)
from .schemas.scene import Scene
from .tasks import plugin

BASE = Path(__file__).resolve().parent
REPO = BASE.parents[1]
OUTPUT = REPO / "exp_output"
ISAAC = BASE / "backends/isaac"


def write(path, data):
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False))
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text())


def status(folder, stage, **fields):
    msg = dict(stage=stage, utc=datetime.now(timezone.utc).isoformat(), **fields)
    write(folder / "status.json", msg)
    with (folder / "history.jsonl").open("a") as f:
        f.write(json.dumps(msg) + "\n")
    print(msg, flush=True)


def create(request, container=None):
    parent = OUTPUT if container is None else container.resolve()
    if parent != OUTPUT and (parent.parent != OUTPUT or not parent.is_dir()):
        raise ValueError("Expected a run directory directly under exp_output")
    folder = parent / (
        "episode"
        if container
        else "episode-"
        + datetime.now().strftime("%Y%m%d-%H%M%S")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    folder.mkdir(parents=True, exist_ok=False)
    print("RUN", folder, flush=True)
    for d in ["scene", "plan", "physics", "work", "rgb"]:
        (folder / d).mkdir()
    write(folder / "request.json", request)
    status(folder, "ingested")
    return folder


def blender(folder, label, *args, gpu=None):
    log = folder / "work" / (label + ".log")
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        not in (
            "PYTHONPATH",
            "LD_LIBRARY_PATH",
            "PYOPENGL_PLATFORM",
            "__EGL_VENDOR_LIBRARY_FILENAMES",
        )
    }
    with log.open("x") as fp:
        subprocess.run(
            [
                env["BLENDER"],
                "-b",
                "--factory-startup",
                "-t",
                "12",
                "--python-exit-code",
                "1",
                *args,
            ],
            env=dict(
                env,
                CUDA_VISIBLE_DEVICES="" if gpu is None else str(gpu),
                CUDA_DEVICE_ORDER="PCI_BUS_ID",
            ),
            stdout=fp,
            stderr=subprocess.STDOUT,
            check=True,
        )


def kit(folder, label, gpu, script, *args):
    work = folder / "work"
    slot = work / label
    if slot.exists():
        raise FileExistsError(slot)
    subprocess.run(
        [
            "/bin/bash",
            ISAAC / "run.sh",
            work,
            label,
            ISAAC / script,
            folder,
            *map(str, args),
        ],
        check=True,
        env=dict(os.environ, GPU=str(gpu)),
    )
    if (slot / "exit").read_text().strip() != "0":
        raise RuntimeError(f"Failed Kit stage {slot}")
    return read(slot / "complete.json")


def model(folder):
    req = read(folder / "request.json")
    recipe = plugin(req["task"], "recipe")
    recipe.resolve(req).save(folder)
    bundle = Scene.load(folder)
    status(folder, "modeling")
    scene = folder / "scene"
    recipe.prepare(bundle, scene)
    blender(
        folder, "model", "--python", BASE / "backends/blender/build.py", "--", scene
    )
    blender(
        folder,
        "export",
        scene / "scene.blend",
        "--python",
        BASE / "backends/blender/export.py",
        "--",
        scene,
        scene,
    )
    write(scene / "alignment.json", alignment(folder, recipe.BOUNDS_TOLERANCE_M))
    write(folder / "work/visual.json", digest(folder, visual_files(bundle)))
    status(folder, "visual_ready")


def validate_scene(folder, gpu):
    from .scenes.settle import evaluate
    from .schemas.scene import check

    bundle = checked_scene(folder)
    receipt = folder / "work/scene.json"
    scene = folder / "scene"
    if receipt.exists():
        verify_ready(folder, bundle)
        return
    status(folder, "settling", gpu=gpu)
    kit(folder, "settle", gpu, "simulate.py", "--static")
    report = evaluate(folder, bundle)
    write(scene / "settle/validation.json", report)
    check(report["passed"], "Unstable scene. See scene/settle/validation.json")
    checked_scene(folder)
    (scene / "candidate.usdc").rename(scene / "ready.usdc")
    write(receipt, digest(folder, scene_files(bundle)))
    status(folder, "scene_ready")


def simulate(folder, gpu):
    from .measure import analyze

    bundle = checked_scene(folder)
    recipe = plugin(bundle.spec["task"], "recipe")
    status(folder, "planning")
    recipe.commands(bundle, folder / "scene", folder / "plan")
    status(folder, "simulating", gpu=gpu)
    kit(folder, "simulate", gpu, "simulate.py")
    status(folder, "validating_physics")
    analyze(folder)
    checked_scene(folder)
    write(folder / "work/trajectory.json", digest(folder, TRAJECTORY_FILES))
    status(folder, "trajectory_ready")


def ranges(count, workers):
    if count < 1 or not 1 <= workers <= count:
        raise ValueError("Invalid shard size")
    return [(i * count // workers, (i + 1) * count // workers) for i in range(workers)]


def render(folder, gpus):
    import numpy as np

    cfg = read(folder / "scene/calibration.json")
    for name in cfg["camera_order"]:
        (folder / "rgb" / name).mkdir(exist_ok=True)
    with np.load(folder / "physics/trajectory_25hz.npz") as a:
        count = len(a["t"])
    jobs = []
    for gpu, (start, end) in zip(gpus, ranges(count, len(gpus)), strict=True):
        jobs.append(
            dict(
                gpu=gpu,
                begin=start,
                end=end,
                label=f"pt-{start:04d}-{end:04d}-{uuid.uuid4().hex[:6]}",
            )
        )
    status(folder, "rendering", jobs=jobs)

    def worker(item):
        kit(folder, item["label"], item["gpu"], "render.py", item["begin"], item["end"])

    with ThreadPoolExecutor(len(jobs)) as pool:
        list(pool.map(worker, jobs))
    collect_render(folder, jobs, count)


def collect_render(folder, jobs, count):
    """Join completed work slots from this trajectory, including any retried range."""
    if (folder / "manifest.json").exists() or (folder / "render.json").exists():
        raise FileExistsError("Cannot replace an existing render index")
    checked_scene(folder, trajectory=True)
    results = []
    next_frame = 0
    for job in jobs:
        label = job["label"]
        if Path(label).name != label or not label.startswith("pt-"):
            raise ValueError("Invalid render slot")
        slot = folder / "work" / label
        if (slot / "exit").read_text().strip() != "0":
            raise ValueError(f"Unsuccessful render slot {label}")
        result = read(slot / "complete.json")
        if (
            job["begin"] != next_frame
            or job["end"] <= next_frame
            or [r["index"] for r in result["frames"]]
            != list(range(next_frame, job["end"]))
        ):
            raise ValueError("Incomplete or overlapping frame range")
        next_frame = job["end"]
        results.append(result)
    if next_frame != count:
        raise ValueError("Render does not cover the trajectory")
    write(folder / "render.json", dict(jobs=jobs, results=results))
    status(folder, "rendered", jobs=jobs)


def advance(folder, gpus, through, *, resume, preview_quality=None):
    from .dataset import release, states

    if (folder / "manifest.json").exists():
        raise FileExistsError("Episode already published")
    recipe = plugin(read(folder / "request.json")["task"], "recipe")
    if through not in recipe.ENDPOINTS:
        raise NotImplementedError(
            f"This task supports {recipe.ENDPOINTS}. Requested {through}"
        )
    if not resume:
        model(folder)
    else:
        checked_scene(folder)
    if through == "visual":
        if preview_quality:
            from .visual import preview

            preview(folder, gpus[0], preview_quality)
        return
    validate_scene(folder, gpus[0])
    if through == "scene":
        return
    if not (folder / "work/trajectory.json").is_file():
        if (folder / "work/simulate").exists():
            raise ValueError(
                "Unverified physics attempt. Preserve it and start a fresh episode."
            )
        simulate(folder, gpus[0])
    checked_scene(folder, trajectory=True)
    states(folder)
    if through == "trajectory":
        return
    if not (folder / "render.json").exists():
        render(folder, gpus)
    release(folder)
    status(folder, "published")
