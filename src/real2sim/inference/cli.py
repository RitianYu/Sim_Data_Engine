"""Commands are local and offline. Inference happens only in an explicitly started client."""

import json
from pathlib import Path

from real2sim.motion.io import read

from .coordinator import Coordinator, serve
from .queue import PROVIDERS, STRENGTHS, create, status


def register(sub):
    ops = sub.add_parser(
        "inference", help="Prepare, serve and check isolated annotation queues"
    ).add_subparsers(dest="operation", required=True)
    prepare = ops.add_parser("prepare")
    prepare.add_argument("root", type=Path)
    prepare.add_argument("--manifest", type=Path, required=True)
    prepare.add_argument("--provider", choices=PROVIDERS, default="tokenlink")
    prepare.add_argument("--model", default="gpt-6.3-astra")
    prepare.add_argument("--effort", choices=STRENGTHS, default="low")
    prepare.add_argument("--review-effort", choices=STRENGTHS, default="low")
    prepare.add_argument(
        "--predict-only",
        action="store_true",
        help="Diagnostic only, never approved for SFT",
    )
    prepare.add_argument("--workers", type=int, default=2)
    live = ops.add_parser("teacher")
    live.add_argument("root", type=Path)
    live.add_argument("--port", type=int, required=True)
    live.add_argument("--limit", type=int, required=True)
    live.add_argument("--provider", choices=PROVIDERS, required=True)
    live.add_argument("--model", required=True)
    live.add_argument("--effort", choices=STRENGTHS, default="low")
    freeze = ops.add_parser("freeze")
    freeze.add_argument("root", type=Path)
    for field in ("fast", "accepted", "previous"):
        freeze.add_argument("--" + field, required=True, type=Path)
    freeze.add_argument("--batch-size", type=int, default=20)
    freeze.add_argument("--seed", type=int, default=71)
    batch = ops.add_parser("batch")
    batch.add_argument("root", type=Path)
    batch.add_argument("number", type=int)
    batch.add_argument("--workers", type=int, default=4)
    for name in ("inventory", "verify-prior"):
        ops.add_parser(name).add_argument("root", type=Path)
    for name in ("archive", "restore", "recheck"):
        action = ops.add_parser(name)
        action.add_argument("root", type=Path)
        action.add_argument("number", type=int)
    plan = ops.add_parser("plan")
    plan.add_argument("root", type=Path)
    plan.add_argument(
        "--parallel", type=int, required=True, choices=range(1, 65), metavar="N"
    )
    for name in ("serve", "status", "verify"):
        ops.add_parser(name).add_argument("root", type=Path)


def execute(args):
    root = args.root.resolve()
    if args.operation in ("freeze", "batch"):
        from . import production

        if args.operation == "freeze":
            result = production.freeze(
                root,
                args.fast,
                args.accepted.resolve(),
                args.previous.resolve(),
                args.batch_size,
                args.seed,
            )
        else:
            result = production.prepare(root, args.number, args.workers)
        print(json.dumps(result))
        return
    if args.operation in ("inventory", "verify-prior"):
        from .inventory import inventory, verify_prior

        print(
            json.dumps(
                (inventory if args.operation == "inventory" else verify_prior)(root)
            )
        )
        return
    if args.operation == "recheck":
        from .recheck import replay

        print(json.dumps(replay(root, args.number)))
        return
    if args.operation in ("archive", "restore"):
        from .archive import archive

        print(
            json.dumps(archive(root, args.number, restore=args.operation == "restore"))
        )
        return
    if args.operation == "plan":
        from .protocol import digest

        spec = read(root / "queue.json")
        print(
            json.dumps(
                [
                    dict(
                        name=root.name,
                        mode=spec["mode"],
                        parallel=args.parallel,
                        root=str(root),
                        digest=digest(spec),
                    )
                ]
            )
        )
        return
    if args.operation == "teacher":
        from .teacher import run

        return run(root, args)
    if args.operation == "serve":
        try:
            return serve(root)
        except (EOFError, BrokenPipeError):
            raise SystemExit(
                "Client disconnected. Check receipts before resuming."
            ) from None
    if args.operation == "prepare":
        create(
            root,
            read(args.manifest),
            provider=args.provider,
            model=args.model,
            effort=args.effort,
            review_effort=args.review_effort,
            predict_only=args.predict_only,
            workers=args.workers,
        )
    if args.operation == "verify":
        if not (root / "complete.json").is_file():
            raise ValueError("incomplete queue")

        def missing(*args):
            raise ValueError("missing receipts")

        print(json.dumps(Coordinator(root).phases(missing)))
    else:
        print(json.dumps(status(root)))
