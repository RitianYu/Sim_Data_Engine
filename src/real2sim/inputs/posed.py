"""Adapters converge on the same calibrated, Z-up, metric evidence contract."""

import re
from pathlib import Path

import numpy as np
from PIL import Image

from real2sim import engine
from real2sim.inputs.arkit.capture import unproject

CV_TO_BLENDER = np.diag([1.0, -1.0, -1.0, 1.0])


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", value
    ):
        raise ValueError("Expected a short, path-free identifier")
    return value


def camera(frame):
    identifier(frame["key"])
    k = np.asarray(frame["intrinsics"], float)
    m = np.asarray(frame["c2w_blender"], float)
    w, h = frame["size"]
    if (
        not all(type(i) is int and i >= 12 for i in (w, h))
        or k.shape != (4,)
        or not np.isfinite(k).all()
        or min(k[:2]) <= 0
        or not (0 < k[2] < w and 0 < k[3] < h)
    ):
        raise ValueError("Invalid pinhole calibration")
    if (
        m.shape != (4, 4)
        or not np.isfinite(m).all()
        or not np.allclose(m[3], [0, 0, 0, 1], atol=1e-6)
        or not np.allclose(m[:3, :3].T @ m[:3, :3], np.eye(3), atol=1e-5)
        or not np.isclose(np.linalg.det(m[:3, :3]), 1.0, atol=1e-5)
    ):
        raise ValueError("Expected a proper rigid camera-to-world transform")
    if "c2w_cv" in frame and not np.allclose(
        m @ CV_TO_BLENDER, frame["c2w_cv"], rtol=0, atol=1e-6
    ):
        raise ValueError("Inconsistent camera matrices")
    return {k: frame[k] for k in ("key", "size", "intrinsics", "c2w_blender")}


def read_capture(root):
    info = engine.read(root / "capture.json")
    identifier(info["source"]["video_id"])
    frames = info["frames"]
    has_depth = any("depth" in f for f in frames)
    expected = "depth_samples_only" if has_depth else "poses_only"
    roles = [f["role"] for f in frames]
    if (
        info.get("mesh_imported") is not False
        or info.get("geometry_source") != expected
        or (has_depth and info.get("depth_unit_m") != 0.001)
        or len({v["key"] for v in frames}) != len(frames)
        or roles.count("reference") < 2
        or roles.count("check") > 1
        or not set(roles) <= {"reference", "check"}
    ):
        raise ValueError(
            "Expected calibrated reference views and at most one comparison view"
        )
    for f in frames:
        camera(f)
        if (
            "c2w_cv" not in f
            or "rgb" not in f
            or any(f[c] != f"{c}/{f['key']}.png" for c in ("depth", "rgb") if c in f)
        ):
            raise ValueError("Invalid evidence paths or pose")
    return info


def picture(folder, rel):
    path = (folder / rel).resolve()
    if Path(rel).is_absolute() or folder not in path.parents:
        raise ValueError("Keep images relative to the manifest folder")
    return Image.open(path, formats=["PNG", "JPEG"])


def save_depth(manifest, f, unit, out, rec):
    with picture(manifest.parent, f["depth"]) as depth:
        z = np.asarray(depth)
        if list(depth.size) != rec["size"] or z.ndim != 2 or z.dtype != np.uint16:
            raise ValueError(
                "Require registered 16-bit PNG depth and RGB at identical resolution"
            )
        mm = np.rint(z.astype(float) * (unit * 1000))
        valid = (mm > 50) & (mm < 65535) & (z < 65535)
        if valid.mean() < 0.10:
            raise ValueError(
                "Insufficient measured depth. Omit this depth field for visual comparison only."
            )
        rec.update(depth=f"depth/{rec['key']}.png", valid_fraction=float(valid.mean()))
        Image.fromarray(np.where(valid, mm, 0).astype(np.uint16)).save(
            out / rec["depth"]
        )


def normalized_pose(f, scale):
    keys = set(f) & {"c2w_cv", "w2c_cv", "c2w_blender"}
    if len(keys) != 1:
        raise ValueError("Supply exactly one explicit pose convention")
    key = keys.pop()
    pose = np.array(f[key], float)
    if pose.shape == (3, 4):
        pose = np.vstack([pose, [0, 0, 0, 1]])
    if pose.shape != (4, 4):
        raise ValueError("Expected 3x4 or 4x4 transform")
    if key == "w2c_cv":
        try:
            pose = np.linalg.inv(pose)
        except np.linalg.LinAlgError as exc:
            raise ValueError("Singular world-to-camera matrix") from exc
    elif key == "c2w_blender":
        pose = pose @ CV_TO_BLENDER
    pose[:3, 3] *= scale
    return pose


