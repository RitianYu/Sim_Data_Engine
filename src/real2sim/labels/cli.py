"""Trusted annotation CLI. Never send run or release directories to annotators."""

import json
from pathlib import Path

from . import author, export, review


def register(sub):
    ops = sub.add_parser(
        "labels",
        help="Create reviewed training labels from verified motion",
        description="Start with prepare. The recorded trajectory selects the workflow. See docs/labels.md.",
    ).add_subparsers(dest="label_op", required=True)
    location = ops.add_parser(
        "reserve", help="Reserve a new task-specific SFT directory under R2S_DATA"
    )
    location.add_argument(
        "--task", required=True, help="Task directory, e.g. General_Pick"
    )
    location.add_argument("--name", help="Exact release name. Default is the next vN.")
    first = ops.add_parser(
        "prepare",
        help="Start expert prediction or collect original GPT decisions from a verified run",
    )
    first.add_argument("folder", type=Path)
    first.add_argument("--source", type=Path, required=True)
    first.add_argument(
        "--dense",
        type=Path,
        help="Verified episode RGB for offline experts (auto for new orders)",
    )
    second = ops.add_parser(
        "reconcile",
        help="Annotate expert actions after sealing every independent prediction",
    )
    second.add_argument("folder", type=Path)
    second.add_argument("--predictions", type=Path, required=True)
    cards = ops.add_parser(
        "review-inputs",
        help="Build independent review material from sealed final labels",
    )
    cards.add_argument("folder", type=Path)
    cards.add_argument("--output", type=Path, required=True)
    for name, help_text in {
        "submit": "Record one expert annotation response from stdin",
        "seal": "Verify inputs and freeze every response for this step",
        "review": "Validate and record independent per-turn ratings",
        "episode": "Check expert trajectory coherence and training eligibility",
        "alignment": "Compare independent predictions with expert actions",
        "verify": "Recheck a released dataset against the source recordings",
    }.items():
        p = ops.add_parser(name, help=help_text)
        p.add_argument("folder", type=Path)
        if name == "submit":
            p.add_argument("--turn", type=int, required=True)
        if name == "seal":
            p.add_argument("--author", required=True)
        if name in ("review", "episode"):
            p.add_argument("--reviewer", required=True)
            p.add_argument("--file", type=Path, required=True)
    p = ops.add_parser(
        "export", help="Write reviewed Think and/or Fast training records"
    )
    p.add_argument(
        "--episode",
        action="append",
        nargs=2,
        type=Path,
        metavar=("ANNOTATIONS", "DENSE"),
        required=True,
    )
    p.add_argument("--output", type=Path, required=True)
    p.add_argument(
        "--profile",
        choices=tuple(export.PROFILES),
        default="think",
        help="Think with explanations, Fast with actions only, or paired with one Fast copy (default: think)",
    )
    p.add_argument(
        "--styles",
        choices=export.STYLE_OPTIONS,
        default="detailed",
        help="Think format (default: detailed). Both writes separate detailed and compact dialogues.",
    )
    p.add_argument("--python", type=Path, required=True)
    p.add_argument("--checkpoint", type=Path, required=True)
    p.add_argument("--image-width", choices=(288, 640), default=640, type=int)
    p.add_argument("--limit", type=int, default=16384)


def execute(a):
    import sys

    op = a.label_op
    if op == "reserve":
        import os

        from .paths import reserve

        print(reserve(Path(os.environ.get("R2S_DATA", "")), a.task, a.name))
        return
    if op == "export":
        return export.build(
            a.output.resolve(),
            [(x.resolve(), y.resolve()) for x, y in a.episode],
            a.profile,
            a.styles,
            a.python,
            a.checkpoint.resolve(),
            a.limit,
            a.image_width,
        )
    folder = a.folder.resolve()
    if op == "review-inputs":
        from .jury import prepare

        return prepare(folder, a.output)
    if op == "alignment":
        from .intent import report

        print(json.dumps(report(folder)))
        return
    if op == "reconcile":
        from .intent import reconcile

        return reconcile(a.predictions, folder)
    if op == "verify":
        print(json.dumps(export.audit(folder)))
    if op == "prepare":
        step = author.prepare(a.source, folder, dense=a.dense)
        print(
            json.dumps(dict(step=step, next="submit" if step == "predict" else "seal"))
        )
    if op == "submit":
        author.submit(folder, a.turn, sys.stdin.read())
    if op == "seal":
        author.seal(folder, a.author)
    if op == "episode":
        print(
            json.dumps(
                review.episode(folder, a.reviewer, json.loads(a.file.read_text()))[
                    "passed"
                ]
            )
        )
    if op == "review":
        review.review(folder, a.reviewer, a.file.read_text())
