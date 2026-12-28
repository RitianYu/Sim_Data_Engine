"""Recheck and retain the evidence behind each object-frame grasp."""

import hashlib
import shutil
from pathlib import Path

import numpy as np
from PIL import Image

from real2sim.motion.io import read, turn, write

from .contact_series import verify_repeat
from .review import measure_motion
from .stock import base_object, matrix, project

CAMERAS = ("head", "left_wrist", "right_wrist")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def contact_gate(rec, score, series):
    require(
        rec["geometry_and_task_pass"]
        and not rec["stopped"]
        and score["status"] == "passed",
        "unqualified trial",
    )
    for t in ("task", "extended"):
        require(rec[t]["passed"] and all(rec[t]["gates"].values()), "task failed")
    require(
        0 <= score["relative_mm"] <= 5 and 0 <= score["relative_deg"] <= 10,
        "object motion",
    )
    frames = rec["keyframes"]
    first = frames["step_" + str(rec["close_step"])]["step"]
    last = frames["hold_1250"]["step"]
    require(
        series.ndim == 2 and series.shape[1] == 6 and np.isfinite(series).all(),
        "invalid series",
    )
    a = series[series[:, 0] >= first]
    require(
        len(a) > 1250 and np.array_equal(a[:, 0], np.arange(first, last + 1)),
        "missing tick",
    )
    w = rec["windows"]
    require(
        len(a) == w["all"]["samples"] and w["postroll"]["samples"] == 1250,
        "wrong window",
    )
    peak = np.abs(a[:, 4:]).max()
    rate = float(np.mean((a[-1250:, 1:3] == 1).all(axis=1)))
    require(
        peak <= 1
        and rate >= 0.90
        and not w["all"]["exceed_frames"]
        and abs(peak - score["peak"]) <= 0.00011
        and score["peak"] == w["all"]["max_mm"]
        and np.isclose(rate, score["rate"])
        and np.isclose(rate, w["postroll"]["contact_fraction"]),
        "bad visual contact",
    )
    for step in ("hold_250", "hold_1250"):
        require(frames[step]["lift_mm"] >= 55, "insufficient lift")


