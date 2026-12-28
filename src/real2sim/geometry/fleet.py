"""Sharded, append-only fleet execution for asset releases."""

import os
import subprocess
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from real2sim.motion.io import read, write


def perform(root, phase, host, width, round_id, work, hosts=1):
    def lane(i):
        flag = root / "queue" / str(host) / f"{round_id}-{i}.json"

        def report(scene, stage, d):
            write(
                flag,
                {
                    "time": time.time(),
                    "scene": scene,
                    "stage": stage,
                    "dir": str(d),
                    "round": round_id,
                },
            )

        for row in work[host - 1 :: hosts][i::width]:
            key = row["scene"]
            d = root / round_id / row["id"]
            d.mkdir(parents=True)

            def update(stage, directory, scene=key):
                report(scene, stage, directory)

            write(d / "origin.json", row, exclusive=True)
            update(phase, d)
            start = time.time()
            try:
                with (d / "events.log").open("x") as log:
                    if phase == "seal":
                        from .release import seal

                        seal(root, key, d)
                        rec = read(d / "seal.json")
                    elif phase == "certify":
                        from .certify import certify

                        certify(root, Path(row["trial"]), d)
                        rec = read(d / "receipt.json")
                    elif phase == "stage":
                        from .production import native_job

                        native_job(log, "pack", root, row["scan"], d)
                        rec = read(d / "package.json")
                    elif phase == "build":
                        subprocess.run(
                            [
                                os.environ["SIM_PY"],
                                "-P",
                                "-u",
                                "-c",
                                'from real2sim.geometry.launch import native;import sys;native("collection",*sys.argv[1:])',
                                str(root),
                                key,
                                str(d / "scene"),
                            ],
                            check=True,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                            timeout=1200,
                        )
                        result = read(d / "scene/build.json")
                        rec = {"status": "inspected", "objects": len(result["objects"])}
                    else:
                        from .production import process

                        rec = process(phase, row, d, row.get("gpu", i), log, update)
            except Exception:  # noqa: BLE001 -- persist one failure and complete the shard
                rec = {"status": "error", "traceback": traceback.format_exc()}
            write(
                d / "outcome.json",
                dict(
                    rec,
                    scene=key,
                    host=host,
                    gpu=row.get("gpu", i),
                    elapsed=time.time() - start,
                ),
                exclusive=True,
            )
            print(time.ctime(), host, i, row["id"], rec["status"], flush=True)
        report("-", "finished", root / round_id)

    if (
        not 1 <= host <= hosts
        or not 1 <= width <= 8
        or not round_id.isidentifier()
        or len({x["id"] for x in work}) != len(work)
    ):
        raise ValueError("invalid batch")
    if any(Path(x["id"]).name != x["id"] or x["id"] in ("", ".", "..") for x in work):
        raise ValueError("invalid id")
    with ThreadPoolExecutor(width) as pool:
        list(pool.map(lane, range(width)))


def execute(args):
    root = args.root.resolve()
    if args.phase == "publish":
        from .release import publish

        return publish(root)
    if args.phase == "verify":
        from .release import verify_all

        return print(verify_all(root))
    if args.phase == "prepare":
        from .collection import prepare

        return prepare(args.audit.resolve(), root)
    if args.phase == "start":
        from .pack import start

        return start(root, args.destination)
    jobs = (
        read(args.jobs)
        if args.jobs
        else [{"id": k, "scene": k} for k in sorted(read(root / "input.json"))]
    )
    perform(root, args.phase, args.host, args.width, args.batch, jobs, args.hosts)
