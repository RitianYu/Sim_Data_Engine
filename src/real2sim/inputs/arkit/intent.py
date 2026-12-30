"""Create a native X5 scene request from measured ARKitScenes evidence.

Request an independently authored Blender script. Reference frames stay outside the world.
"""

import itertools
import json
import math
import random
from pathlib import Path

import numpy as np

from real2sim.harness.fixtures import describe
from real2sim.robots.stand import design


def _vector(v, n):
    a = np.asarray(v, dtype=float)
    if a.shape != (n,) or not np.isfinite(a).all():
        raise ValueError("Invalid metric vector")
    return a


def _layout(meta, report, station):
    source = meta["source"]
    if any(
        report[k] != source[k] or source[k] != meta["candidate"][k]
        for k in ("video_id", "visit_id")
    ):
        raise ValueError("Capture identity mismatch")
    if report["frame"] != "blender_local_m" or not np.allclose(
        _vector(report["origin_in_scan_m"], 3),
        _vector(meta["origin_in_scan_m"], 3),
        atol=1e-6,
        rtol=0,
    ):
        raise ValueError("Station and capture frames disagree")
    if not 0 <= station < len(report["stations"]):
        raise ValueError("No such geometric station")
    s = report["stations"][station]
    if s.get("move_seats"):
        raise ValueError("Unresolved furniture relocation")
    f = _vector(s["forward"], 2)
    if not np.isclose(np.linalg.norm(f), 1, atol=1e-5):
        raise ValueError("Invalid station orientation")
    dx, dy = f / np.linalg.norm(f)
    plate = _vector(s["plate_m"], 3)
    floor = float(s["floor_z_m"])
    T = np.eye(4)
    T[:2, :2] = [[dy, -dx], [dx, dy]]
    T[:3, 3] = [0, -0.46, -floor] - T[:3, :3] @ [plate[0], plate[1], 0]
    x, y, z = (T[:3, :3] @ _vector(s["worktop_center_m"], 3) + T[:3, 3]).tolist()
    w, d = _vector(s["worktop_size_m"], 2).tolist()
    if min(w, d) < 0.20 or not np.isclose(z + floor, s["worktop_z_m"], atol=1e-5):
        raise ValueError("Invalid support measurements")
    panel = [x - w / 2, x + w / 2, y - d / 2, y + d / 2, z, 0.032]
    body = z - panel[-1]
    if s["kind"] == "cabinet":
        walls = [[x, y, body / 2, w - 0.035, d - 0.055, body]]
    elif s["kind"] == "table":
        walls = [
            [
                x + sx * (w / 2 - 0.063),
                y + sy * (d / 2 - 0.063),
                body / 2,
                0.052,
                0.052,
                body,
            ]
            for sx in [-1, 1]
            for sy in [-1, 1]
        ]
    else:
        raise ValueError("Unsupported support kind")
    fixture = {"panels": {"counter": panel}, "walls": walls}
    height = float(plate[2] - floor)
    if abs(height - np.clip(height, 0.62, 0.90)) < 1e-7:
        height = float(np.clip(height, 0.62, 0.90))
    design(height, *describe(fixture))
    return T, fixture, height


def _objects(s, T, panel, seed, kitchen):
    # Collision envelopes fit entirely within the tested disk at each site.
    rng = random.Random(seed)
    tins = (
        ["tea", "oats", "cacao", "coffee", "ginger"]
        if kitchen
        else ["mint", "chalk", "tacks", "clips", "pins"]
    )
    packs = (
        ["herbs", "salt", "rice", "spice", "nuts"]
        if kitchen
        else ["cards", "eraser", "paper", "tape", "leads"]
    )
    rng.shuffle(tins)
    rng.shuffle(packs)
    colors = [
        [0.019, 0.149, 0.11],
        [0.48, 0.071, 0.027],
        [0.072, 0.132, 0.24],
        [0.51, 0.28, 0.046],
        [0.195, 0.055, 0.092],
        [0.22, 0.26, 0.11],
        [0.17, 0.15, 0.28],
        [0.071, 0.26, 0.34],
    ]
    rng.shuffle(colors)
    x0, x1, y0, y1, z, _ = panel
    limit = s["height_clearance_m"]
    if not np.isfinite(limit) or limit < 0.055:
        raise ValueError("Insufficient object clearance")
    positions = list(zip(s["placements_m"], s["max_radius_m"], strict=True))
    if not 2 <= len(positions) <= 5:
        raise ValueError("Expected two to five supported positions")
    objects = {}
    for i, (p, radius) in enumerate(positions):
        x, y, pz = (T[:3, :3] @ _vector(p, 3) + T[:3, 3]).tolist()
        if (
            not np.isfinite(radius)
            or radius < 0.034
            or min(x - x0, x1 - x, y - y0, y1 - y) < radius - 0.001
            or abs(pz - z) > 0.001
        ):
            raise ValueError("Object envelope outside measured support")
        if any(
            np.hypot(x - o["pose"][0], y - o["pose"][1]) < 0.12
            for o in objects.values()
        ):
            raise ValueError("Object sites too close")
        box = (i + seed) % 2
        key = (packs if box else tins).pop()
        w = rng.uniform(0.044, 0.052) if box else rng.uniform(0.051, 0.063)
        d = rng.uniform(0.031, 0.039) if box else w
        h = min(rng.uniform(0.063, 0.094), limit - 0.002)
        objects[key] = {
            "kind": "box" if box else "cylinder",
            "size_m": [w, d, h],
            "mass_kg": rng.uniform(0.067, 0.143),
            "pose": [x, y, rng.uniform(-0.3, 0.3)],
            "color": colors[i],
            "friction": 0.61,
            "panel": "counter",
            "skin": True,
        }
    return objects


