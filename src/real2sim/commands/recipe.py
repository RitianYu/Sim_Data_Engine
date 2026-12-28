"""Real2Sim recipe operations."""

import json
from pathlib import Path

from real2sim import engine
from . import devices
from real2sim.inputs.request import load_request


def register(sub):
    recipe = sub.add_parser(
        "recipe", help="Explicit tabletop recipes and their viewers"
    ).add_subparsers(dest="action", required=True)
    registry = recipe.add_parser("scenes", help="Register or list pinned parent scenes")
    registry.add_argument("--register", type=Path)
    for action in (
        "inspect",
        "run",
        "resume",
        "verify",
        "view",
        "review",
        "scene-images",
    ):
        cmd = recipe.add_parser(action)
        cmd.add_argument("source", type=Path)
        if action in ("run", "resume"):
            cmd.add_argument(
                "--preview",
                choices=["draft", "final"],
                help="Blender Cycles inspection of visual assets",
            )
            cmd.add_argument("--gpus", type=devices, default=[1])
            cmd.add_argument(
                "--through",
                choices=["visual", "scene", "trajectory", "dataset"],
                default="dataset",
            )
        if action == "scene-images":
            cmd.add_argument(
                "--views",
                type=Path,
                required=True,
                help="Accepted Blender episode for calibrated design cameras",
            )
            cmd.add_argument("--gpu", type=int, default=1)
            cmd.add_argument("--tag", default="static-pt")
        if action == "verify":
            cmd.add_argument(
                "--scene",
                action="store_true",
                help="Verify a standalone simulation scene",
            )
        if action == "run":
            cmd.add_argument(
                "--reproduce-table-mount",
                action="store_true",
                help="Explicitly reproduce an older tabletop-mounted recipe. Use agent build for new scenes.",
            )
            cmd.add_argument(
                "--inside",
                type=Path,
                help="Create a fresh episode under the selected experiment",
            )
        if action == "review":
            cmd.add_argument("--decision", choices=("accept", "revise"), required=True)
            cmd.add_argument("--notes", required=True)
        if action in ("view", "verify"):
            cmd.add_argument(
                "--visual",
                action="store_true",
                help="Inspect a reviewed Blender design without requiring a dataset",
            )
        if action == "view":
            cmd.add_argument(
                "--scene",
                action="store_true",
                help="Compare matched static Isaac renders",
            )
            cmd.add_argument("--left-slot", default="static-pt")
            cmd.add_argument("--right-slot", default="static-pt")
            cmd.add_argument(
                "--compare",
                type=Path,
                help="Prior revision or matched text control for a reference variant",
            )
            cmd.add_argument("--port", type=int, default=17867)


def execute(args):
    p = args.parser
    if args.action == "scenes":
        from real2sim.scenes.catalog import INDEX, register

        rows = (
            [register(args.register)]
            if args.register
            else [engine.read(p) for p in sorted(INDEX.glob("*.json"))]
        )
        print(
            json.dumps(
                [
                    {
                        k: v
                        for k, v in r.items()
                        if k in ("id", "task", "source", "episode")
                    }
                    for r in rows
                ],
                indent=2,
            )
        )
        return
    if args.action == "inspect":
        print(json.dumps(load_request(args.source), ensure_ascii=False, indent=2))
        return
    if getattr(args, "preview", None) and args.through != "visual":
        p.error("--preview requires --through visual")
    if args.action == "run":
        if not args.reproduce_table_mount:
            p.error(
                "New scenes use an independent adjustable stand. Use ./r2s.sh agent build or explicitly select --reproduce-table-mount to reproduce a historical recipe."
            )
        request = load_request(args.source)
        if request["mode"] in ("adapt", "batch") and (
            args.through != "scene" or args.preview
        ):
            p.error("Use --through scene for existing scene variants")
        folder = engine.create(request, args.inside)
    else:
        folder = args.source.resolve(strict=True)
        if (
            engine.OUTPUT not in folder.parents
            or not (folder / "request.json").is_file()
        ):
            p.error("An existing episode under exp_output is required")
    if engine.read(folder / "request.json")["mode"] in ("adapt", "batch"):
        from real2sim.scenes import variants
        from real2sim.scenes import review_layouts

        if (
            args.action in ("run", "resume")
            and args.through == "scene"
            and not args.preview
        ):
            if args.action == "run":
                variants.build(folder, args.gpus)
            if (folder / "collection.json").exists():
                p.error("This scene collection is sealed")
            state = engine.read(folder / "status.json")["stage"]
            if state == "settled":
                review_layouts.render(
                    folder, args.gpus, engine.read(folder / "placements.json")
                )
            elif state != "rendered":
                p.error("Unverified attempt, use a new run")
            from real2sim.scenes.collection import finish

            finish(folder, args.gpus)
            return
        if args.action in ("verify", "view") and args.scene and not args.visual:
            from real2sim.scenes.collection import verify

            data = verify(folder)
            if args.action == "verify":
                print(
                    json.dumps(
                        dict(status="PASS", stage="scene", count=len(data["accepted"]))
                    )
                )
            else:
                from real2sim.viewer.variants import serve

                serve(folder, data, args.port)
            return
        p.error("This design is available through scene only")
    if args.action == "view" and args.scene:
        if args.visual or not args.compare:
            p.error("Use --scene with --compare and two static render slots")
        from real2sim.viewer.scenes import serve

        serve(
            args.compare.resolve(strict=True),
            folder,
            args.left_slot,
            args.right_slot,
            args.port,
        )
        return
    if args.action == "scene-images" or (args.action == "verify" and args.scene):
        from real2sim.scenes.checks import checked_scene, verify_ready

        bundle = checked_scene(folder)
        verify_ready(folder, bundle)
        if args.action == "scene-images":
            from real2sim.scenes.snapshots import render_static

            render_static(folder, args.views.resolve(strict=True), args.gpu, args.tag)
        elif args.visual:
            p.error("Choose either --scene or --visual")
        else:
            print(
                json.dumps(
                    dict(
                        stage="scene",
                        status="PASS",
                        task=bundle.spec["task"],
                        source=bundle.spec["asset_source"],
                    )
                )
            )
        return
    if args.action == "review":
        from real2sim.visual import review

        review(folder, args.decision, args.notes)
        return
    if args.action in ("view", "verify") and args.visual:
        from real2sim.visual import verify_visual

        summary = verify_visual(folder)
        if args.action == "view":
            from real2sim.viewer.gallery import serve

            serve(folder, args.port, args.compare)
        else:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    if args.action == "view":
        if args.compare:
            p.error("--compare requires --visual")
        from real2sim.viewer.server import serve

        serve(folder, args.port)
        return
    if args.action == "verify":
        from real2sim.dataset import verify

        print(verify(folder))
        return
    if args.action == "resume" and (folder / "manifest.json").exists():
        p.error("Published episodes cannot be overwritten")
    if args.action == "resume" and (folder / "preview").exists():
        if args.preview:
            p.error("Keep existing evidence. Use a fresh episode for another preview.")
        if args.through != "visual":
            from real2sim.visual import verify_visual

            verify_visual(folder)
    if args.action == "resume":
        recipe = engine.plugin(engine.read(folder / "request.json")["task"], "recipe")
        if args.through not in recipe.ENDPOINTS:
            p.error("Task has no adapter for the requested endpoint")
    try:
        engine.advance(
            folder,
            args.gpus,
            args.through,
            resume=args.action == "resume",
            preview_quality=args.preview,
        )
    except Exception as error:
        engine.status(folder, "failed", error=str(error))
        raise
