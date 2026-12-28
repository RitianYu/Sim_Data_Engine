"""Deterministic convex proxy candidates in local millimetres, independent of task outcomes."""

import itertools

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import ConvexHull, QhullError


def compact(points, cap=60, tolerance=0.16):
    """Retain extreme points, then refine the least well supported face."""
    if len(points) < 4 or min(np.ptp(points, axis=0)) < 0.3:
        return None
    try:
        h = ConvexHull(points)
        if h.volume < 1.0:
            return None
        v = points[h.vertices]
        if len(v) > cap:
            sel = list(
                dict.fromkeys(
                    np.r_[np.argmin(v, axis=0), np.argmax(v, axis=0)].tolist()
                )
            )
            if np.linalg.matrix_rank(v[sel] - v[sel[0]]) < 3:
                sel.extend(
                    hidx
                    for hidx in np.linspace(0, len(v) - 1, 12, dtype=int)
                    if hidx not in sel
                )
            for _ in range(25):
                if len(sel) >= cap:
                    break
                eq = ConvexHull(v[sel]).equations
                scores = (v @ eq[:, :3].T + eq[:, 3]).max(axis=1)
                if scores.max() <= tolerance:
                    break
                chosen = []
                for j in np.argsort(-scores)[:100]:
                    if scores[j] <= tolerance or len(chosen) >= min(6, cap - len(sel)):
                        break
                    if not chosen or np.min(
                        np.linalg.norm(v[chosen] - v[j], axis=1)
                    ) > max(1.0, scores.max() * 0.65):
                        chosen.append(int(j))
                sel += chosen
            v = v[sel]
        v = (v * 0.001).astype(np.float32).astype(float)
        h = ConvexHull(v)
        tri = h.simplices.copy()
        a, b, c = v[tri].transpose(1, 0, 2)
        bad = (np.cross(b - a, c - a) * h.equations[:, :3]).sum(1) < 0
        tri[bad] = tri[bad, ::-1]
        return {
            "shape": "convex",
            "vertices_m": v.tolist(),
            "faces": tri.tolist(),
            "size_m": (np.ptp(v, 0) * 0.5).tolist(),
            "pos_m": [0, 0, 0],
            "quat_wxyz": [1, 0, 0, 0],
        }
    except QhullError:
        return None


def split_points(tri, axis, lo, hi):
    """Clip a triangle soup to a slab without introducing cross-section holes."""
    d = tri @ axis
    keep = (d.max(1) >= lo) & (d.min(1) <= hi)
    t = tri[keep]
    d = d[keep]
    if not len(t):
        return np.empty((0, 3))
    out = [t[(d >= lo) & (d <= hi)]]
    prev = np.roll(d, 1, axis=1)
    for h in (lo, hi):
        mask = (d - h) * (prev - h) < 0
        i, j = np.nonzero(mask)
        if len(i):
            w = ((h - d[i, j]) / (prev[i, j] - d[i, j]))[:, None]
            out.append((1 - w) * t[i, j] + w * t[i, j - 1])
    return np.unique(np.concatenate(out).round(5), axis=0)


def slabs(v, t, axis, n):
    points = v[np.unique(t)] @ axis
    cuts = np.linspace(points.min(), points.max(), n + 1)
    return [
        part
        for a, b in itertools.pairwise(cuts)
        if (part := compact(split_points(v[t], axis, a, b))) is not None
    ]


def sectors(v, t, count):
    # Include exact edge crossings with radial half planes. Only use this for
    # axial openings centred on the body origin.
    width = 2 * np.pi / count
    theta = np.arctan2(v[:, 1], v[:, 0])
    edges = np.unique(
        np.sort(np.vstack((t[:, [0, 1]], t[:, [0, 2]], t[:, [1, 2]])), axis=1), axis=0
    )
    a, b = v[edges[:, 0]], v[edges[:, 1]]
    seams = []
    for j in range(count):
        phi = j * width
        d = np.array([np.cos(phi), np.sin(phi), 0])
        n = np.array([-d[1], d[0], 0])
        u = a @ n
        w = b @ n
        m = u * w < 0
        p = a[m] + (b[m] - a[m]) * (u[m] / (u[m] - w[m]))[:, None]
        seams.append(p[p @ d >= 0])
    parts = []
    for i in range(count):
        delta = np.abs(np.angle(np.exp(1j * (theta - (i + 0.5) * width))))
        part = compact(
            np.vstack(
                (v[delta <= 0.5 * width + 1e-6], seams[i], seams[(i + 1) % count])
            )
        )
        if part:
            parts.append(part)
    return parts


