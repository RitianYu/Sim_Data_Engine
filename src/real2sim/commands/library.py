"""Real2Sim library operations."""

import json
from pathlib import Path

from real2sim import engine

from . import devices


def register(sub):
    library = sub.add_parser(
        "library", help="Assets, support packages and static batches"
    ).add_subparsers(dest="action", required=True)
    library.add_parser("verify", help="Fully validate the published Pick library and its proofs")
    production = library.add_parser(
        "production", help="Build and verify full Pick collections"
    )
    production.add_argument(
        "phase",
        choices=[
            "prepare",
            "build",
            "settle",
            "poses",
            "rescan",
            "pick",
            "start",
            "stage",
            "certify",
            "probe",
            "seal",
            "publish",
            "verify",
        ],
    )
    production.add_argument("root", type=Path)
    production.add_argument("--destination", type=Path)
    production.add_argument("--audit", type=Path)
    production.add_argument("--jobs", type=Path)
    production.add_argument("--host", type=int, default=1, help="One-based worker index")
    production.add_argument("--hosts", type=int, default=1, help="Total worker hosts using this same job list")
    production.add_argument("--width", type=int, default=1)
    production.add_argument("--batch", default="build")
    make = library.add_parser(
        "build-support",
        help="Produce or reuse an independent support package without running Isaac",
    )
    make.add_argument("name")
    make.add_argument("--output", required=True, type=Path)
    surfaces = library.add_parser(
        "support-scenes",
        help="Build standalone furniture and verify static native X5 layouts",
    )
    surfaces.add_argument("spec", type=Path)
    surfaces.add_argument("--x5", type=Path, required=True)
    surfaces.add_argument("--output", type=Path, required=True)
    surfaces.add_argument("--gpus", type=devices, default=[1])
    library.add_parser(
        "supports", help="List versioned, locally produced support packages"
    )
    for name in ("verify-supports", "view-supports"):
        item = library.add_parser(name)
        item.add_argument("source", type=Path)
        if name == "view-supports":
            item.add_argument("--port", type=int, default=17877)
    catalog = library.add_parser(
        "assets", help="Browse or verify the offline SimReady cache"
    )
    catalog.add_argument("--category")
    catalog.add_argument(
        "--index", type=Path, help="Recreate the registry from a trusted receipt"
    )
    catalog.add_argument("--gpu", type=int, default=1)


def execute(args):
    if args.action == "verify":
        from real2sim.geometry.release import verify_all
        from real2sim.pick_library import root

        print(json.dumps(verify_all(root())))
        return
    if args.action == "production":
        from real2sim.geometry.fleet import execute

        return execute(args)
    if args.action == "build-support":
        import time

        from real2sim.assets.factory import build, install

        start = time.monotonic()
        out = args.output.resolve()
        out.mkdir(parents=True)
        (out / "work").mkdir()
        record = build(out, args.name)
        path = install(record)
        result = dict(record, path=str(path), wall=time.monotonic() - start)
        engine.write(out / "receipt.json", result)
        print(json.dumps(result))
        return
    if args.action == "supports":
        from real2sim.assets.factory import catalogue

        print(
            json.dumps(
                [
                    {k: r[k] for k in ("id", "revision", "seconds", "status")}
                    for r in catalogue()
                ],
                indent=2,
            )
        )
        return
    if args.action == "support-scenes":
        from real2sim.scenes.support_batch import run

        print(run(args.spec, args.x5, args.output, args.gpus))
        return
    if args.action in ("verify-supports", "view-supports"):
        from real2sim.scenes.support_batch import verify

        print(verify(args.source))
        if args.action == "view-supports":
            from real2sim.viewer.supports import serve

            serve(args.source.resolve(), args.port)
        return
    if args.action == "assets":
        from real2sim.scenes import library

        if args.index:
            library.index(engine.read(args.index), args.gpu)
        print(json.dumps(library.search(args.category), indent=2))
        return
