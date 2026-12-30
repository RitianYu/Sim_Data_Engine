"""Commands for new agent sessions and unattended resumption."""

import json
from pathlib import Path

from . import tools


def register(sub):
    root = sub.add_parser("agent", help="Start here for new Real2Sim requests")
    cmd = root.add_subparsers(dest="operation", required=True)
    from . import demonstration

    demonstration.register(cmd)
    cmd.add_parser("tools")
    aug = cmd.add_parser(
        "augment", help="Sample Pick fixtures, optionally build on distinct GPUs"
    )
    aug.add_argument("base")
    aug.add_argument("--count", type=int, required=True)
    aug.add_argument("--seed", type=int, required=True)
    aug.add_argument("--output", type=Path, required=True)
    aug.add_argument("--relations", type=Path)
    aug.add_argument("--disks", type=Path)
    aug.add_argument("--gpus", nargs="+", type=int)
    occ = cmd.add_parser(
        "occlusion", help="Report inter-object occlusion in the settled head view"
    )
    occ.add_argument("runs", nargs="+", type=Path)
    search = cmd.add_parser(
        "asset-search", help="Search online models, PBR maps and verified inventory"
    )
    search.add_argument("needs", type=Path)
    search.add_argument("--output", type=Path, required=True)
    fetch = cmd.add_parser(
        "asset-fetch", help="Acquire selected packages and seal a sourcing receipt"
    )
    fetch.add_argument("directory", type=Path)
    fetch.add_argument("--output", type=Path, required=True)
    fetch.add_argument("--resolution", choices=("1k", "2k", "4k"), default="2k")
    register = cmd.add_parser(
        "asset-register", help="Index packages from an accepted baseline for reuse"
    )
    register.add_argument("source", type=Path)
    brief = cmd.add_parser(
        "brief", help="Get authoring rules or prepare a reference-backed visual study"
    )
    brief.add_argument("--request", type=Path)
    brief.add_argument("--catalog", type=Path)
    brief.add_argument("--output", type=Path)
    render = cmd.add_parser(
        "render",
        help="Render a versioned draft or frozen master for independent review",
    )
    render.add_argument("packet", type=Path)
    render.add_argument("blend", type=Path)
    render.add_argument("--author", type=Path, required=True)
    render.add_argument("--design", type=Path)
    render.add_argument("--output", type=Path, required=True)
    devices = render.add_mutually_exclusive_group()
    devices.add_argument("--gpu", type=int)
    devices.add_argument("--gpus", type=int, nargs="+", help="Render with multiple CUDA devices")
    revision = render.add_mutually_exclusive_group(required=True)
    revision.add_argument("--draft", action="store_true")
    revision.add_argument("--previous", type=Path)
    rigs = cmd.add_parser(
        "rigs", help="Derive one or more measured X5 sites from a reviewed master"
    )
    rigs.add_argument("master", type=Path)
    rigs.add_argument("sites", type=Path)
    rigs.add_argument("--output", type=Path, required=True)
    rigs.add_argument("--paper", type=Path)
    cmd.add_parser("doctor", help="Check local software and verified asset bindings")
    cmd.add_parser("scenes", help="List verified library scenes")
    form = cmd.add_parser(
        "critique-form", help="Blank review of all requested scene views"
    )
    form.add_argument("source", type=Path)
    publish = cmd.add_parser(
        "publish",
        help="Export a signed sunroom variant outside the managed Pick library",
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
    from real2sim.labels.dense import RENDERERS

    film = cmd.add_parser(
        "render-trajectory",
        help="Render the selected verified trajectories into a fresh directory",
    )
    film.add_argument("source", type=Path)
    film.add_argument("--output", type=Path, required=True)
    film.add_argument("--gpus", type=int, nargs="+", required=True)
    film.add_argument("--renderer", choices=RENDERERS, default="blender")
    videos = cmd.add_parser(
        "trajectory-videos",
        help="Export verified RGB episodes to three MP4s and a synchronized preview",
    )
    videos.add_argument("source", type=Path)
    videos.add_argument("--output", type=Path, required=True)
    route = cmd.add_parser("route")
    route.add_argument("--input-mode", choices=["prompt", "demonstration"], default="prompt")
    route.add_argument("--reference", choices=["text", "photos", "posed"])
    route.add_argument("--planner", choices=["curobo", "gpt"])
    route.add_argument("--simulator", choices=["isaac", "habitat"], default="isaac")
    route.add_argument("mode", choices=["create", "adapt", "batch"])
    route.add_argument("through", choices=["visual", "scene", "trajectory", "dataset"])
    for op in ["plan", "build", "status", "review", "verify"]:
        p = cmd.add_parser(op)
        p.add_argument("source", type=Path)
        if op == "build":
            p.add_argument("--output", type=Path, required=True)
            p.add_argument(
                "--renderer",
                choices=RENDERERS,
                help="Final trajectory RGB only (default: blender)",
            )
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
    if op in ("demo", "demo-solve", "demo-render", "demo-fit", "demo-report"):
        from . import demonstration

        print(json.dumps(demonstration.execute(a), ensure_ascii=False, indent=2))
        return
    if op == "brief":
        from .realism import brief

        if a.request or a.output or a.catalog:
            from . import study

            if not a.request or not a.output:
                raise ValueError("Supply --request and --output")
            print(
                study.prepare(
                    a.request.resolve(),
                    a.output.resolve(),
                    a.catalog.resolve() if a.catalog else None,
                )
            )
        else:
            print(brief())
        return
    if op == "render":
        from . import study

        if a.gpus:
            if min(a.gpus) < 0 or len(set(a.gpus)) != len(a.gpus):
                raise ValueError("Choose distinct, non-negative GPU indices")
            a.gpu = ",".join(map(str, a.gpus))
        print(
            study.build(
                a.packet.resolve(),
                a.blend.resolve(),
                a.author.resolve(),
                (a.design or a.packet / "design.json").resolve(),
                a.output.resolve(),
                a.gpu,
                a.previous.resolve() if a.previous else None,
                a.draft,
            )
        )
        return
    if op == "rigs":
        from . import study

        print(
            study.derive(
                a.master.resolve(), a.sites.resolve(), a.output.resolve(), a.paper
            )
        )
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
        from .visual import form

        result = form(a.source.resolve(strict=True))
    elif op == "publish":
        from . import library

        result = library.publish(a.source, a.name, a.output)
    elif op in ("doctor", "scenes"):
        from . import library

        result = library.doctor() if op == "doctor" else library.inventory()
    elif op == "report":
        from .report import export

        result = export(a.runs, a.output, a.previous)
    elif op == "trajectory-videos":
        from . import film

        result = film.videos(a.source.resolve(strict=True), a.output.resolve())
    elif op == "render-trajectory":
        from . import film

        result = film.render(
            a.source.resolve(strict=True), a.output.resolve(), a.gpus, a.renderer
        )
    elif op == "tools":
        result = tools.catalog()
    elif op == "route":
        result = tools.route(
            a.mode, a.through, a.planner, a.reference,
            input_mode=a.input_mode, simulator=a.simulator,
        )
    else:
        if op == "verify" and str(a.source).startswith("library:"):
            from .library import scene

            p = scene(str(a.source), Path.cwd())
        else:
            p = a.source.resolve(strict=True)
        from . import visual

        if op in ("review", "verify") and (
            visual.master(p) or visual.movie(p) or visual.navigation(p)
        ):
            if op == "review":
                result = visual.sign(p, a.decision, a.note, a.critique)
            else:
                if a.baseline:
                    raise ValueError("A visual assessment cannot certify an X5 scene")
                result = visual.verify(p)
        elif op in ("plan", "build") and w.read(p).get("through") == "trajectory":
            from . import trajectory

            if op == "plan":
                result = trajectory.resolve(p)
            else:
                result = trajectory.build(
                    p, a.output.resolve(), a.gpus, renderer=a.renderer or "blender"
                )
        elif op == "plan":
            result = w.resolve(p)
        elif op == "build":
            if a.gpus or a.renderer:
                raise ValueError(
                    "scene build requires --gpu and no trajectory renderer"
                )
            result = w.build(p, a.output.resolve(), 1 if a.gpu is None else a.gpu)
        elif op == "review":
            result = w.review(p, a.decision, a.note, a.critique)
        elif op == "verify":
            if (
                (p / "render.json").exists()
                and (p / "status.json").exists()
                and w.read(p / "status.json").get("stage") == "rendered"
            ):
                if a.baseline:
                    raise ValueError("--baseline requires a scene directory")
                from . import film

                result = film.verify(p)
            elif (p / "demo.json").is_file():
                if a.baseline:
                    raise ValueError("A demonstration reconstruction is not a baseline")
                from . import demonstration

                result = demonstration.verify(p)
            elif (p / "trajectory.json").exists():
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
            result = visual.review_status(p, w.read(p / "status.json"))
            if result["stage"] == "trajectory" and result.get("renderer"):
                rgb = p / "rgb/status.json"
                result["rgb"] = w.read(rgb) if rgb.is_file() else {"stage": "missing"}
    if result is not None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