def components(v, t):
    _, merged = np.unique(v.round(4), axis=0, return_inverse=True)
    edges = merged.reshape(-1)[t]
    x = edges.flatten()
    graph = coo_matrix(
        (np.ones(len(x)), (x, np.roll(edges, 1, axis=1).flatten())),
        shape=(int(x.max()) + 1,) * 2,
    )
    _, labels = connected_components(graph, directed=False)
    ids = labels[merged.reshape(-1)]
    faces = ids[t[:, 0]]
    groups = []
    for j in np.argsort(-np.bincount(faces))[:160]:
        points = v[ids == j]
        if len(points) < 4:
            continue
        ext = np.ptp(points, axis=0)
        if np.prod(ext) < 10 or min(ext) < 0.3:
            continue
        groups.append((np.prod(ext), points, t[faces == j]))
    return sorted(groups, key=lambda p: -p[0])


def decompose(v, t, groups):
    parts = []
    for number, (_, points, faces) in enumerate(groups[:24]):
        if len(parts) >= 40:
            break
        if number < 3 and max(np.ptp(points, axis=0)) > 16:
            axis = np.eye(3)[np.argmax(np.ptp(points, axis=0))]
            chunk = slabs(v, faces, axis, 4) if len(groups) < 10 else []
            # Restrict the cuts to this component's extent.
            if len(chunk) >= 3:
                parts.extend(chunk)
                continue
        hull = compact(points)
        if hull:
            parts.append(hull)
    return parts


def measure_opening(shell):
    scale = min(np.ptp(np.stack([shell.lo, shell.hi]), axis=0)[:2]) * 0.5
    a = np.arange(32) * np.pi / 16
    xy = np.stack([np.cos(a), np.sin(a)], axis=1)
    cells = np.vstack([xy * scale * r for r in (0, 0.04, 0.08, 0.15, 0.25, 0.40, 0.55)])
    roof = shell.vertical(cells, shell.hi[2] + 1).reshape(-1, 32)
    holes = (~np.isfinite(roof)).mean(1)
    deep = (
        ~np.isfinite(roof) | (roof < shell.hi[2] - 0.42 * (shell.hi[2] - shell.lo[2]))
    ).mean(1)
    return (
        bool(
            holes[0] > 0.5
            and holes[1] > 0.65
            or deep[2] > 0.8
            and deep[3] > 0.8
            and deep[4] > 0.75
        ),
        cells,
        roof.flatten(),
    )


def proposals(v, t, opening):
    extent = np.ptp(v, axis=0)
    if not opening:
        h = compact(v)
        if h:
            yield "hull", [h]
    groups = components(v, t)
    if 1 < len(groups) < 100:
        yield "components", decompose(v, t, groups)
    if opening:
        yield "sectors", sectors(v, t, 16)
    for dim in sorted({2, int(np.argmax(extent))}):
        yield (
            f"slabs_{'xyz'[dim]}",
            slabs(v, t, np.eye(3)[dim], max(6, min(15, round(extent[dim] / 7)))),
        )
    if len(groups) >= 3 or max(extent) / min(extent) > 1.5:
        axis = np.linalg.eigh(np.cov(v.T))[1][:, -1]
        yield "principal_sections", slabs(v, t, axis, 10)


def clip_half(tri, normal, offset):
    """Half-space triangle clipping, retaining new edges for subsequent cuts."""
    d = tri @ normal - offset
    positive = d >= 0
    count = positive.sum(axis=1)
    pieces = [tri[count == 3]]
    for n in (1, 2):
        i, j = np.nonzero((count == n)[:, None] & (positive == (n == 1)))
        if not len(i):
            continue
        a = tri[i, j]

        def intersect(k, i=i, j=j, a=a):
            w = (d[i, j] / (d[i, j] - d[i, k]))[:, None]
            return a + w * (tri[i, k] - a)

        u = intersect(j - 1)
        v = intersect((j + 1) % 3)
        if n == 1:
            pieces.append(np.stack([a, v, u], axis=1))
        else:
            b = tri[i, (j + 1) % 3]
            c = tri[i, j - 1]
            pieces.extend((np.stack([v, b, c], axis=1), np.stack([u, v, c], axis=1)))
    return np.concatenate(pieces)


