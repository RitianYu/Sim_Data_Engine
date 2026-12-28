"""Static geometry audit. All distances here and in reports are millimetres."""

import numpy as np
from scipy.spatial.transform import Rotation


def grade(d):
    if d is None:
        return "U"
    if not np.isfinite(d) or d < 0:
        raise ValueError("invalid discrepancy")
    return "A" if d <= 0.5 else "B" if d <= 1 else "C" if d <= 3 else "D"


def transform(points, mat):
    return points @ mat[:3, :3].T + mat[:3, 3]


def pose(a, index):
    m = np.eye(4)
    q = a["xquat"][-1, index].astype(float)
    m[:3, :3] = Rotation.from_quat(np.roll(q, -1)).as_matrix()
    m[:3, 3] = a["xpos"][-1, index].astype(float) * 1000
    return m


def grid(lo, hi, n):
    x, y = [
        np.linspace(a, b, count, endpoint=False) + (b - a) / (2 * count)
        for a, b, count in zip(lo, hi, np.broadcast_to(n, 2))
    ]
    return np.stack(np.meshgrid(x, y), axis=-1).reshape(-1, 2)


def mm(d):
    return round(float(d), 4)


def percentile(a, p=95):
    return mm(np.percentile(a, p)) if len(a) else None
