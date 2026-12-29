"""Local grasp regions derived from physical proxies, without world poses."""

from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.motion.io import read, write

STRATEGIES = ("top", "oblique", "side")
MAX_WIDTH = 0.088
PAD = 0.002


def require(condition, why):
    if not condition:
        raise ValueError(why)


def rot(q):
    return Rotation.from_quat(np.roll(q, -1, axis=-1)).as_matrix()


def describe(asset, info, physics):
    require(physics["body"] == "dynamic", "target must be a dynamic rigid body")
    proxies = physics["colliders"]
    regions = []

    def add(name, kind, center, span, axis=None, half=0):
        require(
            span > 0 and np.isfinite(span) and np.isfinite(center).all(),
            "invalid local region",
        )
        regions.append(
            {
                "id": name,
                "kind": kind,
                "center_m": list(center),
                "span_m": float(span),
                "axis": None if axis is None else list(axis),
                "half_extent_m": half,
                "strategies": list(STRATEGIES),
            }
        )

    for c in proxies:
        s = c["size_m"]
        pos = c["pos_m"]
        R = rot(c["quat_wxyz"])
        if c["shape"] == "sphere" and s[0] >= 0.012:
            add(c["id"], "sphere", pos, 2 * s[0])
        elif c["shape"] == "cylinder" and s[1] >= 0.012:
            add(c["id"], "cylinder", pos, 2 * s[0], R[:, 2], s[1])
        elif c["shape"] == "box" and not c["id"].startswith("side_"):
            for j in [0, 1]:
                add(c["id"] + ("-x", "-y")[j], "box", pos, 2 * s[j], R[:, j])
    geo = info.get("geometry", {})
    if (
        "radius_m" in geo
        and "height_m" in geo
        and any(c["id"].startswith("side_") for c in proxies)
    ):
        add(
            "body",
            "cylinder",
            [0, 0, geo["height_m"] * 0.5],
            geo["radius_m"] * 2,
            [0, 0, 1],
            geo["height_m"] * 0.5,
        )
    return {
        "schema": 1,
        "asset_id": asset,
        "revision": info.get("revision"),
        "frame": "asset",
        "source": "collision_geometry",
        "colliders": proxies,
        "regions": regions,
    }


def profile(scene, target):
    spec = read(scene / "scene_spec.json")
    require(target in spec["instances"], "unknown target")
    key = spec["instances"][target]["asset_id"]
    a = read(scene / "scene/assets.json")["assets"][key]
    p = read(scene / "scene/physics_spec.json")["assets"][key]
    return describe(key, a, p)


def publish(scene, target, library):
    meta = profile(scene, target)
    name = meta["asset_id"]
    require(name not in ("", ".", "..") and Path(name).name == name, "invalid asset id")
    path = library / name / ("v" + str(meta["revision"])) / "affordance.json"
    if path.exists():
        require(read(path) == meta, "profile conflict, use a new library or revision")
    else:
        write(path, meta, exclusive=True)
    return path


def bounds(proxies, R):
    """Low and high coordinates relative to the root along all three axes."""
    low = []
    high = []
    for c in proxies:
        center = R @ np.asarray(c["pos_m"])
        basis = R @ rot(c["quat_wxyz"])
        s = c["size_m"]
        if c["shape"] == "convex":
            vertices = np.asarray(c["vertices_m"], dtype=float)
            require(
                vertices.ndim == 2
                and vertices.shape[1] == 3
                and len(vertices) >= 4
                and np.isfinite(vertices).all(),
                "invalid convex vertices",
            )
            pts = vertices @ np.swapaxes(basis, -1, -2)
            low.append(center + pts.min(axis=-2))
            high.append(center + pts.max(axis=-2))
            continue
        if c["shape"] == "sphere":
            radius = s[0]
        elif c["shape"] == "box":
            radius = abs(basis) @ np.asarray(s)
        elif c["shape"] == "cylinder":
            dot = abs(basis[..., 2])
            radius = s[0] * np.sqrt(np.maximum(0, 1 - dot**2)) + s[1] * dot
        else:
            raise ValueError("unsupported proxy " + c["shape"])
        low.append(center - radius)
        high.append(center + radius)
    require(len(low) > 0, "missing proxies")
    return np.min(low, axis=0), np.max(high, axis=0)


