"""Commands for new agent sessions and unattended resumption."""

import json
from pathlib import Path

from . import tools


def register(sub):
    root = sub.add_parser("agent", help="Start here for new Real2Sim requests")
    cmd = root.add_subparsers(dest="operation", required=True)
    cmd.add_parser("tools")
    aug = cmd.add_parser("augment", help="Sample Pick fixtures, optionally build on distinct GPUs")
    aug.add_argument("base")
    aug.add_argument("--count", type=int, required=True)
    aug.add_argument("--seed", type=int, required=True)
    aug.add_argument("--output", type=Path, required=True)
    aug.add_argument("--relations", type=Path)
    aug.add_argument("--disks", type=Path)
    aug.add_argument("--gpus", nargs="+", type=int)
    occ = cmd.add_parser("occlusion", help="Report inter-object occlusion in the settled head view")
    occ.add_argument("runs", nargs="+", type=Path)
    search = cmd.add_parser("asset-search", help="Search online models, PBR maps and verified inventory")
    search.add_argument("needs", type=Path)
    search.add_argument("--output", type=Path, required=True)
    fetch = cmd.add_parser("asset-fetch", help="Acquire selected packages and seal a sourcing receipt")
    fetch.add_argument("directory", type=Path)
    fetch.add_argument("--output", type=Path, required=True)
    fetch.add_argument("--resolution", choices=("1k", "2k", "4k"), default="2k")
    register = cmd.add_parser("asset-register", help="Index packages from an accepted baseline for reuse")
    register.add_argument("source", type=Path)
    cmd.add_parser(
        "brief", help="Print the reference-led scene author and critic prompts"
    )
    cmd.add_parser("doctor", help="Check local software and verified asset bindings")
    cmd.add_parser("scenes", help="List verified library scenes")
    form = cmd.add_parser(
        "critique-form", help="Blank review of all requested scene views"
    )
    form.add_argument("source", type=Path)
    publish = cmd.add_parser(
        "publish", help="Export a signed sunroom variant outside the managed Pick library"
    )
    publish.add_argument("source", type=Path)
    publish.add_argument("--name", required=True)
    publish.add_argument("--output", type=Path, required=True)
    report = cmd.add_parser(
        "report", help="Create a portable page from accepted scenes"
    )
    report.add_argument(
        "--previous",
        type=Path,
        nargs="+",
        help="Optional matching rejected runs in the same order",
    )
    report.add_argument("runs", type=Path, nargs="+")
    report.add_argument("--output", type=Path, required=True)
    route = cmd.add_parser("route")
    route.add_argument("--planner", choices=["curobo", "gpt"])
    route.add_argument("mode", choices=["create", "adapt", "batch"])
    route.add_argument("through", choices=["visual", "scene", "trajectory", "dataset"])
    for op in ["plan", "build", "status", "review", "verify"]:
        p = cmd.add_parser(op)
        p.add_argument("source", type=Path)
        if op == "build":
            p.add_argument("--output", type=Path, required=True)
            group = p.add_mutually_exclusive_group()
            group.add_argument("--gpu", type=int)
            group.add_argument("--gpus", type=int, nargs="+")
        if op == "verify":
            p.add_argument(
                "--baseline",
                action="store_true",
                help="Require the photographed-reference and sensor close-up checks for a base scene",
            )
        if op == "review":
            p.add_argument("--decision", choices=["accept", "reject"], required=True)
            p.add_argument("--note", required=True)
            p.add_argument("--critique", type=Path)


def execute(a):
    from . import workflow as w

    op = a.operation
    if op == "brief":
        from .realism import brief

        print(brief())
        return
    if op == "augment":
        from .augmentation import run

        result = run(a.base, a.output, a.count, a.seed, a.relations, a.gpus, a.disks)
    elif op == "occlusion":
        from real2sim.geometry.launch import native

        for p in a.runs:
            w.verify(p.resolve(strict=True))
        native("occlusion", *(p.resolve() for p in a.runs))
        return
    elif op == "asset-search":
        from .sourcing import search

        result = search(a.needs, a.output.resolve())
    elif op == "asset-fetch":
        from .sourcing import acquire

        result = acquire(a.directory.resolve(), a.output.resolve(), a.resolution)
    elif op == "asset-register":
        from .sourcing import register

        result = register(a.source.resolve(strict=True))
    elif op == "critique-form":
        from .realism import form

        result = form(a.source)
    elif op == "publish":
        from . import library

        result = library.publish(a.source, a.name, a.output)
    elif op in ("doctor", "scenes"):
        from . import library

        result = library.doctor() if op == "doctor" else library.inventory()
    elif op == "report":
        from .report import export

        result = export(a.runs, a.output, a.previous)
    elif op == "tools":
        result = tools.catalog()
    elif op == "route":
        result = tools.route(a.mode, a.through, a.planner)
    else:
        if op == "verify" and str(a.source).startswith("library:"):
            from .library import scene
            p = scene(str(a.source), Path.cwd())
        else:
            p = a.source.resolve(strict=True)
        if op in ("plan", "build") and w.read(p).get("through") == "trajectory":
            from . import trajectory

            result = (
                trajectory.resolve(p)
                if op == "plan"
                else trajectory.build(p, a.output.resolve(), a.gpus)
            )
        elif op == "plan":
            result = w.resolve(p)
        elif op == "build":
            if a.gpus:
                raise ValueError("scene build requires --gpu")
            result = w.build(p, a.output.resolve(), 1 if a.gpu is None else a.gpu)
        elif op == "review":
            result = w.review(p, a.decision, a.note, a.critique)
        elif op == "verify":
            if (p / "trajectory.json").exists():
                if a.baseline:
                    raise ValueError("--baseline requires a scene directory")
                from . import trajectory

                result = trajectory.verify(p)
            else:
                result = w.verify(p, require_baseline=a.baseline)
        elif op == "status":
            if not (p / "status.json").is_file():
                raise SystemExit(
                    "Expected an agent run containing status.json. List reusable scenes with agent scenes."
                )
            result = w.read(p / "status.json")
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