def certify(root, trial, output):
    lib = Path(read(root / "destination.json")["root"])
    origin = read(trial / "origin.json")
    k, o = origin["scene"], origin["object"]
    name = Path(read(root / "input.json")[k]["source"]).name
    folder = lib / "scenes" / name
    src = read(folder / "source.json")
    require(
        trial.resolve().is_relative_to(root)
        and not (lib / "RELEASE.json").exists()
        and (src["id"], src["build"], src["settle"])
        == (k, origin["path"], origin["settle"]),
        "wrong build",
    )
    obj = read(folder / "build.json")["objects"][o]
    pose = read(trial / "pose.json")
    score = read(trial / "score.json")
    end = read(trial / "outcome.json")
    n = score["steps"]
    arm = score["arm"]
    audit = read(trial / "audit/assessment.json")
    rec = audit["replanned"]
    run = trial / "run"
    cfg = read(run / "session.json")
    require(
        obj["candidate"]
        and pose["version"] == obj["version"]
        and pose["arm"] == arm == rec["arm"]
        and pose["object"] == rec["target"] == o
        and pose["scene"] == k
        and cfg["scene"] == src["build"]
        and cfg["planner"] == "curobo"
        and cfg["replan"]["previous"] == src["settle"]
        and cfg["operation"]["target"] == o
        and audit["source"] == str(run)
        and audit["previous"] == src["settle"]
        and len(audit["actions"]) == n
        and all(end[i] == v for i, v in score.items()),
        "unbound evidence",
    )
    contact_gate(
        rec, score, np.loadtxt(trial / "audit/replanned.csv", delimiter=",", skiprows=1)
    )
    require(
        all(score[i] == v for i, v in measure_motion(run, rec, n).items()),
        "changed motion",
    )
    verify_repeat(run, trial / "repeat", n)
    require(
        read(trial / "repeat/verified.json") == {"independent": True, "steps": n},
        "missing replay",
    )
    names = read(folder / "scene/bodies.json")
    cal = read(folder / "scene/calibration.json")
    g = read(run / "work/planning.json")["grasp"]
    with (
        np.load(folder / "scene/settle/raw.npz") as z,
        np.load(run / "settle/states.npz") as a,
    ):
        require(
            all(np.array_equal(a[i], z[i]) for i in ("xpos", "xquat", "qpos")),
            "different settle",
        )
        t = base_object(z, names, o, cal)
        require(
            np.allclose(project(pose, t, obj["version"]), matrix(g))
            and all(
                g.get(f) == pose.get(f)
                for f in (
                    "span_m",
                    "reach_m",
                    "vertical",
                    "rise_m",
                    "withdraw_m",
                    "max_step_m",
                    "entry_base_m",
                    "shelf_exit_m",
                )
            ),
            "pose mismatch",
        )
    place = lib / "proofs" / k / o
    # Never overwrite previous evidence. Keep partial files separate.
    temp = place.with_name("." + o + "-" + output.parent.name)
    temp.mkdir(parents=True)
    frames = read(trial / "views/frames.json")
    indices = [f"step_{i}" for i in range(n + 1)] + [
        "hold_125",
        "hold_250",
        "hold_1250",
    ]
    require(
        [v["index"] for v in frames] == indices
        and read(trial / "views/checked.json")
        == {"frames": n + 4, "images": 3 * (n + 4), "spp": 16},
        "incomplete render",
    )
    timeline = []
    for i, v in enumerate(frames):
        path = turn(trial / "views", i)
        snap = rec["keyframes"][v["index"]]
        render = read(path / "frame.json")
        settings = render["settings"]
        require(
            render["step"] == v["step"] == snap["step"]
            and v["source"] == str(run)
            and settings["/rtx/rendermode"] == "PathTracing"
            and settings["/rtx/pathtracing/totalSpp"] == 16
            and settings["/rtx/pathtracing/maxBounces"] == 6
            and len(render["cameras"]) == 3
            and render["camera_error"] < 1e-4,
            "render mismatch",
        )
        images = {}
        for cam in CAMERAS:
            a = path / ("cam_" + cam + ".png")
            dest = temp / (str(i) + "_" + cam + ".png")
            shutil.copyfile(a, dest)
            with Image.open(dest) as im:
                require(
                    im.size == (640, 480) and im.format == "PNG", "image dimensions"
                )
                im.load()
                require(
                    max(b - a for a, b in im.convert("RGB").getextrema()) > 15,
                    "blank render",
                )
            images[cam] = sha(dest)
        row = dict(
            index=v["index"], **snap, images=images, camera_error=render["camera_error"]
        )
        if i <= n:
            obs = read(turn(run, i) / "obs.json")
            require(obs["step"] == v["step"], "RGB/state sync")
            row["state"] = obs["state"]
        if i < n:
            action = read(turn(run, i) / "command.json")["action"]
            result = read(turn(run, i) / "result.json")
            require(
                action == audit["actions"][i]
                and result["start"] == v["step"]
                and result["end"] == frames[i + 1]["step"],
                "control mismatch",
            )
            row.update(action=action, result=result["outcome"])
        timeline.append(row)
    shutil.copyfile(trial / "audit/replanned.csv", temp / "contact.csv")
    proof = {
        "score": score,
        "raw": str(trial),
        "timeline": timeline,
        "pose": pose,
        "contact_sha256": sha(temp / "contact.csv"),
        "windows": rec["windows"],
        "task": rec["task"],
        "extended": rec["extended"],
        "close": rec["close_step"],
        "exact_replay": True,
        "render": {"spp": 16, "bounces": 6},
    }
    write(temp / "proof.json", proof, exclusive=True)
    temp.rename(place)
    write(
        output / "receipt.json",
        {
            "status": "verified",
            "object": o,
            "proof": str(place),
            "sha256": sha(place / "proof.json"),
        },
        exclusive=True,
    )