def fitted_taper(meta):
    """Resolve a continuous stack of thin coaxial bands with a support sole."""
    parts = meta.get("colliders", [])
    sole = [p for p in parts if p["id"] == "sole" and p["shape"] == "box"]
    bands = [p for p in parts if p["shape"] == "cylinder"]
    if len(sole) != 1 or len(bands) < 2 or len(parts) != len(bands) + 1:
        return None
    if any(not r["id"].startswith("sole-") for r in meta["regions"]):
        return None
    intervals = []
    for p in bands:
        if abs(rot(p["quat_wxyz"])[2, 2]) < 0.999999:
            return None
        z = p["pos_m"][2]
        h = p["size_m"][1]
        intervals.append((z - h, z + h))
        if np.linalg.norm(p["pos_m"][:2]) > 1e-5:
            return None
    intervals.sort()
    lo, hi = intervals[0]
    for start, end in intervals[1:]:
        if start > hi + 1e-5:
            return None
        hi = max(hi, end)
    # Use the full width for the jaws, but center the pads on the sidewalls.
    low, high = bounds(parts, np.eye(3))
    if hi - lo < 0.024 or high[2] - hi > 1e-5:
        return None
    return dict(
        id="taper-body", kind="cylinder", axis=[0.0, 0.0, 1.0],
        center_m=[0.0, 0.0, (lo + hi) / 2],
        span_m=2 * float(np.max(np.abs([low[:2], high[:2]]))),
        half_extent_m=(hi - lo) / 2, strategies=list(STRATEGIES),
    )


def local_regions(meta, region):
    if region == "taper-body":
        body = fitted_taper(meta)
        return [body] if body is not None else []
    regions = meta["regions"]
    parts = meta.get("colliders", [])
    # Fitted hulls, stabilizing soles and bands belong to one object. A small
    # component's width is not a valid estimate of the required jaw opening.
    if any(c["shape"] == "convex" for c in parts):
        low, high = bounds(parts, np.eye(3))
        regions = [
            dict(
                id="envelope-" + axis,
                kind="box",
                center_m=((low + high) / 2).tolist(),
                span_m=float(high[j] - low[j]),
                axis=np.eye(3)[j].tolist(),
                half_extent_m=0,
                strategies=list(STRATEGIES),
            )
            for j, axis in enumerate(("x", "y"))
        ]
    if region is not None:
        return [r for r in regions if r["id"] == region]
    return sorted(
        regions, key=lambda r: (r["span_m"] + 2 * PAD > MAX_WIDTH, -r["span_m"])
    )


def jaw(region, R, yaw, offset):
    """Project the local closing axis, respecting parallel jaw symmetry."""
    require(region["span_m"] + 2 * PAD <= MAX_WIDTH, "insufficient jaw clearance")
    p = R @ np.asarray(region["center_m"])
    require(np.isfinite(offset) and abs(offset) <= 0.05, "offset limit")
    if region["kind"] == "sphere":
        require(abs(offset) <= 0.45 * region["span_m"], "outside sphere region")
        return p + np.array([0, 0, offset]), yaw
    axis = R @ np.asarray(region["axis"])
    if region["kind"] == "box":
        require(
            abs(axis[2]) < 0.15 and offset == 0,
            "box jaw direction or offset unsupported",
        )
        angle = np.arctan2(axis[1], axis[0])
    else:
        require(
            abs(offset) + 0.008 <= region["half_extent_m"], "outside cylinder region"
        )
        p = p + offset * axis
        if abs(axis[2]) > 0.94:
            return p, yaw
        require(abs(axis[2]) < 0.20, "inclined cylinder outside profile")
        angle = np.arctan2(axis[0], -axis[1])
    return p, (angle + np.pi / 2) % np.pi - np.pi / 2
