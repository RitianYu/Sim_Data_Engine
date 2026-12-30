"""Read one Apple capture. Scene coordinates are metres, pose inputs world-to-camera."""

import io
import json
import re
from zipfile import ZipFile

import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation, Slerp

from real2sim import engine

from .catalog import boxes


def match(track, t, limit=0.075):
    """Inverting before interpolation keeps the interpolation in world space."""
    i = int(np.searchsorted(track[:, 0], t))
    if i < len(track) and abs(track[i, 0] - t) < 1e-6:
        a = b = track[i]
    elif 0 < i < len(track):
        a, b = track[i - 1 : i + 1]
        if b[0] - a[0] > 0.16 or min(t - a[0], b[0] - t) > limit:
            return None
    else:
        return None
    R = Rotation.from_rotvec(np.stack([a[1:4], b[1:4]])).inv()
    eyes = R.apply(-np.stack([a[4:], b[4:]]))
    T = np.eye(4)
    f = 0.0 if a[0] == b[0] else (t - a[0]) / (b[0] - a[0])
    T[:3, :3] = Slerp([0, 1], R)(f).as_matrix()
    T[:3, 3] = eyes[0] * (1 - f) + eyes[1] * f
    return T, [float(a[0]), float(b[0])]


def frame(z, key, trajectory, root, offset):
    t = float(key.split("_")[1])
    pair = match(trajectory, t)
    if pair is None:
        return
    pose, bracket = pair
    pose[:3, 3] -= offset
    w, h, fx, fy, cx, cy = map(float, z.read(f"wide_intrinsics/{key}.pincam").split())
    if (
        not np.isfinite([w, h, fx, fy, cx, cy]).all()
        or min(fx, fy) <= 0
        or not (0 < cx < w and 0 < cy < h)
    ):
        raise ValueError("Invalid calibration")
    rgb = z.read(f"wide/{key}.png")
    d = z.read(f"highres_depth/{key}.png")
    color = Image.open(io.BytesIO(rgb))
    color.load()
    depth = np.asarray(Image.open(io.BytesIO(d)))
    if color.size != (w, h) or depth.shape != (h, w) or depth.dtype != np.uint16:
        raise ValueError("Invalid paired frame")
    fraction = float(np.mean((depth > 0) & (depth < 65535)))
    if fraction < 0.1:
        return
    (root / "rgb" / f"{key}.png").write_bytes(rgb)
    (root / "depth" / f"{key}.png").write_bytes(d)
    return {
        "key": key,
        "timestamp": t,
        "bracket": bracket,
        "rgb": f"rgb/{key}.png",
        "depth": f"depth/{key}.png",
        "valid_fraction": fraction,
        "size": [int(w), int(h)],
        "intrinsics": [fx, fy, cx, cy],
        "c2w_cv": pose.tolist(),
        "c2w_blender": (pose @ np.diag([1, -1, -1, 1])).tolist(),
    }


