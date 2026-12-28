"""Editable monsteras and trailing vines. Fenestrations are actual holes in the leaves."""

from math import sin, cos, pi
from random import Random
from mathutils import Vector
from real2sim.backends.blender.art import mat, noise, mesh, tube, lathe
from .surfaces import disk, ceramic
from .finishes import dye

rng = Random(509)
stem = mat("Petiole", "425321", 0.57)
rib = mat("Young vein", "788847", 0.48)
earth = noise(mat("Compost", "33291B"), "1C1911", "594734", 75, 0.002)
clay = noise(mat("Throwing clay", "B5603F"), "863F1D", "C7734A", 45, 0.0004)


def pot(x, y, z, h, r, m=clay):
    lathe(
        "Rimmed planter",
        [
            (0.001, 0),
            (0.68 * r, 0),
            (0.71 * r, 0.03 * h),
            (0.91 * r, 0.79 * h),
            (r, 0.80 * h),
            (r, h),
            (0.89 * r, h),
            (0.895 * r, 0.915 * h),
            (0.838 * r, 0.835 * h),
            (0.001, 0.835 * h),
        ],
        m,
        n=48,
        pos=(x, y, z),
    )
    disk("Earth", (x, y, z + h * 0.84), r * 0.866, 0.021 * h, earth, None, 0.0005, 32)
    return Vector((x, y, z + h * 0.855))


def leaves(colors):
    return [
        noise(
            mat(
                "Split leaf",
                dye(colors["leaf"]),
                0.395,
                **{
                    "Specular IOR Level": 0.24,
                    "Coat Weight": 0.042,
                    "Subsurface Weight": 0.03,
                },
            ),
            dye(colors["leaf"], 0.346 * g, 1),
            dye(colors["leaf"], 1.085 * g, 4),
            7,
            0.00018,
        )
        for g in [1.0, 1.28, 1.12, 0.89]
    ]


def blade(start, vector, width, roll, material, large):
    axis = Vector(vector)
    a = axis.normalized()
    right = a.cross(Vector((0, -0.72, 0.69)))
    if right.length < 0.02:
        right = Vector((1, 0, 0))
    right.normalize()
    right = right * cos(roll) + a.cross(right) * sin(roll)
    normal = a.cross(right)
    if normal.z < 0:
        normal = -normal

    def pt(u, v):
        # Broad basal lobes, a glossy ridge and small ripples toward the margins.
        contour = (sin(pi * u) ** 0.59) * (1.45 - 0.93 * u)
        bend = (
            0.28 * sin(u * pi)
            - 0.235 * abs(v) ** 1.3
            + 0.045 * sin(9 * pi * (u - 0.18 * abs(v))) * v * v
        )
        return (
            start
            + axis * (u - 0.208 * v * v * (1 - u) ** 2)
            + width * (right * v * contour + normal * bend)
        )

    n, w = (86, 48) if large else (9, 6)
    verts = [pt(i / n, j / w * 2 - 1) for i in range(n + 1) for j in range(w + 1)]
    faces = []
    for i in range(n):
        for j in range(w):
            u = (i + 0.5) / n
            v = (j + 0.5) * 2 / w - 1
            along = (
                u
                - 0.177 * abs(v)
                + 0.013 * sin(v * 6)
                + (0.048 if v < 0 else 0)
                + 0.023 * sin(roll * 7 + u * 9)
            )
            cut = False
            if large and abs(v) > 0.23:
                for t in [0.067, 0.209, 0.352, 0.49, 0.623, 0.727]:
                    if abs(along - t) < 0.006 + 0.03 * abs(v) ** 2 and abs(
                        v
                    ) > 0.31 + 0.13 * sin(t * 13 + roll):
                        cut = True
                    if (
                        t < 0.61
                        and ((along - t - 0.037) / 0.016) ** 2
                        + ((abs(v) - 0.30) / 0.085) ** 2
                        < 1
                    ):
                        cut = True
            if not cut:
                k = i * (w + 1) + j
                faces.append((k, k + 1, k + w + 2, k + w + 1))
    obj = mesh("Monstera" if large else "Pothos", verts, faces, material)
    if large:
        mod = obj.modifiers.new("Curved margins", "SUBSURF")
        mod.levels = 1
        mod.render_levels = 1
        tube("Midrib", [pt(i / 12, 0) for i in range(13)], width * 0.009, rib, None, 2)
        for t in [0.093, 0.232, 0.372, 0.523, 0.65]:
            for side in [-1, 1]:
                tube(
                    "Vein",
                    [pt(t + 0.119 * j / 5, side * 0.79 * j / 5) for j in range(6)],
                    width * 0.0033,
                    stem,
                    None,
                    1,
                )


