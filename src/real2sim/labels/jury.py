"""Blind review bundle. Accessible only downstream of sealed annotation files."""

import base64
import io
from pathlib import Path

from PIL import Image

from real2sim.motion.io import read, turn, write
from real2sim.motion.protocol import CAMERAS
from real2sim.motion.verify import check

from .author import frozen, verify_inputs


def views(d):
    images = []
    for c in CAMERAS:
        with Image.open(d / ("cam_" + c + ".png")) as im:
            b = io.BytesIO()
            im.resize((320, 240)).save(b, format="JPEG", quality=85)
            images.append(
                "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
            )
    return images


def prepare(folder, out):
    """Separate state and observations from the command and the published text."""
    idx, pairs = frozen(folder)
    check(
        idx["mode"] == "teacher" or idx["policy"] == "reconcile",
        "final labels required",
    )
    verify_inputs(folder)
    root = Path(idx["source"]) / "run"
    out.mkdir(parents=True)
    initial = read(turn(root, 0) / "obs.json")["state"]
    previous = None
    last_images = []
    last_action = None
    next_images = views(turn(root, 0))
    sequence = []
    for i, pair in enumerate(pairs):
        d = turn(root, i)
        images = next_images
        next_images = views(turn(root, i + 1))
        state = read(d / "obs.json")["state"]
        write(
            out / f"observations/{i:04}.json",
            dict(
                t=i,
                initial=initial,
                previous=previous,
                state=state,
                images=images,
                last_action=last_action,
                last_images=last_images,
            ),
            exclusive=True,
        )
        last_action = read(d / "decision.json")["action"]
        record = dict(
            t=i, command=last_action, compact=pair["compact"], detailed=pair["detailed"]
        )
        write(out / f"labels/{i:04}.json", record, exclusive=True)
        # This post-action material never goes to the annotator or the training loader.
        write(
            out / f"feedback/{i:04}.json",
            dict(
                t=i,
                expected_feedback=pair["expected_feedback"],
                after=read(turn(root, i + 1) / "obs.json")["state"],
                images=next_images,
            ),
            exclusive=True,
        )
        sequence.append(record)
        previous, last_images = state, images
    write(out / "sequence.json", sequence, exclusive=True)
