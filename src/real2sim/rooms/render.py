"""Calibrated previews and frozen room review bundles."""

import subprocess

import numpy as np

from real2sim import engine
from real2sim.inputs.arkit.geometry import verify_room
from real2sim.inputs.posed import camera, read_capture

from .brief import rotation


def plan(info, design, draft, keys=None):
    room = info["source"]["video_id"]
    if design["id"] != room or type(design["seen_all"]) is not bool:
        raise ValueError(
            "Design belongs to another capture or missing exposure history"
        )
    views = []
    for f in info["frames"]:
        role = "reference" if design["seen_all"] else f["role"]
        if draft and role == "check":
            continue
        views.append(dict(camera(f), role=role, rotation=rotation(f)))
    known = {v["key"] for v in views if v["role"] == "reference"}
    if not draft:
        if (
            keys
            or not design["place_light"].strip()
            or not design["must_have"]
            or not all(isinstance(t, str) and t.strip() for t in design["must_have"])
        ):
            raise ValueError(
                "Freeze all views together with light and a must-have checklist"
            )
        if any(
            not isinstance(design["objects"].get(k), list)
            or not design["objects"][k]
            or not all(
                isinstance(item, str) and item.strip() for item in design["objects"][k]
            )
            for k in known
        ):
            raise ValueError("List the observed contents for every reference")
        if not {"novel_wide", "novel_detail"} <= {v["key"] for v in design["novel"]}:
            raise ValueError("Supply wide and detail cameras")
    if not draft and set(design["objects"]) != known:
        raise ValueError("Reference inventory does not match camera selection")
    poses = [f["c2w_blender"] for f in info["frames"]]
    for f in design["novel"]:
        value = camera(f)
        if f["key"] in {v["key"] for v in info["frames"]} or any(
            np.allclose(value["c2w_blender"], p, atol=1e-6) for p in poses
        ):
            raise ValueError("Novel poses and keys must differ from all other cameras")
        poses.append(value["c2w_blender"])
        views.append(dict(value, role="novel", rotation=0))
    available = {v["key"] for v in views}
    if len(available) != len(views) or (
        keys and (len(keys) != len(set(keys)) or not set(keys) <= available)
    ):
        raise ValueError("Unknown, withheld or duplicate camera")
    gains = design["exposure_ev"]
    if not set(gains) <= known or any(
        not -2 <= float(ev) <= 2 for ev in gains.values()
    ):
        raise ValueError(
            "Only bounded whole-frame compensation on seen views is allowed"
        )
    for f in views:
        f["ev"] = float(gains.get(f["key"], 0))
    return {
        "id": room,
        "draft": draft,
        "width": 768 if draft else 2160,
        "samples": 16 if draft else 288,
        "frames": [f for f in views if not keys or f["key"] in keys],
    }


def render(capture, blend, design_path, out, gpu, draft, keys):
    info = read_capture(capture)
    design = engine.read(design_path)
    job = plan(info, design, draft, keys)
    out.mkdir(parents=True)
    return execute(capture, blend, out, gpu, info, design, job)


def execute(capture, blend, out, gpu, info, design, job):
    draft = job["draft"]
    (out / "work").mkdir()
    engine.write(out / "design.json", design)
    engine.write(out / "plan.json", job)
    if capture and not draft:
        verify_room(capture, blend, out / "geometry", seen_all=design["seen_all"])
    backend = engine.BASE / "backends/blender"
    engine.blender(
        out,
        "cycles",
        "--disable-autoexec",
        "--python",
        backend / "room_render.py",
        "--",
        blend,
        out,
        gpu=gpu,
    )
    raw = [out / "work" / f"{i}.npy" for i, _ in enumerate(job["frames"])]
    if job.get("animated"):
        raw = ["--demo", out]
    else:
        raw.insert(0, engine.REPO / "third_party/vtt/camera.py")
    with (out / "work/camera.log").open("x") as log:
        subprocess.run(
            [
                "/bin/bash",
                backend / "room_sensor.sh",
                *raw,
            ],
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    from real2sim.viewer.room import report

    return report(capture, out, info, design, job)
