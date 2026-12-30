"""Rank distinct ARKitScenes visits using annotated furniture and the current stand."""

import csv
import io
import json
import re
from zipfile import ZipFile

import numpy as np

from real2sim.robots.stand import design


def metadata(archive):
    rows = csv.DictReader(
        io.TextIOWrapper(archive.open("metadata.csv"), encoding="utf-8-sig")
    )
    return {r["video_id"]: r for r in rows}


def boxes(raw):
    result = []
    for i, obj in enumerate(raw["data"]):
        b = obj["segments"]["obbAligned"]
        center = np.asarray(b["centroid"], float)
        size = np.asarray(b["axesLengths"], float)
        R = np.asarray(b["normalizedAxes"], float).reshape(3, 3)
        if (
            center.shape != (3,)
            or size.shape != (3,)
            or not np.isfinite([center, size]).all()
            or min(size) <= 0
            or not np.allclose(R @ R.T, np.eye(3), atol=0.02)
        ):
            raise ValueError("Invalid oriented furniture box")
        result.append(
            {
                "index": i,
                "kind": obj["label"],
                "center": center,
                "size": size,
                "axes": R,
            }
        )
    return result


def limits(objs):
    pts = []
    for ob in objs:
        p = ob["center"][:2]
        span = ob["size"] @ abs(ob["axes"][:, :2]) * 0.5
        pts.extend([p - span, p + span])
    return np.min(pts, axis=0), np.max(pts, axis=0)


def stand_size():
    """Envelope relative to the centre of the plate, positive Y towards the worktop."""
    model = design(0.729, [{"polygon": [[0, 0]]}])
    parts = model["parts"]
    lo = np.min(
        [np.array(p["center"]) - np.array(p["size"]) / 2 for p in parts], axis=0
    )
    hi = np.max(
        [np.array(p["center"]) + np.array(p["size"]) / 2 for p in parts], axis=0
    )
    return (hi - lo)[:2], (lo + hi)[:2] / 2 - np.array(parts[0]["center"][:2])


def overlaps(center, axes, size, obj):
    # Separating axes for the floor projection. Upper cabinets are checked separately.
    A = obj["axes"][:2, :2]
    v = np.vstack([axes, A]).T
    half = size / 2 @ np.abs(axes @ v) + obj["size"] / 2 @ np.abs(
        obj["axes"][:, :2] @ v
    )
    return bool(np.all(abs((center - obj["center"][:2]) @ v) < half + 0.015))


def workspaces(obs):
    base = [
        o["center"][2] - o["size"][2] / 2
        for o in obs
        if o["kind"]
        in {
            "bed",
            "cabinet",
            "chair",
            "stool",
            "refrigerator",
            "table",
            "oven",
            "sofa",
            "washer",
            "dishwasher",
            "shelf",
        }
    ]
    if not base:
        return None, []
    floor = float(np.percentile(base, 12))
    envelope, off = stand_size()
    low, high = limits(obs)
    zones = []
    for o in obs:
        x, y, h = o["size"]
        top = o["center"][2] + h / 2
        if (
            o["kind"] not in {"table", "cabinet", "shelf"}
            or min(x, y) < 0.30
            or max(x, y) < 0.50
        ):
            continue
        if not 0.54 <= top - floor <= 1.04 or abs(o["axes"][2, 2]) < 0.94:
            continue
        faces = []
        for axis in (0, 1):
            if o["size"][1 - axis] < 0.50:
                continue
            for sign in (-1, 1):
                f = sign * o["axes"][axis, :2]
                f = f / np.linalg.norm(f)
                ax = np.array([[f[1], -f[0]], f])
                front = o["center"][:2] - f * o["size"][axis] / 2
                plate = front - f * 0.145
                c = plate + off @ ax
                if np.any(c < low - 0.72) or np.any(c > high + 0.72):
                    continue
                obstacles = [
                    b
                    for b in obs
                    if b["index"] != o["index"]
                    and b["center"][2] - b["size"][2] / 2 < floor + 0.98
                    and overlaps(c, ax, envelope, b)
                ]
                if any(b["kind"] not in {"stool", "chair"} for b in obstacles):
                    continue
                reloc = [b["index"] for b in obstacles]
                inside = np.linalg.norm(c - (low + high) / 2)
                faces.append(
                    (
                        len(reloc) + inside * 0.2,
                        {
                            "plate_xy_m": plate.tolist(),
                            "forward": f.tolist(),
                            "move_seats": reloc,
                        },
                    )
                )
        if not faces:
            continue
        faces.sort(key=lambda p: p[0])
        zone = {
            "index": o["index"],
            "kind": o["kind"],
            "center_m": [*o["center"][:2], top],
            "width_m": max(x, y),
            "depth_m": min(x, y),
            "height_m": top - floor,
            "approaches": [v for _, v in faces],
        }
        zones.append(zone)
    return floor, sorted(
        zones,
        key=lambda z: (
            len(z["approaches"][0]["move_seats"]),
            -z["width_m"] * z["depth_m"],
        ),
    )


def rank(path):
    by_visit = {}
    with ZipFile(path) as z:
        if len(z.namelist()) != len(set(z.namelist())):
            raise ValueError("duplicate entries")
        meta = metadata(z)
        for name in sorted(z.namelist()):
            if not re.fullmatch(r"\d+_3dod_annotation.json", name):
                continue
            i = name.split("_")[0]
            row = meta[i]
            visit = row["visit_id"]
            if not visit.isdigit() or row["is_in_threedod"] != "True":
                continue
            obs = boxes(json.loads(z.read(name)))
            floor, zones = workspaces(obs)
            if len(zones) < 2:
                continue
            # Overlapping cabinets or a single stack are not two operating regions.
            if (
                max(
                    np.linalg.norm(np.subtract(a["center_m"][:2], b["center_m"][:2]))
                    for a in zones
                    for b in zones
                )
                < 0.75
            ):
                continue
            tags = {o["kind"] for o in obs}
            if tags & {"toilet", "bathtub"} and not tags & {"table", "stove"}:
                continue
            a, b = limits(obs)
            area = float(np.prod(b - a))
            kind = (
                "kitchen"
                if "stove" in tags or "oven" in tags or {"refrigerator", "sink"} <= tags
                else "desk_or_dining"
                if "table" in tags
                else "storage"
            )
            free = sum(not z["approaches"][0]["move_seats"] for z in zones)
            score = round(
                2 * min(free, 3)
                + min(len(zones), 4)
                + min(sum(z["width_m"] * z["depth_m"] for z in zones), 3)
                + 3 * (kind == "kitchen")
                + ("table" in tags)
                + 0.5 * (row["sky_direction"] == "Up")
                - 0.09 * area,
                4,
            )
            rec = {
                "video_id": i,
                "visit_id": visit,
                "fold": row["fold"],
                "sky_direction": row["sky_direction"],
                "score": score,
                "type": kind,
                "area_proxy_m2": round(area, 2),
                "floor_prior_m": floor,
                "zones": zones,
                "tags": sorted(tags),
                "stage": "candidate",
            }
            if visit not in by_visit or by_visit[visit]["score"] < score:
                by_visit[visit] = rec
    return sorted(by_visit.values(), key=lambda r: (-r["score"], r["visit_id"]))


def select(path, count):
    rows = rank(path)
    if count < 1 or len(rows) < count:
        raise ValueError(f"Requested {count}, only {len(rows)} candidates")
    return {
        "dataset": "ARKitScenes",
        "version": 1,
        "eligible": len(rows),
        "requested": count,
        "scenes": rows[:count],
    }
