"""Prepare calibrated scans for authoring without touching any released library."""

from pathlib import Path

from real2sim import engine


def register(sub):
    p = sub.add_parser(
        "scan",
        help="Build editable rooms from ARKitScenes or posed RGB with optional depth",
    )
    actions = p.add_subparsers(dest="action", required=True)
    a = actions.add_parser(
        "ingest", help="Read calibrated RGB views and optional depth from JSON"
    )
    a.add_argument("manifest", type=Path)
    a.add_argument("output", type=Path)
    a.add_argument("--check-key")
    a = actions.add_parser(
        "brief", help="Create a photo brief, contact sheet and editable design"
    )
    a.add_argument("capture", type=Path)
    a.add_argument("output", type=Path)
    a.add_argument(
        "--seen-all",
        action="store_true",
        help="Treat the comparison frame as already seen",
    )
    a = actions.add_parser(
        "render",
        help="Render calibrated Cycles views with the VTT camera and offline review",
    )
    a.add_argument("capture", type=Path)
    a.add_argument("blend", type=Path)
    a.add_argument("output", type=Path)
    a.add_argument("--design", type=Path, required=True)
    a.add_argument(
        "--draft",
        action="store_true",
        help="16 samples, omit unseen cameras, no freeze",
    )
    a.add_argument("--views", nargs="+", help="Subset of keys for a draft")
    a.add_argument("--gpu", type=int, help="CUDA index, CPU if omitted")
    a = actions.add_parser(
        "rigs",
        help="Derive two independent X5 work orders from reviewed support measurements",
    )
    a.add_argument("capture", type=Path)
    a.add_argument("blend", type=Path)
    a.add_argument("stations", type=Path)
    a.add_argument("output", type=Path)
    a.add_argument(
        "--paper", type=Path, help="Optional licensed paper texture for labels"
    )
    a = actions.add_parser(
        "measure",
        help="Estimate sparse landmarks from matching pixels on reference views",
    )
    a.add_argument("capture", type=Path)
    a.add_argument("landmarks", type=Path)
    a.add_argument("output", type=Path)
    for task in ("catalog", "pack"):
        a = actions.add_parser(
            task,
            help={
                "catalog": "Index raw ARKitScenes metadata and annotations",
                "pack": "Bundle a selected video without scan geometry",
            }[task],
        )
        a.add_argument(
            "raw",
            type=Path,
            help="Apple raw root with metadata.csv, Training and Validation",
        )
        a.add_argument("output", type=Path)
        if task == "pack":
            a.add_argument("--selection", type=Path, required=True)
            a.add_argument("--video", required=True)
            a.add_argument("--frames", type=int, default=20)
    stations = actions.add_parser("stations", help="Find metric X5 station candidates")
    stations.add_argument("capture", type=Path)
    stations.add_argument("output", type=Path, help="New station JSON file")
    stations.add_argument(
        "--expand-with",
        type=Path,
        help="Search both ends and alternate sides using the calibrated archive directory",
    )
    intent = actions.add_parser("intent", help="Author a native X5 scene work order")
    intent.add_argument("capture", type=Path)
    intent.add_argument("stations", type=Path)
    intent.add_argument("output", type=Path)
    intent.add_argument("--station", type=int, default=0)
    intent.add_argument(
        "--world",
        required=True,
        type=Path,
        help="Reviewed authoring script for the room and payloads",
    )
    check = actions.add_parser(
        "check", help="Verify authored .blend projections and any available depth"
    )
    check.add_argument("capture", type=Path)
    check.add_argument("blend", type=Path)
    check.add_argument("output", type=Path)
    sel = actions.add_parser(
        "select", help="Rank distinct visits by furniture and workspace evidence"
    )
    sel.add_argument("catalog", type=Path)
    sel.add_argument("output", type=Path)
    sel.add_argument("--count", type=int, required=True)
    a = actions.add_parser(
        "prepare", help="Prepare calibrated room views from ARKitScenes archives"
    )
    a.add_argument(
        "--keys", nargs="+", help="Only synchronized frames looking into this room"
    )
    a.add_argument("--check-key", help="Withhold this frame from authoring evidence")
    a.add_argument("selection", type=Path)
    a.add_argument("archives", type=Path)
    a.add_argument("output", type=Path)
    a.add_argument("--video", required=True)
    a.add_argument(
        "--radius",
        type=float,
        help="Horizontal half width of a local crop in metres",
    )
    a.add_argument("--zone", type=int, default=0)


