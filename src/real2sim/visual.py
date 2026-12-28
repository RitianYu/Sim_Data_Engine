"""Visual-only inspection. No simulation or dataset acceptance is implied."""

import json
from pathlib import Path

import numpy as np
from PIL import Image

from .robots.x5 import CAMERAS
from .scenes.checks import checked_scene, digest
from .schemas.scene import check
from .tasks import plugin


def validate_preview(folder):
    bundle = checked_scene(folder)
    info = json.loads((folder / "preview/settings.json").read_text())
    check(
        info["engine"] == "CYCLES" and info["quality"] in ("draft", "final"),
        "Invalid visual render",
    )
    photos = info["images"]
    check(
        [k for k in photos if photos[k]["role"] == "sensor"] == list(CAMERAS)
        and "review_room" in photos,
        "Missing review or sensor view",
    )
    visible = photos["cam_head"]["visibility"]["first_hits"]
    for name in (bundle.spec["target"], bundle.spec["container"]):
        check(visible.get(name, 0) > 0, f"{name} not visible from cam_head")
    files = ["work/visual.json", "preview/settings.json"]
    stats = {}
    for name, values in photos.items():
        check(
            name in CAMERAS or (name.startswith("review_") and name.isidentifier()),
            "Invalid camera name",
        )
        path = f"preview/{name}.png"
        files.append(path)
        with Image.open(folder / path) as im:
            check(
                im.format == "PNG"
                and im.mode == "RGB"
                and list(im.size) == values["size_wh"],
                "Invalid preview image",
            )
            if name in CAMERAS:
                check(im.size == (640, 480), "Changed camera resolution")
            light = np.asarray(im.convert("L"))
            check(float(light.std()) > 3, f"Blank render {name}")
            stats[name] = dict(
                mean=float(light.mean()),
                dark_fraction=float((light <= 3).mean()),
                clipped_fraction=float((light >= 252).mean()),
            )
    recipe = plugin(bundle.spec["task"], "recipe")
    inspection = (
        recipe.inspect_visual(folder, bundle)
        if hasattr(recipe, "inspect_visual")
        else {}
    )
    return dict(
        quality=info["quality"],
        images=stats,
        checks=inspection,
        files=digest(folder, files),
    )


def preview(folder, gpu, quality):
    from .engine import blender, status, write

    checked_scene(folder)
    dest = folder / "preview"
    dest.mkdir(exist_ok=False)
    status(folder, "visual_rendering", quality=quality, gpu=gpu)
    blender(
        folder,
        "preview",
        folder / "scene/scene.blend",
        "--python",
        Path(__file__).parent / "backends/blender/preview.py",
        "--",
        folder,
        quality,
        gpu=gpu,
    )
    write(dest / "checks.json", validate_preview(folder))
    status(folder, "visual_review", quality=quality)


def review(folder, decision, notes):
    from .engine import read, write, status

    dest = folder / "preview"
    check(
        not (dest / "review.json").exists()
        and read(folder / "status.json")["stage"] == "visual_review",
        "Expected pending review",
    )
    check(
        decision in ("accept", "revise") and notes.strip(),
        "Provide decision and concrete visual observations",
    )
    actual = validate_preview(folder)
    check(actual == read(dest / "checks.json"), "Stale visual evidence")
    write(
        dest / "review.json",
        dict(
            decision=decision,
            notes=notes,
            checks=digest(folder, ["preview/checks.json"]),
        ),
    )
    status(
        folder,
        "visual_accepted" if decision == "accept" else "visual_revision_requested",
    )


def review_record(folder):
    """Check stored evidence without interpreting past revisions using today's design assumptions."""
    from .engine import read

    checked_scene(folder)
    decision = read(folder / "preview/review.json")
    check(
        decision["checks"] == digest(folder, ["preview/checks.json"]),
        "Changed review evidence",
    )
    data = read(folder / "preview/checks.json")
    names = list(data["images"])
    check(
        all(
            n in CAMERAS or (n.startswith("review_") and n.isidentifier())
            for n in names
        ),
        "Invalid image name",
    )
    files = ["work/visual.json", "preview/settings.json"] + [
        f"preview/{n}.png" for n in names
    ]
    check(data["files"] == digest(folder, files), "Rendered evidence changed")
    return decision, data


def verify_visual(folder):
    decision, checks = review_record(folder)
    check(
        decision["decision"] == "accept" and decision["notes"].strip(),
        "No visual acceptance",
    )
    check(checks == validate_preview(folder), "Visual checks changed")
    return dict(
        stage="visual",
        decision="accept",
        quality=checks["quality"],
        views=list(checks["images"]),
        design=checks["checks"],
    )
