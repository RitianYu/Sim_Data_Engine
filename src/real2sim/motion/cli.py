import json
import sys
from pathlib import Path

from . import session
from .planners import PLANNERS


def register(sub):
    ops = sub.add_parser(
        "motion", help="X5 Base protocol diagnostics and controlled exchange"
    ).add_subparsers(dest="op", required=True)
    candidates = ops.add_parser(
        "candidates", help="preflight poses and optional asset-local profile"
    )
    candidates.add_argument("scene", type=Path)
    candidates.add_argument("--operation", type=Path, required=True)
    candidates.add_argument("--variants", nargs="+", type=int, default=[0])
    candidates.add_argument("--library", type=Path)
    multi = ops.add_parser(
        "diversify", help="execute and replay a set of cuRobo candidates"
    )
    multi.add_argument("scene", type=Path)
    multi.add_argument("--output", type=Path, required=True)
    multi.add_argument("--gpus", type=int, nargs="+", required=True)
    multi.add_argument("--variants", type=int, nargs="+", required=True)
    multi.add_argument("--operation", type=Path)
    multi.add_argument("--limit", type=int, default=21)
    compare = ops.add_parser(
        "compare", help="select diverse cuRobo trajectories after replay verification"
    )
    compare.add_argument("batches", type=Path, nargs="+")
    compare.add_argument("--count", type=int, required=True)
    compare.add_argument(
        "--reference", type=Path, help="prior run for same initial state check"
    )
    compare.add_argument("--output", required=True, type=Path)
    run = ops.add_parser("run")
    run.add_argument("scene", type=Path)
    run.add_argument("--output", required=True, type=Path)
    run.add_argument("--gpus", required=True, type=int, nargs=2)
    run.add_argument(
        "--planner",
        choices=tuple(PLANNERS),
        help="isolated RGB Teacher or privileged expert",
    )
    run.add_argument(
        "--variant", type=int, default=0, help="cuRobo grasp and path candidate index"
    )
    run.add_argument("--operation", type=Path)
    run.add_argument("--probe", action="store_true")
    run.add_argument(
        "--teacher-port", type=int, help="isolate teacher I/O on a local port"
    )
    run.add_argument(
        "--hold-ticks",
        type=int,
        help="minimum 25 Hz ticks for a zero command (25 with --planner, otherwise 1)",
    )
    run.add_argument("--limit", type=int, default=50)
    run.add_argument("--timeout", type=int, default=300)
    annotation = ops.add_parser(
        "annotation-input",
        help="export only the causal prefix for a single expert decision",
    )
    annotation.add_argument("root", type=Path)
    annotation.add_argument("--turn", type=int, required=True)
    report = ops.add_parser(
        "report", help="Self-contained review of verified diagnostics"
    )
    report.add_argument("--replay", type=Path)
    report.add_argument("roots", type=Path, nargs="+")
    report.add_argument("--output", type=Path, required=True)
    replay = ops.add_parser("replay", help="Re-execute a planner run in fresh PhysX")
    replay.add_argument("root", type=Path)
    replay.add_argument("--output", required=True, type=Path)
    replay.add_argument("--gpu", required=True, type=int)
    for op in ("observe", "submit", "finish", "verify"):
        cmd = ops.add_parser(op)
        cmd.add_argument("root", type=Path)
        if op == "verify":
            cmd.add_argument("--replay", type=Path)
        if op in ("submit", "finish"):
            cmd.add_argument("--turn", required=True, type=int)


def execute(a):
    if a.op in ("candidates", "diversify", "run"):
        from real2sim.harness.library import scene

        a.scene = scene(str(a.scene), Path.cwd())
    if a.op == "candidates":
        from real2sim.harness.trajectory import proposals

        from .batch import validate
        from .io import read

        validate(a.variants, [0, 1])
        data = proposals(a.scene, read(a.operation), a.variants, a.library)
        print(json.dumps(data, allow_nan=False))
        return
    if a.op == "diversify":
        from .batch import generate

        return generate(a.scene, a.output, a.variants, a.gpus, a.limit, a.operation)
    if a.op == "compare":
        from .diversity import compare

        return compare(a.batches, a.reference, a.output, a.count)
    if a.op == "run":
        return session.run(
            a.scene,
            a.output,
            a.gpus,
            a.probe,
            a.limit,
            a.timeout,
            a.teacher_port,
            a.hold_ticks,
            a.planner,
            a.variant,
            a.operation,
        )
    if a.op == "annotation-input":
        from .annotation import prefix

        print(json.dumps(prefix(a.root, a.turn)))
        return
    if a.op == "report":
        from .report import render

        return render(a.roots, a.output, a.replay)
    if a.op == "replay":
        from .replay import run

        data = run(a.root.resolve(), a.output.resolve(), a.gpu)
    elif a.op == "verify" and a.replay:
        from .replay import verify

        data = verify(a.root.resolve(), a.replay.resolve())
    elif a.op == "verify":
        from .verify import audit

        data = audit(a.root)
    elif a.op == "observe":
        data = session.observe(a.root)
    else:
        data = session.submit(
            a.root, a.turn, sys.stdin.read() if a.op == "submit" else None
        )
    print(json.dumps(data))
