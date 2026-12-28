"""Small 2D sections of the actual 3D test geometry for offline inspection."""

import numpy as np
from shapely.geometry import MultiLineString
from shapely.ops import linemerge

from .common import transform


def paths(vt, M):
    """Intersect triangles with a near-centre plane. Units are mm."""
    v, faces = vt
    p = transform(v, M)
    h = p[:, 1] - 0.017
    positive = h[faces] > 0
    keep = positive.any(1) & ~positive.all(1)
    indices = faces[keep]
    if not len(indices):
        return ""
    ij = np.roll(indices, 1, axis=1)
    cut = (h[indices] > 0) != (h[ij] > 0)
    i, j = indices[cut], ij[cut]
    r = (h[i] / (h[i] - h[j]))[:, None]
    x = p[i] + (p[j] - p[i]) * r
    lines = x[:, [0, 2]].reshape(-1, 2, 2).round(3)
    lines = lines[np.any(lines[:, 0] != lines[:, 1], axis=1)]
    if not len(lines):
        return ""
    merged = linemerge(MultiLineString(lines.tolist()))
    text = []
    for g in getattr(merged, "geoms", [merged]):
        coords = g.simplify(0.08, preserve_topology=False).coords
        text.append("M" + " ".join(f"{a:.2f},{-b:.2f}" for a, b in coords))
    return "".join(text)


def section(skin, proxy, pair, row):
    if row is None:
        return {}
    mt = np.array(row["frame"])
    obj = np.linalg.inv(mt)
    # The section x axis follows the closing axis, z points out.
    F = np.eye(4)
    F[:3, :3] = np.array([[0, 1, 0], [0, 0, -1], [-1, 0, 0]])
    F[2, 3] = row["tcp_mm"]
    obj = F @ obj
    fingers = []
    for (_, _, T, sign, vt), q in zip(pair, row["offsets_mm"], strict=True):
        t = F @ T
        t[0, 3] += q * sign
        fingers.append(paths(vt, t))
    corners = transform(proxy[0], obj)[:, [0, 2]]
    W = max(abs(corners[:, 0]).max() + 20, 55)
    return {
        "visual": paths(skin, obj),
        "collision": paths(proxy, obj),
        "fingers": fingers,
        "view": [
            round(-W, 2),
            round(-max(45, corners[:, 1].max() + 8), 2),
            round(W * 2, 2),
            round(
                max(45, corners[:, 1].max() + 8) - min(-26, corners[:, 1].min() - 8), 2
            ),
        ],
        "source": row["source"],
        "region": row["region"],
        "yaw_deg": row["yaw_deg"],
    }
