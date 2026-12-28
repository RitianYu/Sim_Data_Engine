"""Embree ray tests on the published work area. Arrays use millimetres."""

import numpy as np
from embreex.mesh_construction import TriangleMesh
from embreex.rtcore_scene import EmbreeScene

from .common import grid, mm, percentile, transform


class Rays:
    def __init__(self, vt):
        self.scene = EmbreeScene()
        self.geom = TriangleMesh(
            self.scene,
            np.ascontiguousarray(vt[0], np.float32),
            np.ascontiguousarray(vt[1], np.int32),
        )
        self.lo, self.hi = vt[0].min(0), vt[0].max(0)

    def cast(self, xyz, vector):
        directions = np.broadcast_to(vector, xyz.shape).astype(
            "f", order="C", copy=True
        )
        hit = self.scene.run(
            np.ascontiguousarray(xyz, np.float32), directions, output=1
        )
        return np.where(hit["primID"] >= 0, hit["tfar"].astype(float), np.nan)

    def vertical(self, xy, z, sign=-1):
        origins = np.column_stack((xy, np.broadcast_to(z, len(xy))))
        return z + sign * self.cast(origins, [0, 0, sign])


def envelope(v, p):
    """Compare first hits on common rays and retain silhouettes separately."""
    low = np.minimum(v.lo, p.lo)
    high = np.maximum(v.hi, p.hi)
    residuals = []
    n = missed = 0
    for axis in range(3):
        uv = [i for i in range(3) if i != axis]
        xy = grid(low[uv], high[uv], 33)
        for sign in (-1, 1):
            x = np.zeros((len(xy), 3))
            x[:, uv] = xy
            x[:, axis] = low[axis] - 2 if sign > 0 else high[axis] + 2
            vector = np.eye(3)[axis] * sign
            a, b = v.cast(x, vector), p.cast(x, vector)
            ok = np.isfinite(a) & np.isfinite(b)
            n += int((np.isfinite(a) | np.isfinite(b)).sum())
            missed += int((np.isfinite(a) ^ np.isfinite(b)).sum())
            residuals.extend(a[ok] - b[ok])
    if not residuals:
        raise ValueError("no common surface samples")
    return {
        "shared": len(residuals),
        "silhouette_miss_fraction": round(missed / n, 5),
        "p95_mm": percentile(np.abs(residuals)),
        "proxy_out_mm": mm(max(0, max(residuals))),
        "visual_out_mm": mm(max(0, -min(residuals))),
    }


def panel(part, env, physics):
    # Probe an area grid with <= 15 mm spacing. Look down from 30 mm above.
    _, dims, M = part
    if abs(M[2, 2] - 1) > 1e-5:
        raise ValueError("expected horizontal support")
    xy = grid(
        -dims[:2] / 2, dims[:2] / 2, np.maximum(5, np.ceil(dims[:2] / 15).astype(int))
    )
    xy = xy @ M[:2, :2].T + M[:2, 3]
    z = M[2, 3] + dims[2] / 2
    actual = physics.vertical(xy, z + 30)
    visual = env.vertical(xy, z + 30)
    valid = abs(actual - z) < 0.05
    seen = valid & np.isfinite(visual) & (abs(visual - z) <= 30)
    delta = visual[seen] - actual[seen]
    return {
        "z_mm": mm(z),
        "samples": len(xy),
        "exposed": int(valid.sum()),
        "missing": int(valid.sum() - seen.sum()),
        "p95_mm": percentile(np.abs(delta)),
        "median_mm": percentile(delta, 50),
        "over_1mm": int((np.abs(delta) > 1).sum()),
        "over_3mm": int((np.abs(delta) > 3).sum()),
    }


def foundation(v, env, physics, z, vertices):
    """Sample the bottom envelope, checking for air gaps or intrusion locally."""
    xy = grid(v.lo[:2], v.hi[:2], 31)
    bottom = v.vertical(xy, v.lo[2] - 2, 1)
    hits = np.isfinite(bottom)
    xy, bottom = xy[hits], bottom[hits]
    # Avoid false suspension on round objects where grid rays miss the pole.
    near = np.unique(vertices[vertices[:, 2] <= v.lo[2] + 0.2], axis=0)
    step = max(1, len(near) // 256)
    near = near[::step]
    xy = np.concatenate((xy, near[:, :2]))
    bottom = np.concatenate((bottom, near[:, 2]))
    a, b = env.vertical(xy, z + 25), physics.vertical(xy, z + 25)
    ok = np.isfinite(a) & np.isfinite(b) & (abs(a - z) <= 30) & (abs(b - z) <= 30)
    delta = (bottom - a)[ok]
    if not len(delta):
        return {"samples": 0, "gap_mm": None, "status": "unresolved"}
    # Use the fifth lowest ray or fewer for sparse footprints.
    rank = min(4, len(delta) - 1)
    g = mm(np.partition(delta, rank)[rank])
    if g > 0:
        g = mm(delta.min())
    return {
        "samples": len(delta),
        "missing": int(len(bottom) - len(delta)),
        "gap_mm": g,
        "min_mm": mm(delta.min()),
        "max_surface_delta_mm": mm(max(abs(a[ok] - b[ok]))),
        "shape_bottom_mm": mm(v.lo[2] - z),
        "status": "intrusion" if g < -1.001 else "suspended" if g > 1.001 else "near",
    }


def structure(parts, env, physics):
    """Compare exposed faces of the frame, rails, shelves and dividers.

    Restrict to surfaces exposed from a short distance. A miss is not a
    measured distance. Keep raw counts per part, independent of pick grades.
    """
    if not parts:
        return {}
    ids, start, dirs = [], [], []
    for key, (_, dims, m) in parts.items():
        for axis in range(3):
            uv = [i for i in range(3) if i != axis]
            xy = grid(-dims[uv] / 2, dims[uv] / 2, 5)
            for sign in (-1, 1):
                xyz = np.zeros((len(xy), 3))
                xyz[:, uv] = xy
                xyz[:, axis] = sign * (dims[axis] / 2 + 15)
                start.extend(transform(xyz, m))
                dirs.extend([-sign * m[:3, axis]] * len(xy))
                ids.extend([key] * len(xy))
    start, dirs, ids = np.array(start), np.array(dirs), np.array(ids)
    p = physics.cast(start, dirs)
    v = env.cast(start, dirs)
    out = {}
    for key in parts:
        ok = (abs(p - 15) < 0.05) & (ids == key)
        seen = ok & np.isfinite(v) & (v < 45)
        out[key] = {
            "exposed": int(ok.sum()),
            "unpaired": int((ok & ~seen).sum()),
            "over_3mm": int((abs(v[seen] - p[seen]) > 3).sum()),
            "p95_mm": percentile(abs(v[seen] - p[seen])),
        }
    return out