def unproject(root, rec, step=6):
    """Return metric evidence without connectivity, colour or texture coordinates."""
    with Image.open(root / rec["depth"]) as image:
        z = np.asarray(image)[step // 2 :: step, step // 2 :: step]
    v, u = np.nonzero((z > 50) & (z < 65535))
    d = z[v, u].astype(float) * 0.001
    fx, fy, cx, cy = rec["intrinsics"]
    rays = np.column_stack(
        (
            ((u * step + step // 2) - cx) / fx,
            ((v * step + step // 2) - cy) / fy,
            np.ones_like(d),
        )
    )
    T = np.asarray(rec["c2w_cv"])
    return ((rays * d[:, None]) @ T[:3, :3].T + T[:3, 3]).astype(np.float32)


def assign_roles(frames, targets, roi_vertices=None):
    """Keep a separate comparison view. Use only camera poses and geometry for crop visibility."""

    def visibility(r):
        T = np.array(r["c2w_cv"])
        ray = (targets - T[:3, 3]) @ T[:3, :3]
        score = ray[:, 2] / np.maximum(np.linalg.norm(ray, axis=1), 0.01)
        center = float(score.max() + 0.3 * r["valid_fraction"])
        if roi_vertices is None:
            return center
        from .geometry import project

        uv, z = project(roi_vertices, r)
        grid = np.floor(uv * [32, 24] / np.array(r["size"])).astype(np.int64)
        visible = (z > 0.12) & (grid >= 0).all(axis=1) & (grid < [32, 24]).all(axis=1)
        cells = grid[visible]
        occupancy = len(np.unique(cells[:, 0] + 32 * cells[:, 1])) / (32 * 24)
        r["roi_occupancy"] = occupancy
        return 2 * occupancy + center

    frames.sort(key=visibility, reverse=True)
    if roi_vertices is not None and min(r["roi_occupancy"] for r in frames[:2]) < 0.025:
        raise ValueError("Need two cameras with cropped region overlap")
    for j, r in enumerate(frames):
        r["role"] = "check" if j == 1 else "reference"


def prepare(
    selection, video, archives, out, radius=None, zone=0, keys=None, check_key=None
):
    pool = engine.read(selection)
    rows = pool["scenes"]
    if (
        pool.get("dataset") != "ARKitScenes"
        or pool.get("version") != 1
        or len({r["visit_id"] for r in rows}) != len(rows)
        or len({r["video_id"] for r in rows}) != len(rows)
        or len(rows) != pool["requested"]
        or not re.fullmatch(r"\d{8}", video)
    ):
        raise ValueError("Invalid selection or duplicate visits")
    row = next((r for r in rows if r["video_id"] == video), None)
    if not row or not 0 <= zone < len(row["zones"]):
        raise ValueError("Unknown capture or zone")
    if radius is not None and not 0.75 <= radius <= 30:
        raise ValueError("Invalid crop radius")
    target = row["zones"][zone]
    offset = np.array(
        [*(target["center_m"][:2] if radius else [0.0, 0.0]), row["floor_prior_m"]]
    )
    if not np.isfinite(offset).all():
        raise ValueError("Invalid origin")
    with ZipFile(archives / (video + ".zip")) as z:
        if len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("Duplicate archive entries")
        source = json.loads(z.read("source.json"))
        if any(row[k] != source[k] for k in ("video_id", "visit_id")):
            raise ValueError("Capture mismatch")
        obs = boxes(json.loads(z.read(video + "_3dod_annotation.json")))
        for spot in row["zones"]:
            o = obs[spot["index"]]
            center = o["center"] + [0, 0, o["size"][2] / 2]
            if spot["kind"] != o["kind"] or not np.allclose(
                spot["center_m"], center, atol=0.002
            ):
                raise ValueError("Inconsistent annotation and work surface")
        track = np.loadtxt(io.BytesIO(z.read("lowres_wide.traj")))
        if (
            track.ndim != 2
            or track.shape[1] != 7
            or not np.isfinite(track).all()
            or np.any(np.diff(track[:, 0]) <= 0)
        ):
            raise ValueError("Invalid trajectory")
        out.mkdir(parents=True)
        for name in ("rgb", "depth", "work"):
            (out / name).mkdir()
        frames = []
        names = source["selection"]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate timestamp")
        if keys is not None:
            if len(set(keys)) != len(keys) or not set(keys) <= set(names):
                raise ValueError("Invalid room frame selection")
            names = keys
        for idx, key in enumerate(sorted(names)):
            if not re.fullmatch(video + r"_\d+\.\d+", key):
                raise ValueError("Invalid timestamp key")
            rec = frame(z, key, track, out, offset)
            if rec:
                rec["index"] = idx
                pts = unproject(out, rec)
                if radius is not None:
                    local = (abs(pts[:, :2]) <= radius).all(axis=1)
                    if local.sum() < 100 or local.mean() < 0.10:
                        for channel in ("rgb", "depth"):
                            (out / rec[channel]).unlink()
                        continue
                frames.append(rec)
    if len(frames) < 3:
        raise ValueError(f"Only {len(frames)} usable triplets")
    targets = np.array([q["center_m"] for q in row["zones"]]) - offset
    if radius is not None:
        targets = targets[[zone]]
    assign_roles(frames, targets)
    if check_key is not None:
        if check_key not in {r["key"] for r in frames}:
            raise ValueError("Missing check camera")
        for r in frames:
            r["role"] = "check" if r["key"] == check_key else "reference"
    samples = []
    for r in frames:
        if r["role"] == "check":
            continue
        pts = unproject(out, r)
        if radius is not None:
            pts = pts[(abs(pts[:, :2]) <= radius).all(axis=1)]
        samples.append(pts)
    points = np.concatenate(samples)
    if len(points) < 100:
        raise ValueError("Insufficient depth evidence")
    np.save(out / "work/points.npy", points)
    engine.write(
        out / "capture.json",
        {
            "source": source,
            "candidate": row,
            "boxes": [
                {
                    "kind": o["kind"],
                    "center": (o["center"] - offset).tolist(),
                    "size": o["size"].tolist(),
                    "axes": o["axes"].tolist(),
                }
                for o in obs
                if radius is None
                or (
                    abs(o["center"][:2] - offset[:2])
                    <= radius + o["size"] @ abs(o["axes"][:, :2]) * 0.5
                ).all()
            ],
            "origin_in_scan_m": offset.tolist(),
            "depth_unit_m": 0.001,
            "roi_half_width_m": radius,
            "zone": zone,
            "frames": frames,
            "point_count": len(points),
            "geometry_source": "depth_samples_only",
            "mesh_imported": False,
            "stage": "reference_only",
            "physics_verified": False,
            "frame_rejections": sorted(
                set(source["selection"]) - {r["key"] for r in frames}
            ),
        },
    )
    engine.write(
        out / "evidence.json",
        {
            "input_mode": "prompt",
            "images": [r["rgb"] for r in frames if r["role"] == "reference"],
            "evidence_notes": f"ARKitScenes visit {row['visit_id']} / capture {video}. Reference only. Build the room independently. Do not import scan geometry, triangulate depth, or project a source image. See capture.json.",
        },
    )
