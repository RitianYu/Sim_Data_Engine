"""Equal-encoding paired views, optical diagnostics and standalone review."""

import base64
import io
import json

import numpy as np
from PIL import Image

from real2sim import engine
from real2sim.inputs.arkit.geometry import depth_samples

from .appearance import compare


def encoded(image, angle=0):
    out = io.BytesIO()
    image.convert("RGB").rotate(angle, expand=True).save(
        out, "JPEG", quality=94, subsampling=0
    )
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def heat(capture, info, v, predicted):
    truth, pred, good = depth_samples(capture, info, v, np.load(predicted))
    valid = good & (pred > 0.05)
    error = np.abs(pred - truth)
    colors = np.full((*valid.shape, 3), [33, 36, 42], dtype=np.uint8)
    colors[good] = [126, 128, 135]
    for limit, color in [
        (np.inf, [209, 71, 48]),
        (0.15, [244, 180, 76]),
        (0.05, [70, 163, 162]),
        (0.02, [16, 86, 96]),
    ]:
        colors[valid & (error < limit)] = color
    return Image.fromarray(colors)


def report(capture, out, info, design, job):
    images = []
    rows = []
    references = {f["key"]: (j, f) for j, f in enumerate(info["frames"])}
    geom = out / "geometry"
    metrics = (
        None
        if job["draft"] or not capture
        else engine.read(geom / "metrics.json")["frames"]
    )
    for i, v in enumerate(job["frames"]):
        work = out / "work"
        photo = work / f"{i}.png"
        angle = v["rotation"]
        row = {
            "key": v["key"],
            "role": v["role"],
            "camera": engine.read(work / f"{i}.json"),
        }
        if row["camera"]["key"] != v["key"]:
            raise ValueError("Render metadata does not match camera")
        with Image.open(photo) as rgb:
            pair = {"render": encoded(rgb, angle)}
            size = rgb.size
        if v["role"] != "novel":
            j, f = references[v["key"]]
            src = capture / f["rgb"] if capture else f["file"]
            with Image.open(src) as im:
                pair["reference"] = encoded(
                    im.convert("RGB").resize(size, Image.Resampling.LANCZOS), angle
                )
            diff = work / f"{i}-diff.png"
            row["appearance"] = compare(src, photo, diff, angle)
            with Image.open(diff) as d:
                pair["difference"] = encoded(d)
            if metrics:
                m = metrics[j]
                if m["key"] != v["key"]:
                    raise ValueError("Depth report does not match camera")
                row["measurement"] = dict(m, role=v["role"])
                if m["depth_samples"]:
                    pair["heat"] = encoded(
                        heat(capture, info, f, geom / f"{j}.npy").resize(
                            size, Image.Resampling.NEAREST
                        ),
                        angle,
                    )
        rows.append(row)
        images.append(pair)
    review = {
        "id": job["id"],
        "draft": job["draft"],
        "frames": rows,
        "must_have": design["must_have"],
        "scene_verified": False,
        "task_verified": False,
        "blind_votes": None,
        "status": "draft" if job["draft"] else "review_required",
    }
    engine.write(out / "review.json", review)
    payload = json.dumps(
        dict(review, images=images), ensure_ascii=False, allow_nan=False
    ).replace("<", "\\u003c")
    page = engine.BASE / "viewer/room.html"
    path = out / "review.html"
    path.write_text(page.read_text().replace("/*PAYLOAD*/", payload))
    return path
