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
    solve = cmd.add_parser(
        "demo-solve", help="Fit an articulated visual rig to source landmarks"
    )
    solve.add_argument("packet", type=Path)
    solve.add_argument("design", type=Path)
    fit = cmd.add_parser(
        "demo-fit", help="Bind and check a Blender motion reconstruction"
    )
    fit.add_argument("packet", type=Path)
    fit.add_argument("take", type=Path)
    fit.add_argument("--title", required=True)
    report = cmd.add_parser(
        "demo-report", help="Create a local, frame-synchronized comparison"
    )
    report.add_argument(
        "--with-projects",
        action="store_true",
        help="Include private Blender files in this local bundle",
    )
    report.add_argument("fits", type=Path, nargs="+")
    for p in (prepare, solve, fit, report):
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
        )
    if a.operation == "demo-solve":
        from .demo_solve import solve

        return solve(a.packet.resolve(), a.design.resolve(), out)
    if a.operation == "demo-fit":
        from .demo_fit import bind

        return bind(a.packet.resolve(), a.take.resolve(), a.title, out)
    from .demo_report import export

    return export([p.resolve() for p in a.fits], out, with_projects=a.with_projects)


def verify(p):
    if (p / "fit.json").is_file():
        from .demo_fit import verified

        data = verified(p)
        return {"kind": "rgb_fit", "metrics": data["metrics"], "task_verified": False}
    packet = video.verify_packet(p)
    return {
        "kind": "rgb_packet",
        "frames": packet["clock"]["frames"],
        "task_verified": False,
    }
