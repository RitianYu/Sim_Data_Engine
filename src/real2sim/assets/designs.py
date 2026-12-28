"""Furniture catalogue in local metres. Floor z=0. Heights are upper contact planes."""

import math


def rect(x0, x1, y0, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def loop(rx, ry, yc, n=96, live=False):
    out = []
    for j in range(n):
        a = math.tau * j / n
        f = 1.0
        if live:
            f = (
                1
                + 0.048 * math.cos(3 * a + 0.4)
                + 0.045 * math.sin(6 * a)
                + 0.021 * math.cos(11 * a)
                + 0.012 * math.cos(23 * a + 0.4)
            )

        def c(x):
            return math.copysign(abs(x) ** 0.57, x) if live else x

        out.append(
            [round(f * rx * c(math.cos(a)), 6), round(yc + f * ry * c(math.sin(a)), 6)]
        )
    return out


def panel(key, poly, z, t, finish, edge=0.006):
    return dict(id=key, polygon=poly, z=z, thickness=t, finish=finish, bevel=edge)


def designs():
    return {
        "glass_round": [
            panel("disc", loop(0.539, 0.539, 0.155), 0.684, 0.016, "glass", 0.003)
        ],
        "marble_oval": [
            panel("carrara", loop(0.737, 0.488, 0.102), 0.748, 0.038, "stone", 0.007)
        ],
        "live_edge": [
            panel(
                "slab",
                loop(0.695, 0.425, 0.095, 180, True),
                0.712,
                0.064,
                "wood",
                0.005,
            )
        ],
        "corner_desk": [
            panel(
                "elbow",
                [
                    [-0.742, -0.38],
                    [0.717, -0.38],
                    [0.717, 0.156],
                    [-0.035, 0.156],
                    [-0.035, 0.644],
                    [-0.742, 0.644],
                ],
                0.739,
                0.038,
                "oak",
            )
        ],
        "split_level": [
            panel("low", rect(-0.691, -0.001, -0.378, 0.488), 0.692, 0.04, "blue"),
            panel("high", rect(0.001, 0.691, -0.378, 0.488), 0.774, 0.04, "oak"),
        ],
        "x5_stand": [],
    }
