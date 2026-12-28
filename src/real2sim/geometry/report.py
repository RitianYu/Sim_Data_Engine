"""Release review-only CSV tables and a self-contained, private browser report."""

import base64
import csv
import io
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
from PIL import Image

from real2sim.motion.io import read, write
from real2sim.pick_library import root as library_root

from .batch import catalog, source_state
from .common import grade
from .metrics import (
    extra_review,
    hands,
    kind,
    options,
    panel_review,
    primary,
    stats,
    structural,
)


def validate(s, entry):
    if any(s[key] != value for key, value in entry.items()) or s[
        "inputs"
    ] != source_state(Path(entry["source"])):
        raise ValueError("stale inventory or source: " + entry["id"])
    if {k: v["eligible"] for k, v in s["objects"].items()} != entry["expected"]:
        raise ValueError("invalid inventory")
    if (
        set(s["rig"])
        != {arm + "_link" + link for arm in ("left", "right") for link in ("7", "8")}
        or len(s["panels"]) + len(s["structure"]) != s["support_parts"]
    ):
        raise ValueError("incomplete scene geometry")
    for obj in s["objects"].values():
        if bool(hands(obj)) != obj["eligible"] or obj["panel"] not in s["panels"]:
            raise ValueError("unexpected hand or panel")
        for r in obj["regions"]:
            if r["source"] not in ("geometry", "left", "right") or r["grade"] != grade(
                r.get("error_mm")
            ):
                raise ValueError("invalid measurement")
            if r["grade"] != "U" and (
                len(r["pads_mm"]) != 2 or max(map(abs, r["pads_mm"])) != r["error_mm"]
            ):
                raise ValueError("inconsistent finger distances")
        for key, active in [("endpoint", True), ("nominal", False)]:
            regs = [r for r in obj["regions"] if (r["source"] != "geometry") == active]
            values = [r["error_mm"] for r in regs if "error_mm" in r]
            peak = max(values, default=None)
            if obj[key] != {
                "grade": grade(peak),
                "best_mm": min(values, default=None),
                "worst_mm": peak,
                "count": len(regs),
                "valid": len(values),
            }:
                raise ValueError("inconsistent grade")


def load(source):
    info, done = read(source / "scan.json"), read(source / "status.json")
    ids = info["scenes"]
    paths = sorted((source / "records").glob("*.json"))
    if (
        info["schema"] != 1
        or not done["complete"]
        or done["failures"]
        or (source / "failed").exists()
        or sorted(ids) != [p.stem for p in paths]
    ):
        raise ValueError("incomplete scan or unsupported version")
    entries = catalog(
        library_root(), info["collections"], ids
    )
    records = []
    for p in paths:
        record = read(p)
        validate(record, entries[p.stem])
        records.append(record)
    if sum(len(r["objects"]) for r in records) != info["objects"]:
        raise ValueError("invalid total")
    return records, info, done


def preview(scene):
    """Mark the actually visible mask, never project a hidden object's proxy."""
    folder = Path(scene["source"]) / "preview"
    if not (folder / "cam_head.png").is_file():
        return "", {}
    buf = io.BytesIO()
    with Image.open(folder / "cam_head.png") as im:
        width, height = im.size
        im.thumbnail((320, 240), Image.Resampling.LANCZOS)
        im.convert("RGB").save(buf, "WEBP", quality=55)
    boxes = {}
    if (folder / "capture.json").is_file() and (folder / "instances.npz").is_file():
        labels = read(folder / "capture.json")["labels"]
        with np.load(folder / "instances.npz") as data:
            ids = data["ids"]
        if ids.shape == (height, width):
            for k in scene["objects"]:
                mask = [
                    int(i)
                    for i, p in labels.items()
                    if p == "/Props/" + k or p.startswith("/Props/" + k + "/")
                ]
                y, x = np.where(np.isin(ids, mask))
                if len(x):
                    boxes[k] = [
                        round(100 * v / n, 3)
                        for v, n in [
                            (x.min(), width),
                            (y.min(), height),
                            (np.ptp(x) + 1, width),
                            (np.ptp(y) + 1, height),
                        ]
                    ]
    return base64.b64encode(buf.getvalue()).decode(), boxes


def table(path, rows):
    if not rows:
        return
    with path.open("x", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=list(dict.fromkeys(k for row in rows for k in row))
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    k: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                    if isinstance(v, (list, dict))
                    else "'" + v
                    if isinstance(v, str)
                    and v.startswith(("=", "+", "-", "@", "\t", "\r"))
                    else v
                    for k, v in row.items()
                }
            )