def intrinsics(value):
    k = np.asarray(value, float)
    if k.shape == (3, 3):
        fx, fy, cx, cy = k[0, 0], k[1, 1], k[0, 2], k[1, 2]
        if not np.allclose(k, [[fx, 0, cx], [0, fy, cy], [0, 0, 1]]):
            raise ValueError("Provide a rectified, zero-skew pinhole camera")
        return [float(v) for v in (fx, fy, cx, cy)]
    return k.tolist()


def ingest(manifest, out, check_key=None):
    data = engine.read(manifest)
    if not isinstance(data, dict) or not isinstance(data.get("frames"), list):
        raise TypeError("Provide a JSON object with a frames array")
    if set(data) - {
        "dataset",
        "video_id",
        "visit_id",
        "depth_unit_m",
        "pose_unit_m",
        "frames",
    }:
        raise ValueError("Only calibrated image manifests are supported")
    source = {
        "dataset": identifier(data.get("dataset", "posed")),
        "video_id": identifier(data.get("video_id", "room")),
        "visit_id": identifier(data.get("visit_id", data.get("video_id", "room"))),
    }
    rows = data["frames"]
    if any(
        not isinstance(f, dict)
        or not {"rgb", "intrinsics"} <= f.keys()
        or not isinstance(f["rgb"], str)
        or ("depth" in f and not isinstance(f["depth"], str))
        for f in rows
    ):
        raise ValueError(
            "Each view needs an RGB path, calibration and an explicit pose. Omit absent depth."
        )
    has_depth = any("depth" in f for f in rows)
    unit = float(data.get("depth_unit_m", 0))
    scale = float(data.get("pose_unit_m", 1.0))
    if (has_depth and not 0 < unit <= 1) or not 0 < scale < np.inf:
        raise ValueError("Provide pose and depth units in metres for the supplied data")
    keys = [identifier(f.get("key", f"view_{i:04d}")) for i, f in enumerate(rows)]
    if len(rows) < 2 or len(set(keys)) != len(rows):
        raise ValueError("Require at least two distinct views")
    check = (
        check_key if check_key is not None else (keys[-1] if len(rows) > 2 else None)
    )
    if (check is not None and (check not in keys or len(rows) < 3)) or len(
        {(manifest.parent / f["rgb"]).resolve() for f in rows}
    ) != len(rows):
        raise ValueError(
            "Invalid check key, fewer than two references or reused RGB image"
        )
    out.mkdir(parents=True)
    for d in ("rgb", "work"):
        (out / d).mkdir()
    if has_depth:
        (out / "depth").mkdir()
    frames = []
    points = []
    for i, (f, key) in enumerate(zip(rows, keys, strict=True)):
        if set(f) - {
            "key",
            "rgb",
            "depth",
            "intrinsics",
            "c2w_cv",
            "w2c_cv",
            "c2w_blender",
        }:
            raise ValueError("Unsupported view fields")
        pose = normalized_pose(f, scale)
        with picture(manifest.parent, f["rgb"]) as image:
            rec = {
                "key": key,
                "index": i,
                "role": "check" if key == check else "reference",
                "rgb": f"rgb/{key}.png",
                "size": list(image.size),
                "intrinsics": intrinsics(f["intrinsics"]),
                "c2w_cv": pose.tolist(),
                "c2w_blender": (pose @ CV_TO_BLENDER).tolist(),
            }
            camera(rec)
            image.convert("RGB").save(out / rec["rgb"])
        if "depth" in f:
            save_depth(manifest, f, unit, out, rec)
            if key != check:
                points.append(unproject(out, rec))
        frames.append(rec)
    count = 0
    if points:
        samples = np.concatenate(points)
        count = len(samples)
        if count:
            np.save(out / "work/points.npy", samples)
    centers = np.asarray([v["c2w_cv"] for v in frames if v["role"] == "reference"])[
        :, :3, 3
    ]
    baseline = float(np.ptp(centers, axis=0).max())
    engine.write(
        out / "capture.json",
        {
            "source": source,
            "origin_in_scan_m": [0.0, 0.0, 0.0],
            "pose_unit_m": scale,
            "roi_half_width_m": None,
            "frames": frames,
            "point_count": count,
            "depth_unit_m": 0.001 if has_depth else None,
            "reference_translation_span_m": baseline,
            "mesh_imported": False,
            "geometry_source": "depth_samples_only" if has_depth else "poses_only",
            "stage": "reference_only",
            "physics_verified": False,
        },
    )
    engine.write(
        out / "evidence.json",
        {
            "input_mode": "prompt",
            "images": [f["rgb"] for f in frames if f["role"] == "reference"],
            "evidence_notes": "Calibrated references only. No scan geometry, depth surfaces or projected source imagery.",
        },
    )
    return out / "capture.json"
