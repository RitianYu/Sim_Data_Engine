"""Deterministic read-only inputs. Persist per-scene records even on a partial run."""

import csv
import hashlib
import os
import re
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from importlib.metadata import version
from pathlib import Path

from real2sim.motion.io import read, write
from real2sim.pick_library import resolve_library
from real2sim.pick_library import root as library_root


def cohort(rows):
    """The source catalog is the contract for a complete release."""
    if not rows or any(not any(row["expected"].values()) for row in rows.values()):
        raise ValueError("each published Pick scene requires a target")
    return {
        "scenes": len(rows),
        "objects": sum(len(row["expected"]) for row in rows.values()),
        "targets": sum(sum(row["expected"].values()) for row in rows.values()),
    }


def validate_inputs(source, rows):
    from real2sim.pick_library import COLLECTION

    expected = catalog(source, [COLLECTION], [])
    if set(expected) != set(rows) or any(
        rows[key].get(field) != value
        for key, item in expected.items()
        for field, value in item.items()
    ):
        raise ValueError("incomplete or stale production inputs")
    return cohort(expected)


def catalog(root, keys, subset):
    root = resolve_library(root)
    selected = {}
    for key in keys:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
            raise ValueError("invalid collection key")
        folder = root / "collections" / key
        header = read(folder / "catalog.json")
        if (
            header["collection"] != key
            or header["through"] != "scene"
            or header["base_policy"] != "frozen"
        ):
            raise ValueError("expected a frozen scene collection")

        def table(name, folder=folder, header=header):
            path = folder / name
            if (
                hashlib.sha256(path.read_bytes()).hexdigest()
                != header["file_sha256"][name]
            ):
                raise ValueError("changed catalog: " + name)
            with path.open(encoding="utf-8-sig") as f:
                return list(csv.DictReader(f, delimiter="\t"))

        rows = table("scenes.tsv")
        props = table("objects.tsv")
        if len(rows) != header["scene_count"] or len(props) != header["objects"]:
            raise ValueError("inconsistent catalog totals")
        if sum(int(q["eligible_count"]) for q in rows) != header["static_candidates"]:
            raise ValueError("inconsistent candidate counts")
        if len({r["id"] for r in rows}) != len(rows) or len(
            {r["library_id"] for r in rows}
        ) != len(rows):
            raise ValueError("duplicate scene")
        names = {r["id"] for r in rows}
        if len({(o["scene"], o["object_id"]) for o in props}) != len(props) or any(
            o["scene"] not in names or o["static_candidate"] not in ("True", "False")
            for o in props
        ):
            raise ValueError("invalid catalog instances")
        if "verified_targets" in header and (
            header["verified_targets"] != header["static_candidates"]
            or any(
                (o["status"], o["arm"])
                not in (
                    (("pick_verified", "left"), ("pick_verified", "right"))
                    if o["static_candidate"] == "True"
                    else (("static_only", ""),)
                )
                for o in props
            )
        ):
            raise ValueError("unverified Pick index")
        for row in rows:
            k = row["id"]
            if subset and k not in subset:
                continue
            if not re.fullmatch(r"S\d+", k) or k in selected:
                raise ValueError("duplicate or invalid scene ID: " + k)
            directory = root / "scenes" / row["library_id"].removeprefix("library:")
            if directory.resolve(
                strict=True
            ).parent != root / "scenes" or directory / "scene/ready.usdc" != Path(
                row["ready_usdc"]
            ):
                raise ValueError("catalog path mismatch")
            objects = {
                o["object_id"]: o["static_candidate"] == "True"
                for o in props
                if o["scene"] == k
            }
            if len(objects) != int(row["object_count"]) or sum(objects.values()) != int(
                row["eligible_count"]
            ):
                raise ValueError("catalog instance mismatch")
            selected[k] = {
                "id": k,
                "collection": key,
                "title": row["title"],
                "source": str(directory),
                "expected": objects,
            }
    if not selected or set(subset) - set(selected):
        raise ValueError("missing scenes " + str(set(subset) - set(selected)))
    return selected


def source_state(src):
    files = [
        src / x
        for x in (
            "release.json",
            "scene_spec.json",
            "pick_inventory.json",
            "scene/ready.usdc",
            "scene/settle/raw.npz",
            "scene/bodies.json",
            "scene/assets.json",
            "scene/physics_spec.json",
        )
    ]
    files.extend(sorted((src / "world").glob("*.usdc")))
    return {
        str(p.relative_to(src)): [s.st_size, s.st_mtime_ns]
        for p in files
        for s in [p.stat()]
    }


def inspect(row):
    from .scene import run_scene

    src = Path(row["source"])
    before = source_state(src)
    result = run_scene(src)
    if source_state(src) != before:
        raise ValueError("source changed during scan")
    if {k: v["eligible"] for k, v in result["objects"].items()} != row["expected"]:
        raise ValueError("inventory changed")
    return dict(**row, **result, inputs=before)


def main(output, jobs, keys, subset):
    root = library_root()
    if (
        jobs < 1
        or jobs > 32
        or output.resolve().is_relative_to(
            Path(os.environ["REAL2SIM_ASSETS"]).resolve()
        )
        or output.resolve().is_relative_to(root)
    ):
        raise ValueError(
            "use a new output directory outside the asset library and 1..32 jobs"
        )
    inputs = catalog(root, keys, subset)
    output.mkdir(parents=True, exist_ok=False)
    start = time.time()
    from pxr import Usd

    meta = {
        "schema": 1,
        "host": os.uname().nodename,
        "python": sys.executable,
        "usd": Usd.GetVersion(),
        "packages": {
            k: version(k)
            for k in ("numpy", "scipy", "trimesh", "embreex", "hpp-fcl", "shapely")
        },
        "start": start,
        "jobs": jobs,
        "collections": keys,
        "scenes": list(inputs),
        "objects": sum(len(r["expected"]) for r in inputs.values()),
    }
    write(output / "scan.json", meta)
    failures = {}
    print("START", meta["host"], len(inputs), meta["objects"], flush=True)
    # Spawn before any USD or Embree stage has been opened in the parent.
    import multiprocessing

    with ProcessPoolExecutor(
        jobs, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        tasks = {pool.submit(inspect, r): k for k, r in inputs.items()}
        for n, task in enumerate(as_completed(tasks), 1):
            k = tasks[task]
            try:
                result = task.result()
                write(output / "records" / (k + ".json"), result, exclusive=True)
                print(n, k, len(result["objects"]), result["seconds"], flush=True)
            except Exception:  # noqa: BLE001 - isolate a broken scene and report its traceback
                failures[k] = traceback.format_exc()
                write(
                    output / "failed" / (k + ".json"), {"id": k, "reason": failures[k]}
                )
                print("ERROR", k, failures[k][-240:], flush=True)
            write(
                output / "progress.json",
                {
                    "updated": time.time(),
                    "processed": n,
                    "total": len(tasks),
                    "failed": list(failures),
                },
            )
    write(
        output / "status.json",
        {
            "complete": not failures,
            "failures": list(failures),
            "elapsed_s": round(time.time() - start, 2),
        },
    )
    if failures:
        raise RuntimeError(f"geometry scan incomplete: {list(failures)}")
    print("COMPLETE", len(inputs), round(time.time() - start, 1), flush=True)


if __name__ == "__main__":
    split = sys.argv.index("--")
    main(Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:split], sys.argv[split + 1 :])