def export(scenes, output):
    tables = {
        k: []
        for k in (
            "scenes",
            "objects",
            "contacts",
            "panels",
            "frames",
            "defects",
            "shortlist",
            "fingers",
            "pairs",
        )
    }
    browser = []
    for s in scenes:
        sid = s["id"]
        st = stats([s])
        tables["scenes"].append(
            dict(
                scene=sid,
                title=s["title"],
                collection=s["collection"],
                **{
                    k: v
                    for k, v in st.items()
                    if k
                    in (
                        "objects",
                        "candidates",
                        "primary_objects",
                        "flagged_objects",
                        "panels",
                        "panel_review",
                        "shortlist",
                        "conservative",
                        "defective",
                        "environment_mesh_issues",
                    )
                },
                **{k: st["endpoint_grades"].get(k, 0) for k in "ABCDU"},
                needs_reselection=not st["shortlist"],
            )
        )
        for cat, source in [
            ("panels", "panels"),
            ("frames", "structure"),
            ("fingers", "rig"),
        ]:
            for k, v in s[source].items():
                tables[cat].append(dict(scene=sid, part=k, **v))
        for pair in s["pairs"]:
            tables["pairs"].append(dict(scene=sid, **pair))
        for defect in s["defects"]:
            tables["defects"].append(dict(scene=sid, object="Environment", **defect))
        photo, boxes = preview(s)
        items = []
        for k, o in s["objects"].items():
            key = {"scene": sid, "object": k}
            for defect in o["defects"]:
                tables["defects"].append(dict(**key, **defect))
            hands_ok = options(o)
            review = extra_review(s, o)
            tables["objects"].append(
                dict(
                    **key,
                    asset=o["asset"],
                    panel=o["panel"],
                    eligible=o["eligible"],
                    screen_reason=o["screen_reason"],
                    primary=primary(o),
                    kind=kind(o),
                    arms="|".join(hands_ok),
                    context_review=review,
                    defects=len(o["defects"]),
                    shape=o["shape"],
                    triangles=o["triangles"],
                    **{
                        prefix + "_" + j: v
                        for prefix in ("endpoint", "nominal", "surface", "base")
                        for j, v in o[prefix].items()
                    },
                    geometry=o["geometry"],
                    collider=o["collider"],
                )
            )
            for r in o["regions"]:
                pads = r.get("pads_mm", [None, None])
                tables["contacts"].append(
                    dict(**key, **r, link7_mm=pads[0], link8_mm=pads[1])
                )
                if r["source"] in hands_ok and r["grade"] in ("A", "B"):
                    tables["shortlist"].append(
                        dict(
                            **key,
                            arm=r["source"],
                            region=r["region"],
                            yaw_deg=r["yaw_deg"],
                            error_mm=r["error_mm"],
                            panel=o["panel"],
                            context_review=review,
                            base_gap_mm=o["base"]["gap_mm"],
                        )
                    )
            items.append(
                dict(
                    k=k,
                    box=boxes.get(k),
                    arms=hands_ok,
                    review=review,
                    flag=primary(o),
                    kind=kind(o),
                    **{
                        j: o[j]
                        for j in (
                            "screen_reason",
                            "shape",
                            "eligible",
                            "panel",
                            "base",
                            "surface",
                            "regions",
                            "endpoint",
                            "nominal",
                            "section",
                            "defects",
                        )
                    },
                )
            )
        browser.append(
            {
                "id": sid,
                "title": s["title"],
                "image": photo,
                "objects": items,
                "panels": [
                    dict(id=k, review=panel_review(p), **p)
                    for k, p in s["panels"].items()
                ],
                "env": len(s["defects"]),
                "structural": structural(s),
                "frames": st["frame_parts"],
                "frame_gt3": st["frame_gt3"],
                "frame_na": st["frame_unmeasured"],
                "rig": st["rig_mismatch"],
                "pairs": st["intersections"],
            }
        )
    for name, rows in tables.items():
        table(output / (name + ".csv"), rows)
    return browser


def publish(source, output):
    if any(
        output.resolve().is_relative_to(Path(os.environ[k]).resolve())
        for k in ("R2S_LIBRARY", "REAL2SIM_ASSETS")
    ) or output.resolve().is_relative_to(source.resolve()):
        raise ValueError(
            "use new separate report directory outside the library and scan"
        )
    scenes, info, done = load(source)
    output.mkdir(parents=True, exist_ok=False)
    summary = {
        "overall": stats(scenes),
        "collections": {
            c: stats([s for s in scenes if s["collection"] == c])
            for c in sorted({s["collection"] for s in scenes})
        },
        "schema": info["schema"],
        "elapsed_s": done["elapsed_s"],
        "jobs": info["jobs"],
        "start": info["start"],
        "usd": info["usd"],
        "packages": info["packages"],
    }
    data = export(scenes, output)
    summary["head_masks"] = sum(
        o["box"] is not None for s in data for o in s["objects"]
    )
    summary["head_images"] = sum(bool(s["image"]) for s in data)
    write(output / "summary.json", summary)
    template = Path(__file__).with_name("viewer.html").read_text()
    payload = json.dumps(
        {"stats": summary["overall"], "scenes": data},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c")
    public = output / "public"
    public.mkdir()
    (public / "index.html").write_text(template.replace("/*AUDIT_DATA*/", payload))
    with ZipFile(output / "review.zip", "x", compression=ZIP_DEFLATED) as bundle:
        for p in [
            public / "index.html",
            output / "summary.json",
            *sorted(output.glob("*.csv")),
            Path(__file__).resolve().parents[3] / "docs/geometry.md",
        ]:
            bundle.write(p, p.name)
    print("Geometry review", len(scenes), info["objects"], output)
