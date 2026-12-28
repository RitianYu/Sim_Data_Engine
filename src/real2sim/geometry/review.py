"""Compare two independently verified trajectories, aligning semantic events."""

import csv
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from real2sim.motion.io import read, turn

from .bundle import encode, metrics
from .poses import reference
from .render import cases
from .replan import checked
from .trial import output_dir


def relative_metrics(data, idx, hand, n):
    """Largest target change relative to link6 since grip completion, diagnostic only."""
    from scipy.spatial.transform import Rotation

    if n < 2 or n > len(data["t"]):
        raise ValueError("invalid closed window")

    def rot(index):
        return Rotation.from_quat(np.roll(data["xquat"][-n:, index], -1, axis=1))

    inv = rot(hand).inv()
    delta = inv.apply(data["xpos"][-n:, idx] - data["xpos"][-n:, hand])
    att = inv * rot(idx)
    deg = np.rad2deg((att[0].inv() * att).magnitude())
    dist = 1000 * np.linalg.norm(delta - delta[0], axis=1)
    return {
        "relative_mm": round(float(dist.max()), 4),
        "relative_deg": round(float(deg.max()), 4),
    }


def measure_motion(root, rec, n):
    from real2sim.tasks.trace import trace

    cfg = read(root / "session.json")
    names = read(Path(cfg["scene"]) / "scene/bodies.json")
    a, _ = trace(root, n, 1250)
    return relative_metrics(
        a,
        names.index(rec["target"]),
        names.index(rec["arm"] + "_link6"),
        rec["windows"]["all"]["samples"],
    )


def alignment(a, b):
    """Preserve the actual endpoints and both independent action counts."""

    def axis(n, close, reach, rise):
        if not 1 < close < n:
            raise ValueError("missing reach, close or lift")
        seq = [round(i * (close - 1) / reach) for i in range(reach + 1)]
        seq += [close + round(i * (n - close) / rise) for i in range(rise + 1)]
        return seq + [n + 1, n + 2, n + 3]

    reach = max(a[1], b[1]) - 1
    rise = max(n - c for n, c in (a, b))
    return list(
        zip(axis(*a, reach, rise), axis(*b, reach, rise), strict=True)
    ), reach + 1


def collect(root, folder, tag, rec, actions):
    idx = read(folder / "frames.json")
    if read(folder / "checked.json") != {
        "frames": len(idx),
        "images": 3 * len(idx),
        "spp": 16,
    }:
        raise ValueError("unchecked views")
    frames = [(i, row) for i, row in enumerate(idx) if row["variant"] == tag]
    rows = []
    for j, ((name, raw), (i, record)) in enumerate(
        zip(cases(root, len(actions)), frames, strict=True)
    ):
        snap = rec["keyframes"][name]
        if (record["index"], record["step"], record["source"]) != (
            name,
            snap["step"],
            str(root),
        ):
            raise ValueError("misaligned render")
        d = turn(folder, i)
        r = read(d / "frame.json")
        if r["step"] != snap["step"] or r["camera_error"] > 1e-5:
            raise ValueError("camera alignment")
        with np.load(d / "snapshot.npz") as z:
            if any(not np.array_equal(z[k], v) for k, v in raw.items()):
                raise ValueError("frame provenance")
        if (
            j < len(actions)
            and read(turn(root, j) / "command.json")["action"] != actions[j]
        ):
            raise ValueError("changed action")
        pics = {
            cam: encode(d / f"cam_{cam}.png")
            for cam in ["head", "left_wrist", "right_wrist"]
        }
        rows.append(dict(**snap, images=pics, name=name))
    return rows


