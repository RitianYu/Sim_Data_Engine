"""Real2Sim diagnose operations."""

import json
from pathlib import Path

from real2sim import engine

from . import devices


def register(sub):
    diagnostics = sub.add_parser(
        "diagnose", help="Rig alignment and physics probes"
    ).add_subparsers(dest="action", required=True)
    poses = diagnostics.add_parser(
        "geometry-grasps",
        help="Generate and screen replacement grasps on a verified repair trial",
    )
    poses.add_argument("previous", type=Path)
    poses.add_argument("--seeds", type=Path)
    poses.add_argument("--output", type=Path, required=True)
    for key in ["replan", "repeat", "audit", "views"]:
        item = diagnostics.add_parser(
            "geometry-" + key, help="Run or inspect repaired-stage expert plans"
        )
        item.add_argument("source", type=Path)
        item.add_argument("--output", type=Path, required=True)
        if key == "audit":
            item.add_argument("--repeat", type=Path)
        else:
            item.add_argument("--gpu", type=int, required=True)
        if key == "replan":
            item.add_argument("--rank", type=int, default=0)
    compare = diagnostics.add_parser(
        "geometry-replan-compare",
        help="Compare verified old and new grasps on the identical overlays",
    )
    compare.add_argument(
        "--pair",
        nargs=4,
        action="append",
        type=Path,
        required=True,
        metavar=("PREVIOUS_CONTACT", "PREVIOUS_VIEWS", "AUDIT", "VIEWS"),
    )
    compare.add_argument("--output", type=Path, required=True)
    geometry = diagnostics.add_parser(
        "geometry", help="Read-only visual/collider audit of the published Pick library"
    )
    geometry.add_argument(
        "--scene", action="append", default=[], help="Limit to a catalog scene ID"
    )
    geometry.add_argument("--output", type=Path, required=True)
    geometry.add_argument("--jobs", type=int, default=4)
    bundle = diagnostics.add_parser(
        "geometry-compare",
        help="Export a self-contained synchronized camera and contact review",
    )
    bundle.add_argument(
        "--pair",
        nargs=2,
        action="append",
        type=Path,
        required=True,
        metavar=("CONTACT", "FRAMES"),
    )
    bundle.add_argument("--output", type=Path, required=True)
    audit = diagnostics.add_parser(
        "geometry-contact",
        help="Compare solver contact with measured finger-to-skin distances",
    )
    audit.add_argument("trial", type=Path)
    audit.add_argument("repeat", type=Path)
    audit.add_argument("--output", type=Path, required=True)
    render = diagnostics.add_parser(
        "geometry-render",
        help="Path trace paired measured states with all three calibrated cameras",
    )
    render.add_argument("trial", type=Path)
    render.add_argument("--output", type=Path, required=True)
    render.add_argument("--gpu", type=int, required=True)
    trial = diagnostics.add_parser(
        "geometry-trial", help="Replay verified cuRobo actions on a diagnostic revision"
    )
    trial.add_argument("pair", type=Path)
    trial.add_argument("revision", type=Path)
    trial.add_argument("--gpu", type=int, required=True)
    trial.add_argument("--output", type=Path, required=True)
    repair = diagnostics.add_parser(
        "geometry-repair",
        help="Fit an independent collision overlay to one static-screened object",
    )
    repair.add_argument("record", type=Path)
    repair.add_argument("--target", required=True)
    repair.add_argument("--output", type=Path, required=True)
    repair.add_argument(
        "--retry-settle",
        type=Path,
        help="Use an inscribed contact foot after a measured settling failure",
    )
    repair.add_argument("--method", choices=["auto", "radial"], default="auto")
    repair.add_argument("--tolerance-mm", type=float, default=0.42)
    report = diagnostics.add_parser(
        "geometry-report",
        help="Verify a finished geometry scan and export a private review bundle",
    )
    report.add_argument("source", type=Path)
    report.add_argument("--output", type=Path, required=True)
    probe = diagnostics.add_parser(
        "probe-supports", help="Reopen ready USD and perform drop and slide diagnostics"
    )
    probe.add_argument("source", type=Path)
    probe.add_argument("--output", type=Path, required=True)
    probe.add_argument("--gpu", type=int, default=1)
    align = diagnostics.add_parser(
        "align-x5",
        help="Compare native X5 controls with RoboDojo on a verified scene collection",
    )
    align.add_argument("source", type=Path)
    align.add_argument("--output", type=Path, required=True)
    align.add_argument(
        "--cola-slots",
        type=Path,
        help="Optional JSON {layout:[x_m,y_m,yaw_rad]} for rejected bottle placements",
    )
    align.add_argument("--gpus", type=devices, default=[1])
    for name in ("verify-x5", "view-x5"):
        item = diagnostics.add_parser(name)
        item.add_argument("source", type=Path)
        if name == "view-x5":
            item.add_argument("--port", type=int, default=17876)
    joints = diagnostics.add_parser(
        "probe-joints", help="Test isolated fixed-base, driven single-axis objects"
    )
    joints.add_argument(
        "--stage",
        type=Path,
        help="Isolated SI USD, or use the built-in hinge and slider fixture",
    )
    joints.add_argument("--gpu", type=int, default=1)


