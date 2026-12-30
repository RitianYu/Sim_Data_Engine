"""Agent-facing demonstration authoring and comparison. No physics release authority."""

from pathlib import Path

from real2sim.inputs import video


def register(cmd):
    prepare = cmd.add_parser(
        "demo", help="Study an RGB demonstration, with optional annotation files"
    )
    prepare.add_argument("video", type=Path)
    prepare.add_argument("--demonstrator", choices=("human", "robot"), default="robot")
    prepare.add_argument("--annotations", type=Path, nargs="+", default=[])
    prepare.add_argument(
        "--prompt", default="复刻示范中的可编辑环境、操作物及运动。保留遮挡和估计误差。"
    )
    prepare.add_argument("--artist", default="scene-author")
    prepare.add_argument("--count", type=int, default=12)
    prepare.add_argument("--keyframes", type=int, nargs="+", default=[],
                          help="Include zero-based event frames in addition to automatic samples")
    solve = cmd.add_parser(
        "demo-solve", help="Fit an articulated visual rig to source landmarks"
    )
    solve.add_argument("packet", type=Path)
    solve.add_argument("design", type=Path)
    film = cmd.add_parser("demo-render", help="Render motion from the frozen animated master")
    film.add_argument("packet", type=Path)
    film.add_argument("master", type=Path)
    film.add_argument("--tracks", type=Path, required=True)
    film.add_argument("--gpus", type=int, nargs="+", required=True)
    film.add_argument("--preview", action="store_true", help="Diagnostic render only")
    fit = cmd.add_parser(
        "demo-fit", help="Bind and check a Blender motion reconstruction"
    )
    fit.add_argument("packet", type=Path)
    fit.add_argument("take", type=Path)
    fit.add_argument("--title", required=True)
    fit.add_argument("--master", type=Path)
    report = cmd.add_parser(
        "demo-report", help="Create a local, frame-synchronized comparison"
    )
    report.add_argument(
        "--with-projects",
        action="store_true",
        help="Include private Blender files in this local bundle",
    )
    report.add_argument(
        "--with-review",
        action="store_true",
        help="Include the two signed assessments' inspection notes and limitations",
    )
    report.add_argument("fits", type=Path, nargs="+")
    report.add_argument("--preview", action="store_true", help="Watermarked review, no visual release")
    for p in (prepare, solve, film, fit, report):
        p.add_argument("--output", type=Path, required=True)


def execute(a):
    out = a.output.resolve()
    if a.operation == "demo":
        return video.intake(
            a.video,
            out,
            demonstrator=a.demonstrator,
            annotations=a.annotations,
            prompt=a.prompt,
            artist=a.artist,
            count=a.count,
            keyframes=a.keyframes,
        )
    if a.operation == "demo-solve":
        from .demo_solve import solve

        return solve(a.packet.resolve(), a.design.resolve(), out)
    if a.operation == "demo-render":
        from .demo_render import render

        return render(a.packet.resolve(), a.master.resolve(), a.tracks.resolve(), out,
                      a.gpus, preview=a.preview)
    if a.operation == "demo-fit":
        from .demo_fit import bind

        return bind(a.packet.resolve(), a.take.resolve(), a.title, out,
                    master=a.master.resolve() if a.master else None)
    from .demo_report import export

    return export(
        [p.resolve() for p in a.fits],
        out,
        with_projects=a.with_projects,
        preview=a.preview,
        with_review=a.with_review,
    )


def verify(p):
    if (p / "fit.json").is_file():
        from .visual import verify as verify_visual

        return verify_visual(p)
    packet = video.verify_packet(p)
    return {
        "kind": "rgb_packet",
        "frames": packet["clock"]["frames"],
        "task_verified": False,
    }
