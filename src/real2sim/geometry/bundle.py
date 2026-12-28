"""Portable viewer for paired counterfactuals with independent replay."""

import base64
import csv
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image

from real2sim.motion.io import read, turn

from .render import cases
from .trial import output_dir, prepare


def encode(path):
    buf = io.BytesIO()
    with Image.open(path) as im:
        if im.size != (640, 480):
            raise ValueError("unexpected render shape")
        im.save(buf, "WEBP", quality=82, method=3)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def metrics(geometry, endpoint, rec, csv_file):
    """Separate failed lifts from the shape error while PhysX reports two contacts."""
    series = np.loadtxt(csv_file, delimiter=",", skiprows=1, ndmin=2)
    n = rec["windows"]["all"]["samples"]
    series = series[-n:]
    if (
        series.shape != (n, 6)
        or not np.isfinite(series).all()
        or np.any(np.diff(series[:, 0]) != 1)
    ):
        raise ValueError("incomplete 250 Hz sequence")
    both = (series[:, 1:3] > 0).all(axis=1)
    error = np.abs(series[:, 4:6]).max(axis=1)
    if (
        int(both.sum()) != rec["windows"]["all"]["both_contact_frames"]
        or abs(float(error.max()) - rec["windows"]["all"]["max_mm"]) > 1e-4
    ):
        raise ValueError("contact series disagrees with comparison")
    peak = endpoint["worst_mm"]
    complete = endpoint["valid"] == endpoint["count"] and peak is not None
    return {
        "static": peak if complete else None,
        "static_ok": complete and peak <= 1,
        "surface": geometry["surface"]["p95_mm"],
        "stopped": rec["stopped"],
        "physical": rec["task"]["passed"],
        "extended": rec["extended"]["passed"],
        "gate": rec["geometry_and_task_pass"],
        "peak": rec["windows"]["all"]["max_mm"],
        "rate": rec["windows"]["postroll"]["contact_fraction"],
        "both_ticks": int(both.sum()),
        "close_ticks": n,
        "both_peak": float(error[both].max()) if both.any() else None,
        "both_over_mm": int((error[both] > 1).sum()),
        "failed_checks": ",".join(
            k for k, ok in rec["task"]["gates"].items() if not ok
        ),
    }


def write_metrics(data, dest):
    with dest.open("x", newline="") as f:
        writer = None
        for case in data:
            for side in ("original", "revision"):
                row = {
                    k: case[k] for k in ("id", "target", "arm", "method", "parts", "n")
                }
                row.update(side=side, **case[side])
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)


def package(ev, frames, archive):
    report = read(ev / "comparison.json")
    render = read(frames / "session.json")
    rev = Path(render["scene"])
    pair = Path(render["source_pair"])
    meta = read(rev / "revision.json")
    sid = meta["id"]
    idx = read(frames / "frames.json")
    if not report["repeated_exactly"] or read(frames / "checked.json") != {
        "frames": len(idx),
        "images": 3 * len(idx),
        "spp": 16,
    }:
        raise ValueError("unchecked render")
    trial = Path(idx[-1]["source"])
    cfg = read(trial / "session.json")
    checked, actions = prepare(pair, rev, cfg["gpus"][0])
    n = len(actions)
    if cfg != checked or actions != report["actions"] or len(idx) != 2 * (n + 4):
        raise ValueError("unmatched trajectory")
    item = {
        "id": sid,
        "target": meta["target"],
        "arm": report["revision"]["arm"],
        "n": n,
        "close": report["revision"]["close_step"],
        "parts": meta["colliders"],
        "method": meta["fit"].get("method", "radial"),
        "actions": actions,
        "rows": [],
    }
    for file in [
        ev / "comparison.json",
        ev / "original.csv",
        ev / "revision.csv",
        rev / "geometry.json",
    ]:
        archive.write(file, sid + "/" + file.name)
    geometry = read(rev / "geometry.json")
    for k, root, g in [
        ("original", pair / "replay", "before"),
        ("revision", trial, "after"),
    ]:
        rec = report[k]
        if rec["target"] != meta["target"] or rec["arm"] != item["arm"]:
            raise ValueError("mismatched scene or arm")
        item[k] = metrics(geometry[g], meta[g], rec, ev / (k + ".csv"))
        for j, (name, data) in enumerate(cases(root, n)):
            i = j + (n + 4 if k == "revision" else 0)
            row = idx[i]
            if k == "original":
                item["rows"].append({"name": name})
            snap = rec["keyframes"][name]
            if (row["variant"], row["index"], row["step"], row["source"]) != (
                k,
                name,
                snap["step"],
                str(root),
            ):
                raise ValueError("case or time mismatch")
            d = turn(frames, i)
            frame = read(d / "frame.json")
            if frame["step"] != snap["step"] or frame["camera_error"] > 1e-5:
                raise ValueError("calibration changed")
            with np.load(d / "snapshot.npz") as z:
                if any(not np.array_equal(z[p], data[p]) for p in data):
                    raise ValueError("snapshot differs from measured state")
            pictures = {
                cam: encode(d / ("cam_" + cam + ".png"))
                for cam in ("head", "left_wrist", "right_wrist")
            }
            item["rows"][j][k] = dict(
                **snap,
                images=pictures,
                outcome=read(turn(root, j - 1) / "result.json")["outcome"]
                if 0 < j <= n
                else None,
            )
    return item


def bundle(pairs, output):
    out = output_dir(output, *(f for group in pairs for f in group))
    with ZipFile(out / "review.zip", "x", compression=ZIP_DEFLATED) as z:
        data = [package(a, b, z) for a, b in pairs]
        if len({item["id"] for item in data}) != len(data):
            raise ValueError("duplicate scene ID")
        body = Path(__file__).with_name("compare.html").read_text()
        payload = json.dumps(
            data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).replace("<", "\\u003c")
        html = body.replace("/*SAMPLES*/", payload)
        p = out / "public/index.html"
        p.parent.mkdir()
        p.write_text(html)
        z.write(p, "index.html")
        write_metrics(data, out / "metrics.csv")
        z.write(out / "metrics.csv", "metrics.csv")
    print(
        "verified", len(data), "pairs", sum(6 * len(q["rows"]) for q in data), "images"
    )
