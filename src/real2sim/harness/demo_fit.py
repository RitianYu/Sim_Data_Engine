"""Checks the evidence and clocks of a Codex-authored reconstruction.

These checks never sign a scene or release a physical episode. An observed
landmark may have participated in fitting; its residual is not a test error.
"""

import re
from pathlib import Path

import numpy as np
from PIL import Image

from real2sim.assets.factory import checksum
from real2sim.engine import read, status, write
from real2sim.inputs.video import clock, verify_packet
from real2sim.schemas.scene import check

from . import study
from .realism import text


def vector(item, n):
    check(
        isinstance(item, list)
        and len(item) == n
        and all(type(x) in (int, float) and np.isfinite(x) for x in item),
        f"Expected {n} finite coordinates",
    )
    return np.asarray(item, float)


def check_clock(source, render):
    check(source["frames"] == render["frames"], "Source and render frame counts differ")
    delta = np.abs(np.subtract(source["time_s"], render["time_s"]))
    check(delta.max() <= 0.001, "Mismatched presentation timestamps")
    w, h = source["size_wh"]
    rw, rh = render["size_wh"]
    check(abs(w / h - rw / rh) < 0.002, "Source and render aspect ratios differ")
    return float(delta.max())


def residuals(data, source):
    """Estimate fit error in pixels at original resolution, only on visible anchors."""
    labels = data["labels"]
    check(
        text(data.get("method"))
        and isinstance(data.get("limitations"), list)
        and data["limitations"]
        and all(map(text, data["limitations"])),
        "Document reconstruction method and limitations",
    )
    check(
        isinstance(labels, dict)
        and labels
        and all(
            re.fullmatch("[a-zA-Z][a-zA-Z0-9_]*", k) and text(v)
            for k, v in labels.items()
        ),
        "Invalid landmark labels",
    )
    w, h = source["size_wh"]
    count = source["frames"]
    errors = {k: [] for k in labels}
    offsets = []
    check(
        isinstance(data["frames"], list) and len(data["frames"]) == count,
        "Missing trajectory frames",
    )
    for i, row in enumerate(data["frames"]):
        check(
            type(row["frame"]) is int
            and row["frame"] == i
            and row["points"].keys() == labels.keys(),
            "Frame order or track mismatch",
        )
        positions = []
        for k, pt in row["points"].items():
            positions.append(vector(pt["xyz"], 3))
            if "joints_m" in pt:
                joints = np.array([vector(v, 3) for v in pt["joints_m"]])
                check(
                    len(joints) >= 2
                    and np.linalg.norm(joints[-1] - positions[-1]) < 0.0001,
                    "Endpoint differs from the final chain landmark",
                )
            if "opening_m" in pt:
                check(vector([pt["opening_m"]], 1)[0] >= 0, "Negative opening")
            predicted = vector(pt["uv"], 2)
            if pt["observed"] is not None:
                uv = vector(pt["observed"], 2)
                check(
                    (uv >= 0).all() and uv[0] < w and uv[1] < h,
                    f"Observation outside source at frame {i}, {k}",
                )
                errors[k].append(float(np.linalg.norm(uv - predicted)))
        offsets.append(positions)
    check(np.ptp(offsets, axis=0).max() > 1e-5, "No reconstructed movement")
    events = data["events"]
    check(isinstance(events, list) and events, "Document interaction events")
    previous = -1
    for event in events:
        idx = event["frame"]
        check(
            type(idx) is int
            and previous <= idx < count
            and idx >= 0
            and text(event["label"]),
            "Expected ordered, in-range event frames",
        )
        previous = idx
    check(
        any(len(v) >= 2 for v in errors.values()),
        "Record visible landmarks at multiple frames",
    )
    return {
        k: {
            "n": len(v),
            "median_px": round(float(np.median(v)), 2),
            "p90_px": round(float(np.percentile(v, 90)), 2),
        }
        if v
        else {"n": 0}
        for k, v in errors.items()
    }


def evaluate(packet, take):
    spec = verify_packet(packet)
    paths = [
        take / f for f in ("replica.mp4", "tracks.json", "novel.jpg", "scene.blend")
    ]
    movie, trace, novel, project = paths
    check(
        all(p.is_file() and p.stat().st_size for p in paths),
        "Missing reconstruction asset",
    )
    sha = spec["evidence"][spec["video"]]
    data = read(trace)
    check(data.get("video_sha256") == sha, "Wrong source video for these tracks")
    check(checksum(movie) != sha, "Original video cannot be the render")
    with Image.open(novel, formats=["JPEG"]) as image:
        image.load()
    with project.open("rb") as f:
        check(
            f.read(7).startswith((b"BLENDER", b"\x28\xb5\x2f\xfd", b"\x1f\x8b")),
            "Expected a Blender project",
        )
    source = spec["clock"]
    render = clock(movie)
    deviation = check_clock(source, render)
    from .demo_contacts import inspect

    probes, extra = inspect(take, data)
    return {
        "probes": probes,
        "frames": source["frames"],
        "render_wh": render["size_wh"],
        "max_clock_error_s": deviation,
        "fit_px": residuals(data, source),
    }, paths + extra


