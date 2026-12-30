"""Fan out a signed Pick fixture into separately auditable scene requests."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from real2sim.engine import OUTPUT, read, write
from real2sim.scenes.sampling import sample
from real2sim.schemas.scene import check

from . import library, workflow


def plans(parent, count, seed, schedule, disks=None):
    check(count > 0 and seed >= 0, "Positive count and nonnegative seed required")
    if schedule is None:
        schedule = [{} for _ in range(count)]
    check(
        isinstance(schedule, list)
        and len(schedule) == count
        and all(isinstance(s, dict) for s in schedule),
        "Expected one relation map per variant",
    )
    seen = set()
    for i, relations in enumerate(schedule):
        for n in range(50):
            try:
                job = sample(parent, i, seed + i * 50 + n, relations, disks)
                signature = json.dumps(job["poses"], sort_keys=True)
                check(signature not in seen, "Duplicate layout")
                seen.add(signature)
                break
            except ValueError:
                if n == 49:
                    raise
        yield job


def run(base, output, count, seed, relations, gpus, disks=None):
    output = output.resolve()
    check(base.startswith("library:"), "Use library:ID")
    check(
        OUTPUT in output.parents and not output.exists(),
        "Use a new exp_output directory",
    )
    parent = library.scene(base, Path.cwd())
    workflow.verify(parent, require_baseline=True)
    if gpus is not None:
        check(
            gpus and len(gpus) == len(set(gpus)) and min(gpus) >= 0,
            "Expected distinct GPU IDs",
        )
    schedule = read(relations) if relations is not None else None
    output.mkdir(parents=True)
    jobs = []
    for index, req in enumerate(
        plans(parent, count, seed, schedule, read(disks) if disks else None)
    ):
        folder = output / f"v{index:03}"
        folder.mkdir()
        req.setdefault("artist", "real2sim.scenes.variation")
        path = folder / "intent.json"
        write(path, req)
        workflow.resolve(path)
        jobs.append(path)
    report = {
        "base": base,
        "seed": seed,
        "count": count,
        "requests": [str(x.relative_to(output)) for x in jobs],
    }
    write(output / "plan.json", report)
    if gpus is None:
        return report

    def worker(gpu, paths):
        for path in paths:
            folder = path.parent
            try:
                workflow.build(path, folder / "scene_run", gpu)
                row = {
                    "gpu": gpu,
                    "stage": read(folder / "scene_run/status.json")["stage"],
                }
            except Exception as exc:  # noqa: BLE001 - preserve a failure record for each queued scene
                row = {"gpu": gpu, "stage": "error", "reason": str(exc)}
            write(folder / "result.json", row)
            print(folder.name, row, flush=True)

    with ThreadPoolExecutor(max_workers=len(gpus)) as pool:
        for task in [
            pool.submit(worker, gpu, jobs[j :: len(gpus)]) for j, gpu in enumerate(gpus)
        ]:
            task.result()
    results = {p.parent.name: read(p.parent / "result.json") for p in jobs}
    write(output / "results.json", results)
    check(
        all(x["stage"] == "review_required" for x in results.values()),
        "Some builds failed. See results.json",
    )
    return results
