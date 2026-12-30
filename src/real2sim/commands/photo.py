"""Non-destructive visual studies of frozen Pick scenes."""

import subprocess
from pathlib import Path

from real2sim import engine
from real2sim.geometry.batch import catalog
from real2sim.pick_library import COLLECTION, root


def register(sub):
    group = sub.add_parser("photo", help="Matched visual studies of released assets")
    actions = group.add_subparsers(dest="action", required=True)
    for name in ("camera", "compare"):
        proof = actions.add_parser(
            name,
            help="Develop EXRs" if name == "camera" else "Validate and build a viewer",
        )
        proof.add_argument("output", type=Path)
        proof.add_argument("--scenes", nargs="+", required=True)
        for variant in ("base", "surface", "detail"):
            proof.add_argument("--" + variant, type=Path, required=True)
        if name == "camera":
            proof.add_argument("--gain", type=float, default=0.79)
        else:
            proof.add_argument("--camera", type=Path, required=True)
            proof.add_argument("--review", type=Path)
            proof.add_argument(
                "--compact", action="store_true", help="Smaller portable JPEG viewer"
            )
    render = actions.add_parser("cycles", help="Build a separate Cycles study")
    render.add_argument("scene")
    render.add_argument("output", type=Path)
    render.add_argument(
        "--variant", choices=["base", "surface", "detail"], required=True
    )
    render.add_argument("--width", type=int, default=1600)
    render.add_argument("--samples", type=int, default=96)
    render.add_argument("--profile", type=Path)
    render.add_argument("--gpu", type=int, required=True)
    inspect = actions.add_parser("x5", help="Inspect a study with the original X5 rig")
    inspect.add_argument("output", type=Path)
    inspect.add_argument("--gpu", type=int, required=True)
    inspect.add_argument("--attempt", type=int, default=1)


def scene_row(scene):
    return catalog(root(), [COLLECTION], [scene])[scene]


def execute(args):
    out = args.output.resolve()
    if engine.OUTPUT.resolve() not in out.parents or getattr(args, "gpu", 0) < 0:
        raise ValueError("Use an exp_output subdirectory and a nonnegative GPU")
    if args.action in ("camera", "compare"):
        from real2sim.harness.photo import compare, groups

        rows = groups(args)
        if args.action == "compare":
            compare(args, rows)
        else:
            develop(out, rows, args.gain)
        return
    if args.action == "x5":
        study = engine.read(out / "study.json")
        row = scene_row(study["id"])
        if row != {k: study[k] for k in row}:
            raise ValueError("Stale release")
        if args.attempt < 1 or (out / "preview").exists():
            raise ValueError(
                "Use a fresh study or retry a failed launch before capture"
            )
        slot = "x5" if args.attempt == 1 else f"x5-{args.attempt}"
        engine.kit(out, slot, args.gpu, "photo.py")
        return
    row = scene_row(args.scene)
    if args.width < 320 or args.width % 8 or args.samples < 1:
        raise ValueError("Width must be a multiple of 8 >= 320 and samples positive")
    profile = engine.read(args.profile) if args.profile else {}
    validate_profile(profile, row["expected"], args.variant)
    study = dict(
        row,
        variant=args.variant,
        width=args.width,
        samples=args.samples,
        profile=profile,
        endpoint="visual",
        task_verified=False,
    )
    out.mkdir(parents=True, exist_ok=False)
    (out / "work").mkdir()
    engine.write(out / "study.json", study)
    if args.variant == "detail" and ("print" in profile or "labels" in profile):
        printed_stock(profile.get("print", []) + profile.get("labels", []), out)
    engine.blender(
        out,
        "cycles",
        "--disable-autoexec",
        Path(row["source"]) / "world/environment.blend",
        "-P",
        engine.BASE / "backends/blender/photo.py",
        "--",
        out,
        gpu=args.gpu,
    )
    print(out)


def printed_stock(cards, out):
    """Generate local artwork only from the explicit text in the study profile."""
    from random import Random

    import numpy as np
    from PIL import Image, ImageDraw, ImageFont

    for i, card in enumerate(cards):
        rng = Random(421 + i)
        image = Image.new("RGB", (570, 800), card.get("paper", "#efede3"))
        draw = ImageDraw.Draw(image)
        for j, line in enumerate(card["lines"]):
            font = ImageFont.load_default(size=46 if j == 0 else 34)
            draw.text((285, 64 + j * 50), line, font=font, anchor="mm", fill="#393639")
        draw.line((47, 99, 523, 99), fill="#595451", width=3)
        x = 105
        while x < 465:
            width = rng.randint(1, 6)
            draw.rectangle((x, 650, x + width, 726), fill="#383534")
            x += width + rng.randint(2, 5)
        draw.text(
            (285, 755),
            "8 3 4   1 0 0 2   4 2 1",
            anchor="mm",
            font=ImageFont.load_default(size=21),
            fill="#494343",
        )
        pix = np.asarray(image) + np.random.default_rng(i).normal(0, 4, (800, 570, 1))
        Image.fromarray(pix.clip(0, 255).astype("uint8")).save(out / f"print{i}.png")


def develop(out, rows, gain):
    if not 0 < gain <= 4:
        raise ValueError("Invalid exposure")
    out.mkdir(parents=True, exist_ok=False)
    jobs = []
    for key, cases in rows.items():
        for variant, path in cases.items():
            for name in ("wide", "close"):
                jobs.append(
                    {
                        "src": str(path / (name + ".exr")),
                        "gain": gain,
                        "seed": 41,
                        "dest": str(out / f"{key}-{variant}-{name}.png"),
                    }
                )
    engine.write(out / "jobs.json", jobs)
    subprocess.run(
        [
            "/bin/bash",
            engine.BASE / "backends/blender/photo_camera.sh",
            out / "jobs.json",
        ],
        check=True,
    )


def validate_profile(profile, inventory, variant):
    """Limit named views to the output schema and additions to the released inventory."""
    views = profile.get("views", {})
    if set(views) - {"wide", "close"}:
        raise ValueError("Use wide and close view names")
    for eye, target, lens, stop in views.values():
        if len(eye) != 3 or len(target) != 3 or eye == target or lens <= 0 or stop <= 0:
            raise ValueError("Invalid camera geometry")
    if not 0 <= profile.get("strength", 1) <= 2:
        raise ValueError("Invalid finish strength")
    targets = set(profile.get("micro", {})) | set(profile.get("seal", []))
    targets.update(c["target"] for c in profile.get("labels", []))
    if "focus" in profile:
        targets.add(profile["focus"])
    if targets - set(inventory):
        raise ValueError("Target not in published inventory")
    if set(profile.get("micro", {}).values()) - {"dew", "pore", "fiber", "dust"}:
        raise ValueError("Unknown microdetail")
    if variant == "detail" and not any(
        profile.get(k)
        for k in ("micro", "labels", "seal", "scuffs", "rings", "print", "shade")
    ):
        raise ValueError("Detail requires at least one explicit component")