def package(paths, z):
    baseline, prior, audit, current = paths
    after = read(audit / "assessment.json")
    before = read(baseline / "comparison.json")
    if not before["repeated_exactly"] or not after["repeated_exactly"]:
        raise ValueError("unverified pair")
    old = Path(after["previous"])
    root = Path(after["source"])
    rev, _previous, seed = reference(old)
    cfg, actions = checked(root)
    if (
        Path(cfg["scene"]) != rev
        or cfg["replan"]["previous"] != str(old)
        or actions != after["actions"]
        or actions == before["actions"]
    ):
        raise ValueError("must replan on the same revision")
    from .contact_series import verify_repeat

    verify_repeat(root, Path(after["repeat"]), len(actions))
    with (
        np.load(root / "settle/states.npz") as a,
        np.load(old / "settle/states.npz") as b,
    ):
        if set(a.files) != set(b.files) or any(
            not np.array_equal(a[k], b[k]) for k in a.files
        ):
            raise ValueError("initial state changed")
    sid = read(rev / "revision.json")["id"]
    geometry = read(rev / "geometry.json")["after"]
    item = {
        "id": sid,
        "target": cfg["operation"]["target"],
        "arm": cfg["operation"]["arm"],
    }
    for label, tag, base, folder, record, moves, grasp, f in [
        (
            "old",
            "revision",
            old,
            prior,
            before["revision"],
            before["actions"],
            seed,
            baseline / "revision.csv",
        ),
        (
            "new",
            "replanned",
            root,
            current,
            after["replanned"],
            actions,
            cfg["replan"]["grasp"],
            audit / "replanned.csv",
        ),
    ]:
        if (record["arm"], record["target"]) != (item["arm"], item["target"]) or read(
            folder / "session.json"
        )["scene"] != str(rev):
            raise ValueError("changed arm, target or revision")
        m = metrics(geometry, geometry["endpoint"], record, f)
        for k in ["static", "static_ok", "surface"]:
            m.pop(k)
        m.update(measure_motion(base, record, len(moves)))
        frames = collect(base, folder, tag, record, moves)
        item[label] = dict(
            **m,
            steps=len(moves),
            close=record["close_step"],
            grasp=grasp,
            frames=frames,
            actions=moves,
        )
        z.write(f, sid + "/" + label + ".csv")
    item["sync"], item["close"] = alignment(
        *[(item[k]["steps"], item[k]["close"]) for k in ["old", "new"]]
    )
    z.write(audit / "assessment.json", sid + "/assessment.json")
    z.write(root / "work/planning.json", sid + "/planning.json")
    z.write(root / "work/plan/joints.npz", sid + "/joints.npz")
    return item


def publish(groups, output):
    out = output_dir(output, *(d for g in groups for d in g))
    with ZipFile(out / "review.zip", "x", compression=ZIP_DEFLATED) as archive:
        samples = [package(g, archive) for g in groups]
        if len({x["id"] for x in samples}) != len(samples):
            raise ValueError("duplicate sample")
        with (out / "metrics.csv").open("x", newline="") as f:
            dst = None
            for x in samples:
                for side in ["old", "new"]:
                    p = x[side]
                    g = p["grasp"]
                    row = {key: x[key] for key in ["id", "target", "arm"]}
                    row.update(
                        side=side,
                        **{
                            k: v
                            for k, v in p.items()
                            if k not in ["grasp", "frames", "actions"]
                        },
                    )
                    row.update(
                        x_m=g["center_base_m"][0],
                        y_m=g["center_base_m"][1],
                        z_m=g["center_base_m"][2],
                        yaw_rad=g["yaw_rad"],
                        tilt_rad=g["tilt_rad"],
                    )
                    if dst is None:
                        dst = csv.DictWriter(f, fieldnames=list(row))
                        dst.writeheader()
                    dst.writerow(row)
        archive.write(out / "metrics.csv", "metrics.csv")
        payload = json.dumps(
            samples, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).replace("<", "\\u003c")
        body = Path(__file__).with_name("replan.html").read_text()
        p = out / "index.html"
        p.write_text(body.replace("/*DATA*/", payload))
        archive.write(p, "index.html")
        print(
            "verified",
            len(samples),
            sum(len(x[k]["frames"]) * 3 for x in samples for k in ["old", "new"]),
        )