def master_evidence(master, packet, take):
    from . import demo_render, visual

    plan = demo_render.master_plan(packet, master)
    stamp = read(take / "status.json")
    manifest = read(take / "render.json")
    outputs = study.snapshot(take / n for n in
                             ("scene.blend", "replica.mp4", "tracks.json", "novel.jpg"))
    check(stamp["stage"] == "render_complete" and stamp["preview"] is False
          and checksum(take / "render.json") == stamp["receipt"]
          and manifest == dict(standard=study.STANDARD, preview=False,
                               packet=checksum(packet / "demo.json"), master=visual.receipt(master),
                               samples=plan["samples"], sensor="vtt.calibrated", outputs=outputs),
          "Only a verified master render may enter film review")
    check(checksum(take / "scene.blend") == checksum(master / "room.blend"),
          "Different animated master")
    return [master / n for n in ("release.json", "assessment.json", "visual.json")] + [
        take / "status.json", take / "render.json"]


def sample_indices(packet, take):
    spec = read(packet / "demo.json")
    events = read(take / "tracks.json")["events"]
    return sorted(set(spec["keyframes"]).union(e["frame"] for e in events))


def stills(out, indices):
    return [out / side / f"{j:04d}.png"
            for side in ("source", "render") for j in range(len(indices))]


def bind(packet, take, title, out, *, master=None):
    """Create a pending review, or an expressly non-signable diagnostic."""
    from real2sim.inputs.video import ffmpeg

    study.fresh(out)
    check(text(title), "Missing reconstruction title")
    metrics, files = evaluate(packet, take)
    indices = sample_indices(packet, take)
    if master:
        files.extend(master_evidence(master, packet, take))
    out.mkdir(parents=True)
    if master:
        expr = "+".join(f"eq(n\\,{i})" for i in indices)
        for side, movie in [("source", read(packet / "demo.json")["video"]),
                            ("render", take / "replica.mp4")]:
            (out / side).mkdir()
            ffmpeg(movie, "-vf", "select=" + expr, "-fps_mode", "passthrough",
                   "-start_number", 0, out / side / "%04d.png")
        files.extend(stills(out, indices))
    data = {
        "version": 2, "title": title, "master": str(master) if master else None,
        "artist": read(packet / "author/study.json")["artist"],
        "packet": str(packet), "take": str(take), "indices": indices,
        "inputs": study.snapshot([*files, packet / "demo.json"]),
        "metrics": metrics, "task_verified": False, "sft_eligible": False,
    }
    write(out / "fit.json", data)
    status(out, "review_required" if master else "preview", through="replay",
           receipt=checksum(out / "fit.json"), task_verified=False)
    return dict(metrics, visual_approved=False,
                next="critique-form" if master else "demo-report --preview")


def verified(root):
    """Check files for preview or review. This is never a release decision."""
    stamp = read(root / "status.json")
    data = read(root / "fit.json")
    check(data["task_verified"] is False and data["sft_eligible"] is False,
          "Visual fits cannot certify physical execution")
    study.confirm(data["inputs"])
    packet, take = Path(data["packet"]), Path(data["take"])
    metrics, paths = evaluate(packet, take)
    if data["version"] == 2:
        check(data["artist"] == read(packet / "author/study.json")["artist"]
              and data["indices"] == sample_indices(packet, take), "Changed review subjects")
        if data["master"]:
            paths.extend(master_evidence(Path(data["master"]), packet, take))
            paths.extend(stills(root, data["indices"]))
        else:
            check(stamp["stage"] == "preview", "Missing approved master")
    else:
        check(data["version"] == 1 and stamp["stage"] == "demo_fit"
              and "master" not in data, "Unsupported diagnostic")
    if stamp["stage"] in ("preview", "demo_fit", "review_required"):
        check(stamp["receipt"] == checksum(root / "fit.json"), "Altered fit")
    check(metrics == data["metrics"]
          and study.snapshot([*paths, packet / "demo.json"]) == data["inputs"],
          "Different project, video, or reconstruction evidence")
    return data


def review_views(root):
    data = verified(root)
    check(data.get("master"), "A preview cannot receive visual sign-off")
    master = Path(data["master"])
    images = {f"video_{i:06d}": root / "render" / f"{j:04d}.png"
              for j, i in enumerate(data["indices"])}
    for j, view in enumerate(read(master / "plan.json")["frames"]):
        images["master_" + view["key"]] = master / "work" / f"{j}.png"
    return images, [*read(master / "design.json")["must_have"],
                    "Movement, occlusion and contact continuity",
                    "Encoded replay versus full quality master stills"]
