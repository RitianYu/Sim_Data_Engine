"""Estimate a stack of offset cylinders from an upright, near-round skin (mm)."""

import numpy as np


def circular_fit(xy):
    design = np.column_stack((xy * 2, np.ones(len(xy))))
    cx, cy, _ = np.linalg.lstsq(design, np.square(xy).sum(axis=1), rcond=None)[0]
    radius = np.linalg.norm(xy - [cx, cy], axis=1)
    med = np.median(radius)
    return np.array([cx, cy, med]), np.percentile(abs(radius - med), 95)


def stack(samples, lo, step, tolerance):
    groups = []
    i = 0
    while i < len(samples):
        j = i + 1
        while j < len(samples):
            if (
                np.linalg.norm(np.ptp(samples[i : j + 1, :2], axis=0))
                + np.ptp(samples[i : j + 1, 2])
                > 2 * tolerance
            ):
                break
            j += 1
        groups.append((i, j))
        i = j
    # Do not create fragile sub-millimetre layers. Keep the outer lip on short steps.
    while len(groups) > 1:
        i = min(range(len(groups)), key=lambda k: groups[k][1] - groups[k][0])
        a, b = groups[i]
        if (b - a) * step >= 1.15:
            break
        choices = [k for k in [i - 1, i + 1] if 0 <= k < len(groups)]

        def distance(k, a=a, b=b):
            m, n = groups[k]
            return np.linalg.norm(
                np.median(samples[a:b], 0) - np.median(samples[m:n], 0)
            )

        k = min(choices, key=distance)
        j = min(i, k)
        groups[j : j + 2] = [(groups[j][0], groups[j + 1][1])]
    parts = []
    for i, (a, b) in enumerate(groups):
        x, y, r = np.median(samples[a:b], 0)
        z = lo + (a + b) * step / 2
        parts.append(
            {
                "id": f"section_{i:02}",
                "shape": "cylinder",
                "pos_m": [float(u / 1000) for u in (x, y, z)],
                "size_m": [float(r / 1000), float(step * (b - a) / 2000)],
                "quat_wxyz": [1, 0, 0, 0],
            }
        )
    return parts


def flat_base(parts):
    """Keep the measured support plane, using an inscribed box for flat contact."""
    first = parts[0]
    r, h = first["size_m"]
    if h < 0.003:
        raise ValueError("no room for stable base within lowest section")
    half = min(0.002, h * 0.35)
    xy = first["pos_m"][:2]
    z = first["pos_m"][2]
    box = {
        "id": "sole",
        "shape": "box",
        "size_m": [0.69 * r, 0.69 * r, half],
        "pos_m": [*xy, z - h + half],
        "quat_wxyz": [1, 0, 0, 0],
    }
    cylinder = dict(first, size_m=[r, h - half], pos_m=[*xy, z + half])
    return [box, cylinder, *parts[1:]]


def fit(shell, tolerance=0.42):
    lo, hi = shell.lo[2], shell.hi[2]
    if not (5 < hi - lo < 500 and 0.2 <= tolerance <= 1.0):
        raise ValueError("unsupported profile size or tolerance")
    n = int(np.ceil((hi - lo) / 0.32))
    step = (hi - lo) / n
    angles = np.arange(96) * np.pi / 48
    unit = np.stack([np.cos(angles), np.sin(angles), np.zeros(96)], axis=1)
    reach = np.linalg.norm(np.maximum(abs(shell.hi[:2]), abs(shell.lo[:2]))) + 5
    start = np.tile(reach * unit, (n, 1))
    start[:, 2] = np.repeat(lo + step * (np.arange(n) + 0.5), 96)
    radii = (reach - shell.cast(start, -np.tile(unit, (n, 1)))).reshape(n, -1)
    samples = []
    residuals = []
    indices = []
    for i, row in enumerate(radii):
        valid = np.isfinite(row) & (row > 0)
        if valid.mean() < 0.9:
            continue
        result, error = circular_fit(unit[valid, :2] * row[valid, None])
        if result[2] < 1:
            continue
        if error > max(1.1, 0.14 * result[2]):
            raise ValueError("asymmetric section, manual review required")
        indices.append(i)
        samples.append(result)
        residuals.append(float(error))
    if (
        not indices
        or indices[0] * step > 1.2
        or max(np.diff(indices), default=1) > 2
        or (n - 1 - indices[-1]) * step > 6
    ):
        raise ValueError("insufficient or disconnected surface")
    count = indices[-1] + 1
    rows = np.array(
        [np.interp(np.arange(count), indices, v) for v in np.array(samples).T]
    ).T
    requested = tolerance
    parts = stack(rows, lo, step, tolerance)
    while len(parts) > 40 and tolerance < 1:
        tolerance = min(1.0, round(tolerance + 0.08, 4))
        parts = stack(rows, lo, step, tolerance)
    if len(parts) > 40:
        raise ValueError("profile too complex")
    return parts, {
        "requested_tolerance_mm": requested,
        "z_samples": n,
        "paired": len(samples),
        "rays_per_level": len(unit),
        "bottom_extended_mm": float(indices[0] * step),
        "top_omitted_mm": float((n - count) * step),
        "worst_radial_p95_mm": max(residuals),
        "tolerance_mm": tolerance,
    }
