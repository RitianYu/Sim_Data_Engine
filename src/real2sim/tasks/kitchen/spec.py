"""Kitchen table fixture and prop dimensions, metres, +Z up. X across table."""

import math
import os
from pathlib import Path

ROOT = Path(os.environ["REAL2SIM_ASSETS"])
TABLE = (1.2, 0.8, 0.76)
XY = {
    "tomato_A": (0.166, -0.113),
    "tomato_B": (-0.165, -0.033),
    "bowl": (-0.067, -0.18),
    "mug": (0.311, 0.132),
    "bottle": (0.467, 0.214),
    "bananas": (0.368, -0.158),
}
R = {"tomato_A": 0.032, "tomato_B": 0.034}
# Outer radii and height of the spun stainless bowl
PROFILE = [
    (0.051, 0.002),
    (0.064, 0.010),
    (0.077, 0.024),
    (0.087, 0.041),
    (0.094, 0.059),
    (0.098, 0.078),
]


def banana(i, t):
    # a common crown with four radially separated yellow fruits
    d = i - 1.5
    x = -0.096 + (0.188 + 0.012 * math.cos(i)) * t
    y = 0.020 - 0.019 * t + d * (0.009 + 0.042 * math.sin(t * 2.12))
    z = (
        0.019
        + 0.051 * (2 * t - 1) ** 2
        + 0.014 * (1 - t)
        + (0.038 if i == 2 else 0.006 if i == 1 else 0) * math.sin(t * math.pi)
    )
    radius = (
        0.0175
        * min(1.0, 0.49 + 4 * t, 0.36 + 5 * (1 - t))
        * (1 + 0.035 * math.sin(5 * t + i))
    )
    return (x, y, z), radius


# small visual-only props
SALT = (-0.31, 0.233)
CLOTH = (-0.354, -0.243)
