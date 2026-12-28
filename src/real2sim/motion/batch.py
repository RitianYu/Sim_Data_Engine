"""Independent cuRobo plans from a single frozen scene, followed by fresh PhysX replay."""

import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from real2sim.grasp.paths import recipe

from .io import read, write


def attempt(folder, scene, index, pair, limit, operation=None):
    root = folder / f"v{index:02d}"
    root.mkdir()
    run = root / "run"
    replay = root / "replay"
    launcher = Path(__file__).resolve().parents[3] / "r2s.sh"
    started = time.monotonic()
    record = {
        "variant": index,
        "recipe": recipe(index),
        "gpus": pair,
        "started": time.time(),
        "seconds": {},
        "verified": False,
    }
    try:
        for stage, args in [
            (
                "run",
                [
                    scene,
                    "--planner",
                    "curobo",
                    "--variant",
                    index,
                    "--output",
                    run,
                    "--limit",
                    limit,
                    "--gpus",
                    *pair,
                    *(["--operation", operation] if operation else []),
                ],
            ),
            ("replay", [run, "--output", replay, "--gpu", pair[0]]),
            ("verify", [run, "--replay", replay]),
        ]:
            record["stage"] = stage
            write(root / "status.json", record)
            now = time.monotonic()
            command = [str(launcher), "motion", stage, *map(str, args)]
            with (root / f"{stage}.log").open("x") as log:
                result = subprocess.run(
                    command, stdout=log, stderr=subprocess.STDOUT, check=False
                )
            record["seconds"][stage] = time.monotonic() - now
            result.check_returncode()
        report = read(replay / "task_report.json")
        record.update(stage="complete", verified=report["task_verified"])
        if not record["verified"]:
            record["failure"] = {
                k: [s for s, v in report[k]["gates"].items() if not v]
                for k in ("online", "replay")
            }
            record["failure"]["reproduced"] = report["reproduced"]
    except (subprocess.SubprocessError, OSError, ValueError, KeyError) as exc:
        record["error"] = str(exc)
    record.update(wall_s=time.monotonic() - started, finished=time.time())
    write(root / "status.json", record)
    print(root.name, record, flush=True)
    return record


def validate(indices, gpus):
    if not indices or len(set(indices)) != len(indices):
        raise ValueError("require distinct candidate indices")
    for i in indices:
        recipe(i)
    if not gpus or len(gpus) % 2 or min(gpus) < 0 or len(set(gpus)) != len(gpus):
        raise ValueError("supply distinct physics/render GPU pairs")


def generate(scene, folder, indices, gpus, limit, operation=None):
    validate(indices, gpus)
    if not 1 <= limit <= 50:
        raise ValueError("turn limit")
    scene = scene.resolve()
    folder = folder.resolve()
    release = read(scene / "release.json")
    folder.mkdir(parents=True)
    meta = {
        "scene": str(scene),
        "release": release,
        "indices": indices,
        "gpus": gpus,
        "limit": limit,
        "started": time.time(),
    }
    if operation is not None:
        from real2sim.grasp.planning import operation as bind

        meta["operation"] = bind(scene, read(operation))
        operation = folder / "operation.json"
        write(operation, meta["operation"], exclusive=True)
    write(folder / "request.json", meta)
    start = time.monotonic()
    pairs = list(zip(gpus[::2], gpus[1::2], strict=True))

    def lane(j):
        return [
            attempt(folder, scene, i, pairs[j], limit, operation)
            for i in indices[j :: len(pairs)]
        ]

    with ThreadPoolExecutor(max_workers=len(pairs)) as pool:
        records = [v for group in pool.map(lane, range(len(pairs))) for v in group]
    meta.update(
        wall_s=time.monotonic() - start,
        finished=time.time(),
        verified=sum(r["verified"] for r in records),
    )
    write(folder / "batch.json", meta)
    if any("error" in r for r in records):
        raise RuntimeError("candidate execution failed, inspect status.json")