def execute(args):
    if args.action == "geometry-replan-compare":
        from real2sim.geometry.review import publish

        return publish(args.pair, args.output)
    if args.action in ("geometry-replan", "geometry-repeat"):
        from real2sim.geometry import replan

        if args.action == "geometry-replan":
            return replan.run(args.source, args.rank, args.gpu, args.output)
        return replan.replay(args.source.resolve(), args.gpu, args.output)
    if args.action == "geometry-audit":
        from real2sim.geometry.launch import native
        from real2sim.geometry.replan import checked

        checked(args.source.resolve())
        return native(
            "reaudit",
            args.source.resolve(),
            args.output.resolve(),
            *([args.repeat.resolve()] if args.repeat else []),
        )
    if args.action == "geometry-views":
        from real2sim.geometry.render import replan_views

        return replan_views(args.source.resolve(), args.output, args.gpu)

    if args.action == "geometry-grasps":
        from real2sim.geometry.launch import native

        return native(
            "poses", args.previous, args.output, *([args.seeds] if args.seeds else [])
        )

    if args.action == "geometry-compare":
        from real2sim.geometry.bundle import bundle

        return bundle(args.pair, args.output)
    if args.action == "geometry-contact":
        from real2sim.geometry.launch import native

        return native("contact", args.trial, args.repeat, args.output)
    if args.action == "geometry-render":
        from real2sim.geometry.render import render

        return render(args.trial, args.output, args.gpu)
    if args.action == "geometry-trial":
        from real2sim.geometry.trial import execute

        return execute(args.pair, args.revision, args.output, args.gpu)
    if args.action == "geometry-repair":
        from real2sim.geometry.launch import native

        return native(
            "repair",
            args.record,
            args.target,
            args.output,
            args.tolerance_mm,
            args.method,
            *([args.retry_settle] if args.retry_settle else []),
        )
    if args.action == "geometry-report":
        from real2sim.geometry.report import publish

        return publish(args.source, args.output)
    if args.action == "geometry":
        from real2sim.geometry.launch import launch

        return launch(args)
    if args.action == "probe-supports":
        from real2sim.scenes.support_batch import verify

        verify(args.source)
        out = args.output.resolve()
        out.mkdir(parents=True)
        (out / "work").mkdir()
        result = engine.kit(
            out, "probes", args.gpu, "support_drop.py", args.source.resolve()
        )
        engine.write(out / "probes.json", result)
        for name, row in result.items():
            distances = row["slide_mm"]
            if not distances["0.1"] > distances["None"] > distances["1.0"]:
                raise ValueError("Unexpected slide response for " + name)
        print({k: v["slide_mm"] for k, v in result.items()})
        return
    if args.action == "align-x5":
        from real2sim.scenes.x5_alignment import align_collection

        slots = engine.read(args.cola_slots) if args.cola_slots else None
        print(align_collection(args.source, args.output, args.gpus, slots))
        return
    if args.action in ("view-x5", "verify-x5"):
        from real2sim.scenes.x5_alignment import release

        root = args.source.resolve()
        doc = engine.read(root / "x5.json")
        branches = list(
            dict.fromkeys(
                Path(item["path"]).parent
                for history in doc["attempts"].values()
                for item in history
            )
        )
        if args.action == "verify-x5":
            print(release(root, branches))
        else:
            from real2sim.viewer.x5 import serve

            serve(root, doc, args.port)
        return
    if args.action == "probe-joints":
        from uuid import uuid4

        out = engine.OUTPUT / ("joints-" + uuid4().hex[:12])
        (out / "work").mkdir(parents=True, exist_ok=False)
        print("PROBE", out, flush=True)
        sources = [args.stage.resolve(strict=True)] if args.stage else []
        print(
            json.dumps(
                engine.kit(out, "limits", args.gpu, "joint_test.py", *sources), indent=2
            )
        )
        return
