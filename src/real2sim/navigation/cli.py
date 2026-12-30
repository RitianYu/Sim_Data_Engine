"""CLI for the static Habitat navigation scene endpoint."""

from pathlib import Path
import json


def register(sub):
    root = sub.add_parser(
        "navigation", help="Build and inspect Habitat-Sim navigation scenes"
    )
    actions = root.add_subparsers(dest="action", required=True)
    actions.add_parser("doctor", help="Check the dedicated Habitat-Sim interpreter")
    for name, help_text in (
        ("build", "Derive a scene from an approved room master"),
        ("probe", "Run a diagnostic on a standalone GLB"),
    ):
        command = actions.add_parser(name, help=help_text)
        command.add_argument("source", type=Path)
        command.add_argument("config", type=Path)
        command.add_argument("--output", required=True, type=Path)
        command.add_argument("--gpu", type=int, default=0)


def execute(args):
    from . import workflow

    if args.action == "doctor":
        print(workflow.doctor())
        return
    report = workflow.build(
        args.source.resolve(strict=True),
        args.config.resolve(strict=True),
        args.output.resolve(),
        args.gpu,
        diagnostic=args.action == "probe",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
