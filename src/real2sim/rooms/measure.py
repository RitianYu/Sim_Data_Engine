"""Optional sparse measurements using matched pixels, never a renderable mesh."""

import numpy as np

from real2sim import engine
from real2sim.inputs.posed import identifier, read_capture


def triangulate(views, observations):
    if len(observations) < 2 or not set(observations) <= views.keys():
        raise ValueError("Each landmark requires at least two known reference views")
    centers = []
    rays = []
    for key, xy in observations.items():
        frame = views[key]
        point = np.asarray(xy, float)
        if point.shape != (2,) or not ((point >= 0) & (point < frame["size"])).all():
            raise ValueError(
                "Landmarks must be pixel pairs in the original unrotated image"
            )
        fx, fy, cx, cy = frame["intrinsics"]
        pose = np.array(frame["c2w_cv"])
        ray = pose[:3, :3] @ [(point[0] - cx) / fx, (point[1] - cy) / fy, 1.0]
        centers.append(pose[:3, 3])
        rays.append(ray / np.linalg.norm(ray))
    rays = np.array(rays)
    angle = float(np.degrees(np.arccos(np.clip(abs(rays @ rays.T).min(), 0, 1))))
    if angle < 1:
        raise ValueError("Insufficient parallax for this landmark")
    # Minimise squared distance to the observed rays in world coordinates.
    normal = np.eye(3) - rays[:, :, None] * rays[:, None, :]
    xyz = np.linalg.solve(normal.sum(axis=0), np.einsum("nij,nj->i", normal, centers))
    errors = {}
    for key, pixel in observations.items():
        frame = views[key]
        pose = np.array(frame["c2w_cv"])
        fx, fy, cx, cy = frame["intrinsics"]
        x, y, z = pose[:3, :3].T @ (xyz - pose[:3, 3])
        if z <= 0:
            raise ValueError("Landmark falls behind a camera")
        errors[key] = float(
            np.linalg.norm(np.array([x * fx / z + cx, y * fy / z + cy]) - pixel)
        )
    return {
        "xyz_m": xyz.tolist(),
        "max_parallax_deg": angle,
        "reprojection_error_px": errors,
    }


def measure(capture, landmarks, out):
    info = read_capture(capture)
    views = {v["key"]: v for v in info["frames"] if v["role"] == "reference"}
    marks = engine.read(landmarks)
    if not marks:
        raise ValueError("No measured points")
    values = {identifier(k): triangulate(views, v) for k, v in marks.items()}
    out.parent.mkdir(parents=True, exist_ok=True)
    engine.write(
        out,
        {
            "video_id": info["source"]["video_id"],
            "landmarks": values,
            "source": "calibrated_rays",
            "scene_verified": False,
        },
    )
    return out
