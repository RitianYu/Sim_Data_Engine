"""Camera projection and depth checks for independently authored rooms."""

import numpy as np
from PIL import Image

from real2sim import engine
from real2sim.inputs.posed import camera, read_capture


def project(v, r):
    fx, fy, cx, cy = r["intrinsics"]
    T = np.array(r["c2w_cv"], dtype=np.float32)
    xyz = (v - T[:3, 3]) @ T[:3, :3]
    uv = xyz[:, :2] / np.maximum(xyz[:, 2:], 0.05)
    uv *= np.array([fx, fy], dtype=np.float32)
    uv += np.array([cx, cy], dtype=np.float32)
    return uv, xyz[:, 2]


def depth_samples(out, info, camera, predicted):
    truth = np.asarray(Image.open(out / camera["depth"]))[6::12, 6::12] * 0.001
    good = (truth > 0.05) & (truth < 65.535)
    if info["roi_half_width_m"] is not None:
        y, x = np.mgrid[6 : camera["size"][1] : 12, 6 : camera["size"][0] : 12]
        fx, fy, cx, cy = camera["intrinsics"]
        rays = np.stack([(x - cx) / fx, (y - cy) / fy, np.ones_like(x)], axis=-1)
        pose = np.asarray(camera["c2w_cv"])
        hit = truth[..., None] * (rays @ pose[:3, :3].T) + pose[:3, 3]
        good &= (abs(hit[..., :2]) <= info["roi_half_width_m"]).all(axis=2)
    if predicted.shape != truth.shape or not np.isfinite(predicted).all():
        raise ValueError("Invalid depth ray grid")
    return truth, predicted, good


def metrics(out, info, camera, predicted, reprojection):
    truth, predicted, good = depth_samples(out, info, camera, predicted)
    mask = good & (predicted > 0.05)
    if (
        not np.isfinite(reprojection["max_error_px"])
        or reprojection["max_error_px"] > 0.5
    ):
        raise ValueError("Blender projection mismatch")
    if mask.sum() < 100:
        raise ValueError("Insufficient depth overlap")
    error = abs(predicted[mask] - truth[mask])
    return {
        "status": "authored_comparison",
        "key": camera["key"],
        "role": camera["role"],
        "projection": reprojection,
        "depth_samples": int(mask.sum()),
        "valid_coverage": float(mask.sum() / good.sum()),
        "median_error_m": float(np.median(error)),
        "p90_error_m": float(np.quantile(error, 0.9)),
        "within_5cm_on_overlap": float((error < 0.05).mean()),
        "scene_verified": False,
    }


def verify_room(capture, blend, out, *, seen_all=False):
    """Pass only calibration to Blender and compare depths in the parent process."""
    if blend.suffix.lower() != ".blend" or not blend.is_file():
        raise ValueError("Provide an authored Blender room")
    info = read_capture(capture)
    frames = [dict(f, role="reference") if seen_all else f for f in info["frames"]]
    video = info["source"]["video_id"]
    cameras = [dict(camera(v), measure_depth="depth" in v) for v in frames]
    out.mkdir(parents=True)
    (out / "work").mkdir()
    engine.write(out / "cameras.json", {"id": video, "frames": cameras})
    engine.blender(
        out,
        "check",
        "--disable-autoexec",
        "--python",
        engine.BASE / "backends/blender/scan.py",
        "--",
        blend,
        out,
    )
    audit = engine.read(out / "audit.json")
    rows = []
    for i, v in enumerate(frames):
        projection = audit["cameras"][v["key"]]
        if "depth" in v:
            result = metrics(capture, info, v, np.load(out / f"{i}.npy"), projection)
        else:
            if not 0 <= projection["max_error_px"] <= 0.5:
                raise ValueError("Blender projection mismatch")
            result = {
                "key": v["key"],
                "role": v["role"],
                "projection": projection,
                "status": "calibration_only",
                "depth_samples": 0,
                "scene_verified": False,
            }
        rows.append(result)
    engine.write(
        out / "metrics.json",
        {
            "video_id": video,
            "blend": str(blend),
            "frames": rows,
            "scene_verified": False,
        },
    )
    return out / "metrics.json"