def execute(args):
    out = args.output.resolve()
    if args.action in ("catalog", "pack"):
        from real2sim.inputs.arkit.ingest import catalog, pack

        if args.action == "catalog":
            print(catalog(args.raw, out), "annotations")
        else:
            print(
                pack(args.raw, args.selection, args.video, out, args.frames),
                "RGB-D frames",
            )
        return
    if engine.OUTPUT.resolve() not in out.parents or out.exists():
        raise ValueError("Choose a fresh path under exp_output")
    if args.action == "ingest":
        from real2sim.inputs.posed import ingest

        print(ingest(args.manifest.resolve(), out, args.check_key))
        return
    if args.action == "brief":
        from real2sim.rooms.brief import brief

        print(brief(args.capture.resolve(), out, args.seen_all))
        return
    if args.action == "render":
        from real2sim.rooms.render import render

        print(
            render(
                args.capture.resolve(),
                args.blend.resolve(),
                args.design.resolve(),
                out,
                args.gpu,
                args.draft,
                args.views,
            )
        )
        return
    if args.action == "rigs":
        from real2sim.rooms.rigs import rigs

        print(
            rigs(
                args.capture.resolve(),
                args.blend.resolve(),
                args.stations.resolve(),
                out,
                args.paper,
            )
        )
        return
    if args.action == "measure":
        from real2sim.rooms.measure import measure

        print(measure(args.capture.resolve(), args.landmarks.resolve(), out))
        return
    if args.action == "stations":
        if "candidate" not in engine.read(args.capture / "capture.json"):
            raise ValueError(
                "Automatic stations require ARKitScenes annotations. Use manual rigs for posed RGB with optional depth."
            )
        from real2sim.inputs.arkit.workspace import plan

        data = plan(
            args.capture.resolve(),
            expand=args.expand_with is not None,
            archives=args.expand_with,
        )
        data["input"] = str(args.capture.resolve())
        out.parent.mkdir(parents=True, exist_ok=True)
        engine.write(out, data)
        print(len(data["stations"]), "geometry candidates")
        return
    if args.action == "intent":
        from real2sim.inputs.arkit.intent import make_intent

        print(
            make_intent(
                args.capture.resolve(),
                args.stations.resolve(),
                out,
                args.station,
                world=args.world.resolve(),
            )
        )
        return
    if args.action == "check":
        from real2sim.inputs.arkit.geometry import verify_room

        print(verify_room(args.capture.resolve(), args.blend.resolve(), out))
        return
    if args.action == "select":
        from real2sim.inputs.arkit.catalog import select

        data = select(args.catalog, args.count)
        out.mkdir(parents=True)
        engine.write(out / "selection.json", data)
        engine.write(
            out / "transfer.json",
            [
                {
                    "video_id": r["video_id"],
                    "visit_id": r["visit_id"],
                    "fold": r["fold"],
                    "targets": [z["center_m"] for z in r["zones"]],
                }
                for r in data["scenes"]
            ],
        )
        print(
            f"{len(data['scenes'])} distinct visits selected from {data['eligible']} candidates"
        )
        return
    from real2sim.inputs.arkit.capture import prepare

    prepare(
        args.selection,
        args.video,
        args.archives,
        out,
        args.radius,
        args.zone,
        keys=args.keys,
        check_key=args.check_key,
    )