def banded(v, t, n, bands, angular):
    """Split by height and either azimuth or a second Cartesian dimension."""
    z = np.array([0.0, 0.0, 1.0])
    # A short rim and narrower centre can be joined by a single angular hull.
    heights = v[:, 2]
    cuts = heights.min() + np.asarray(bands) * np.ptp(heights)
    axis = np.eye(3)[np.argmax(np.ptp(v[:, :2], axis=0))]
    bounds = np.linspace(min(v @ axis), max(v @ axis), n + 1)
    parts = []
    for i in range(n):
        tri = v[t]
        if angular:
            a, b = 2 * np.pi * np.array([i, i + 1]) / n
            tri = clip_half(tri, np.array([-np.sin(a), np.cos(a), 0]), 0.0)
            tri = clip_half(tri, np.array([np.sin(b), -np.cos(b), 0]), 0.0)
        else:
            tri = clip_half(tri, axis, bounds[i])
            tri = clip_half(tri, -axis, -bounds[i + 1])
        for a, b in itertools.pairwise(cuts):
            # Avoid capturing coplanar caps of an adjoining band.
            inner = tri[
                (tri[:, :, 2].max(1) > a + 1e-5) & (tri[:, :, 2].min(1) < b - 1e-5)
            ]
            part = compact(split_points(inner, z, a, b))
            if part:
                parts.append(part)
    return parts


def stable_foot(parts):
    """Replace only the bottom of one closed convex support, in millimetres."""
    if not parts or any(p["shape"] != "convex" or any(p["pos_m"]) for p in parts):
        raise ValueError("need local convex parts")
    bottoms = [min(np.asarray(p["vertices_m"])[:, 2]) * 1000 for p in parts]
    i = int(np.argmin(bottoms))
    z = bottoms[i]
    h = 1.5
    if sum(x < z + h for x in bottoms) != 1 or len(parts) >= 48:
        raise ValueError("no isolated bottom piece")
    p = parts[i]
    v = np.asarray(p["vertices_m"]) * 1000
    tri = v[np.asarray(p["faces"])]
    normal = np.array([0.0, 0.0, 1.0])
    cut = split_points(tri, normal, z + h, v[:, 2].max() + 0.01)
    body = compact(cut)
    if not body:
        raise ValueError("thin support")
    # Select a rectangle inside the hull at 0.85 mm above its base.
    level = z + 0.85
    rim = split_points(tri, normal, level, level)
    if len(rim) < 3:
        raise ValueError("incomplete contour")
    a = ConvexHull(rim[:, :2]).equations
    half = np.ptp(rim[:, :2], axis=0) * 0.5
    bounds = -a[:, 2] / np.maximum(np.abs(a[:, :2]) @ half, 1e-9)
    half *= min(1.0, bounds.min()) * 0.94
    if min(half) < 3.0:
        raise ValueError("off-centre or narrow support")
    box = {
        "id": "sole",
        "shape": "box",
        "size_m": [*(half * 0.001).tolist(), h * 0.0005],
        "pos_m": [0.0, 0.0, (z + 0.5 * h) * 0.001],
        "quat_wxyz": [1, 0, 0, 0],
    }
    body["id"] = p["id"]
    return [box, *parts[:i], body, *parts[i + 1 :]]


def refinements(v, t, opening):
    if opening:
        yield "ring_stack", banded(v, t, 12, [0, 0.15, 0.5, 0.85, 1], True)
        yield "ring_thirds", banded(v, t, 16, [0, 0.333, 0.667, 1], True)
        yield "ring_rims", banded(v, t, 16, [0, 0.10, 0.90, 1], True)
    else:
        yield "fine_z", slabs(v, t, np.eye(3)[2], 28)
        yield "grid", banded(v, t, 8, np.linspace(0, 1, 7), False)
        yield "grid_fine", banded(v, t, 4, np.linspace(0, 1, 13), False)