def _support_panels(panel, objects):
    """Tile long, thin support colliders without placing seams under payloads.

    Static trials with a single wide panel had unstable contacts. Keep
    a continuous centre panel and the exact visual and physical footprint.
    """
    x0, x1, y0, y1, z, t = panel
    if max(x1 - x0, y1 - y0) <= 2.85:
        return {"counter": panel}

    def cuts(a, b):
        if b - a < 1.9:
            return [a, b]
        left = max(a, -0.79)
        right = min(b, 0.79)
        if left >= right:
            raise ValueError("Support is outside the station")
        return [
            *np.linspace(a, left, math.ceil((left - a) / 1.35) + 1).tolist(),
            *np.linspace(right, b, math.ceil((b - right) / 1.35) + 1).tolist(),
        ]

    xs, ys = cuts(x0, x1), cuts(y0, y1)
    parts = {}
    for k, (a, b) in enumerate(itertools.pairwise(xs)):
        for n, (c, d) in enumerate(itertools.pairwise(ys)):
            # Enforce clearance to new seams, preserving measured exterior edges.
            inside = all(
                a + (0.05 if a > x0 else 0) < o["pose"][0] < b - (0.05 if b < x1 else 0)
                and c + (0.05 if c > y0 else 0)
                < o["pose"][1]
                < d - (0.05 if d < y1 else 0)
                for o in objects.values()
            )
            parts["counter" if inside else f"wing_{k}_{n}"] = [a, b, c, d, z, t]
    if "counter" not in parts:
        raise ValueError("Panel seam inside the payload group")
    return parts


def make_intent(
    capture_dir: Path,
    stations_json: Path,
    output: Path,
    station: int = 0,
    *,
    world: Path,
) -> Path:
    """Write a fresh, inspectable native scene ticket. Return its intent.json path."""
    src = Path(capture_dir).resolve()
    report_file = Path(stations_json).resolve()
    output = Path(output).resolve()
    meta = json.loads((src / "capture.json").read_text())
    report = json.loads(report_file.read_text())
    T, fixture, height = _layout(meta, report, station)
    s = report["stations"][station]
    video = meta["source"]["video_id"]
    if not video.isdecimal():
        raise ValueError("Expected numeric capture ID")
    images = []
    for f in meta["frames"]:
        if f["role"] != "reference":
            continue
        file = (src / f["rgb"]).resolve()
        if src not in file.parents or not file.is_file():
            raise ValueError("Missing reference view in capture")
        images.append(str(file))
    if not images or world.suffix != ".py" or not world.is_file():
        raise ValueError(
            "Provide reference views and an independent Blender author script"
        )
    code = world.read_text()
    compile(code, str(world), "exec")
    panel = fixture["panels"]["counter"]
    objects = _objects(s, T, panel, int(video), meta["candidate"]["type"] == "kitchen")
    fixture["panels"] = _support_panels(panel, objects)
    design(height, *describe(fixture))
    mapping = {
        "visual_panel": panel,
        "source": str(src),
        "video_id": video,
        "world_from_capture": T.tolist(),
        "station_file": str(report_file),
        "station_index": station,
        "station": s,
        "limits": "Only fixture and payload collision approximations. No grasp certified.",
    }
    ticket = {
        "id": "arkit_" + video,
        "mode": "create",
        "through": "scene",
        "purpose": "pick",
        "surface": "fixture",
        "input_mode": "prompt",
        "world": "author.py",
        "prompt": "ARKitScenes capture "
        + video
        + " in metres. Build independent geometry, materials, support and payloads. No dataset mesh, depth surfaces or photo projection.",
        "evidence_notes": "Photographs are for visual inspection only. "
        + mapping["limits"],
        "images": images[:4],
        "fixture": fixture,
        "stand_height_m": height,
        "objects": objects,
        "lighting": {
            "sun": 0.47,
            "fill": 0.72,
            "sky": 0.84,
            "panels": [
                {
                    "xyz": [0.36, -0.34, 2.24],
                    "xyz_deg": [0, 0, 0],
                    "size_m": [1.4, 0.85],
                    "rgb": [1, 0.969, 0.918],
                    "intensity": 2400,
                }
            ],
        },
    }
    output.mkdir(parents=True, exist_ok=False)
    (output / "layout.json").write_text(json.dumps(mapping, indent=2, allow_nan=False))
    (output / "author.py").write_text(
        "world_from_capture = " + repr(T.tolist()) + "\n" + code
    )
    path = output / "intent.json"
    path.write_text(json.dumps(ticket, indent=2, allow_nan=False))
    return path