def monstera(pos, mats, mirror=1, scale=1):
    x, y = pos
    start = pot(x, y, 0.02, 0.321 * scale, 0.18 * scale)
    disk("Terracotta saucer", (x, y, 0.001), 0.196 * scale, 0.022, clay)
    positions = [
        (-0.24, 0.005, 1.41, -0.44, -0.16, -0.26),
        (0.11, 0.02, 1.47, 0.36, -0.18, -0.16),
        (0.02, 0.08, 1.13, 0.11, -0.24, -0.43),
        (0.295, 0.072, 1.09, 0.45, -0.18, -0.18),
        (-0.22, 0.14, 1.78, 0.45, -0.1, -0.34),
        (-0.25, -0.1, 0.832, -0.32, -0.12, -0.32),
        (0.15, -0.092, 0.79, 0.31, -0.16, -0.27),
        (-0.19, 0.19, 1.15, -0.34, -0.20, -0.12),
        (0.055, 0.2, 0.625, -0.17, -0.18, -0.30),
        (-0.175, -0.05, 1.62, -0.35, 0.03, -0.33),
    ]
    for i, (dx, dy, h, tx, ty, tz) in enumerate(positions):
        tip = Vector((x + dx * mirror * scale, y + dy * scale, h * scale))
        ctr = start.lerp(tip, 0.59) + Vector((-0.046 * mirror, 0.023, 0.049))
        tube(
            "Cane",
            [start, ctr, tip],
            (0.0085 + 0.003 * rng.random()) * scale,
            stem,
            None,
            3,
        )
        blade(
            tip,
            Vector((tx * mirror, ty, tz)) * scale,
            (0.212 + 0.04 * sin(i * 1.76)) * scale,
            rng.uniform(-0.59, 0.53),
            mats[i % len(mats)],
            True,
        )


def vine(points, mats, density=10, size=0.092):
    path = [Vector(p) for p in points]
    tube("Climbing stem", path, 0.0023, stem, None, 2)
    for a, b in zip(path, path[1:]):
        count = max(1, int((a - b).length * density))
        for j in range(count):
            root = a.lerp(b, (j + 0.42) / count)
            sign = 1 if rng.random() > 0.5 else -1
            tip = root + Vector((sign * 0.047, -0.042, rng.uniform(0.008, 0.074)))
            vec = (
                Vector(
                    (
                        sign * rng.uniform(0.4, 0.93),
                        rng.uniform(-0.66, 0.21),
                        rng.uniform(-0.81, 0.36),
                    )
                )
                * size
            )
            tube("Node", [root, tip], 0.00137, stem, None, 1, False)
            blade(
                tip,
                vec,
                size * rng.uniform(0.27, 0.393),
                rng.uniform(-0.82, 0.82),
                rng.choice(mats),
                False,
            )


def small_plant(x, y, z, h, mats):
    a = pot(x, y, z, h, h * 0.718, ceramic if rng.random() > 0.46 else clay)
    for i in range(9):
        t = i * 2.398
        tip = a + Vector((0.23 * cos(t), 0.23 * sin(t), rng.uniform(0.16, 0.88))) * h
        tube("Sprout", [a, tip], 0.0019, stem, None, 1, False)
        blade(
            tip,
            Vector((0.84 * cos(t), 0.84 * sin(t), rng.uniform(-0.52, 0.79))) * h,
            h * 0.275,
            rng.uniform(-1.0, 1.0),
            rng.choice(mats),
            False,
        )
