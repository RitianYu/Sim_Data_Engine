"""Mid-century apartment, built in geometry. Window light comes from camera-left."""

import random
from math import cos, sin, pi, exp
from mathutils import Vector
from real2sim.backends.blender.art import (
    b,
    S,
    box,
    mat,
    noise,
    ball,
    tube,
    lathe,
    mesh,
    leaf,
)
from .surfaces import (
    group,
    line,
    brass,
    ink,
    walnut,
    ceramic,
    sage,
    copper,
    cream,
    fabric,
    timber,
    disk,
)


def table(bundle, path):
    t = bundle.instances["table"]
    pos = t["position_m"]
    dims = bundle.geometry("table")["size_m"]
    top = pos[2] + dims[2] / 2
    main = timber(path)
    box("Solid walnut | 1500 × 1000", pos, dims, main, 0.009)
    box("Under-bevel", (0, 0, pos[2] - 0.030), (1.46, 0.959, 0.018), walnut, 0.008)
    for x in [-0.65, 0.65]:
        for y in [-0.408, 0.408]:
            p = (x * 1.042, y * 1.06, 0.018)
            line("Tapered leg", p, (x, y, 0.665), 0.036, walnut)
            disk("Brass foot", (p[0], p[1], 0), 0.0368, 0.04, brass)
        box("End rail", (x, 0, 0.633), (0.047, 0.868, 0.091), walnut, 0.004)
    for y in [-0.405, 0.405]:
        box("Long rail", (0, y, 0.633), (1.32, 0.05, 0.088), walnut, 0.004)
    return top


def lounge():
    wall = noise(mat("Limewash", "d8cdb8", 0.85), "D1C2AA", "E7DECE", 5, 0.0008)
    box("Plaster", (0, 2.33, 1.53), (5.6, 0.1, 3.06), wall)
    box("Return wall", (2.51, 0, 1.53), (0.11, 5, 3.06), wall)
    box("Hall wall", (0, -3, 1.53), (5, 0.1, 3.06), wall)
    box("Ceiling", (0, 0, 3.08), (5.4, 6.1, 0.13), cream)
    box("Baseboard", (0, 2.255, 0.07), (5, 0.046, 0.14), cream, 0.006)
    for i in range(32):
        box(
            "Rift flooring",
            (0, -3 + i * 0.174, -0.026),
            (5.2, 0.1738, 0.052),
            walnut,
            0.0016,
        )
    rug = fabric("Flatwoven wool", "CFB796", 0.0013)
    box("Living room rug", (0, 0.07, 0.008), (3.08, 2.36, 0.016), rug, 0.008)
    for i in range(152):
        x = -1.50 + i * 0.0198
        for y in [-1.102, 1.241]:
            line(
                "Knot",
                (x, y, 0.012),
                (x + 0.006 * sin(i), y + 0.067 * (1 if y > 0 else -1), 0.003),
                0.003,
                rug,
            )
    for j in [0, 1]:
        for sign in [-1, 1]:
            box(
                "Rug border",
                (0, 0.07 + sign * (1.08 + 0.032 * j), 0.016),
                (2.91 + 0.063 * j, 0.014, 0.0009),
                sage,
            )
            box(
                "Rug border",
                (sign * (1.452 + 0.032 * j), 0.07, 0.016),
                (0.014, 2.16 + 0.063 * j, 0.0009),
                sage,
            )
    window = mat("Warm white paint", "F4F0E6", 0.45)
    # A bright exterior seen only by eye rays. Leave the opening free for directional sunlight.
    backdrop = mat("Exterior haze", "ECF4F9", 0.8)
    shader = backdrop.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Emission Color"].default_value = (0.83, 0.918, 1.0, 1.0)
    shader.inputs["Emission Strength"].default_value = 5.0
    outside = box("Daylit view", (-3.02, -0.10, 1.65), (0.01, 7.5, 3.6), backdrop)
    outside.visible_shadow = False
    outside.visible_diffuse = False
    outside.visible_glossy = False
    for z, h in [(0.18, 0.36), (2.78, 0.56)]:
        box("Window reveal", (-2.14, -0.1, z), (0.16, 5, h), wall)
    for y in [-2.05, -1.27, -0.35, 0.57, 1.49, 2.28]:
        box("Mullion", (-2.145, y, 1.43), (0.09, 0.046, 2.175), window, 0.003)
    for z in [0.38, 1.77, 2.50]:
        box("Sash", (-2.13, -0.05, z), (0.11, 4.85, 0.062), window, 0.003)
    box("Sill", (-2.04, 0, 0.36), (0.34, 4.68, 0.054), window, 0.008)
    curtain = fabric("Unbleached linen", "F4EAD5")
    for start in [1.14, -2.22]:
        verts = []
        faces = []
        for j in range(17):
            for i in range(133):
                u = i / 132
                v = j / 16
                verts.append(
                    (
                        -1.87
                        + 0.054 * cos(u * pi * 19 + v * 0.66)
                        + 0.017 * sin(u * 9 + 4 * v),
                        start + u * 0.98 + 0.072 * v * sin(u * 8),
                        0.01 + v * 2.72 + 0.005 * sin(i * 2),
                    )
                )
                if i * j:
                    k = i + j * 133
                    faces.append((k - 134, k - 133, k, k - 1))
        mesh("Draped linen", verts, faces, curtain)
    line("Curtain rod", (-1.88, -2.10, 2.71), (-1.88, 2.20, 2.71), 0.017, brass)
    sofa()
    wallart()
    cabinet()
    floorlamp()
    fig()


def pillow(name, pos, dims, m, angle, tilt):
    pivot = group(name, pos, angle=angle)
    pivot.rotation_euler.x = tilt
    w, d, h = dims
    coords = []
    faces = []
    for side in [-1, 1]:
        for j in range(27):
            for i in range(27):
                x = i / 13 - 1
                z = j / 13 - 1
                fullness = max(0, (1 - x * x) * (1 - z * z)) ** 0.44
                edge = 1 - 0.091 * z * z
                fold = (
                    0.012 * sin(28 * x + z * 3) * exp(-(((abs(z) - 0.9) / 0.15) ** 2))
                )
                coords.append(
                    (
                        w * x * 0.5 * edge,
                        side * (0.006 + d * 0.5 * fullness + fold * fullness),
                        z * h * 0.5 * (1 - 0.095 * x * x) - 0.019 * cos(x * 4) * z * z,
                    )
                )
                if i * j:
                    k = len(coords) - 1
                    f = (k - 28, k - 27, k, k - 1)
                    faces.append(f if side < 0 else f[::-1])
    contour = [
        *range(27),
        *[i * 27 + 26 for i in range(1, 27)],
        *range(727, 701, -1),
        *[27 * i for i in range(25, 0, -1)],
    ]
    for i, a in enumerate(contour):
        c = contour[(i + 1) % len(contour)]
        faces.append((a, a + 729, c + 729, c))
    cushion = mesh(name + " / cushion", coords, faces, m, pivot)
    if name == "Saffron":
        accent = fabric("Flax stripes", "F0D7AC")
        cushion.data.materials.append(accent)
        for j in range(26):
            for i in [2, 4, 5, 8, 17, 20, 21, 23]:
                cushion.data.polygons[j * 26 + i].material_index = 1
    mod = cushion.modifiers.new("Down filling", "SUBSURF")
    mod.levels = 2
    mod.render_levels = 2
    tube("Cotton piping", [coords[k] for k in contour + [0]], 0.003, m, pivot, 2, False)


def sofa():
    color = fabric("Olive mohair", "697361", 0.00086)
    roll = fabric("Olive piping", "515D4A")
    for x in [-1.16, 0.80]:
        for y in [1.20, 1.86]:
            line("Oak leg", (x, y, 0.01), (x, y, 0.21), 0.034, walnut)
    box("Lounge plinth", (-0.18, 1.55, 0.204), (2.31, 1, 0.18), color, 0.057)
    box("Lounge back", (-0.18, 1.952, 0.541), (2.28, 0.198, 0.72), color, 0.078)
    for x in [-1.263, 0.903]:
        box("Padded arm", (x, 1.545, 0.444), (0.174, 1.02, 0.504), color, 0.079)
    for i, x in enumerate([-0.84, -0.18, 0.48]):
        box("Down filled seat", (x, 1.42, 0.385), (0.657, 0.79, 0.196), color, 0.065)
        box(
            "Backrest", (x, 1.743, 0.735), (0.654, 0.249, 0.573), color, 0.092
        ).rotation_euler.x = -0.18
        line(
            "Seat welt",
            (x - 0.265, 1.025, 0.427),
            (x + 0.265, 1.025, 0.427),
            0.0031,
            roll,
        )
    pillow(
        "Russet",
        (-0.91, 1.342, 0.719),
        (0.53, 0.211, 0.489),
        fabric("Terracotta linen", "B25431"),
        0.28,
        -0.341,
    )
    pillow(
        "Ecru",
        (-0.563, 1.399, 0.657),
        (0.402, 0.155, 0.393),
        fabric("Flax", "EACF99"),
        -0.22,
        -0.30,
    )
    pillow(
        "Indigo",
        (0.525, 1.421, 0.712),
        (0.498, 0.177, 0.466),
        fabric("Petrol", "233D46"),
        -0.51,
        -0.31,
    )
    pillow(
        "Saffron",
        (0.298, 1.24, 0.624),
        (0.47, 0.153, 0.31),
        fabric("Gold", "C58834"),
        0.12,
        -0.406,
    )


def wallart():
    panel = group("Framed print", (-0.22, 2.218, 1.72))
    box("Oak frame", (0, 0, 0), (1.47, 0.055, 0.931), walnut, 0.008, panel)
    box("Museum mat", (0, -0.028, 0), (1.439, 0.002, 0.9), cream, 0.001, panel)
    box(
        "Ochre sky",
        (0, -0.030, 0),
        (1.285, 0.002, 0.754),
        mat("Gouache", "E1C59C"),
        0,
        panel,
    )
    ball("Sun", (0.23, -0.033, 0.129), (0.142, 0.001, 0.142), copper, panel, 64)
    for k, col in enumerate(["C59066", "8F7757", "4F7064", "263F44"]):
        m = mat("Layer " + str(k), col, 0.78)
        verts = []
        faces = []
        for i in range(93):
            u = i / 92
            x = (u - 0.5) * 1.285
            z = (
                0.076
                - 0.09 * k
                + 0.048 * sin(u * 9 + k * 2.51)
                + 0.062 * sin(3 * u + 2.3 * k + 1.085)
                + 0.002 * cos(i * 4)
            )
            verts.extend([(x, -0.034 - k * 0.002, -0.376), (x, -0.034 - k * 0.002, z)])
            if i:
                faces.append((i * 2 - 2, i * 2, i * 2 + 1, i * 2 - 1))
        mesh("Screen printed landscape", verts, faces, m, panel)


def cabinet():
    x0 = 1.663
    box("Bookcase back", (x0, 2.18, 1.18), (1.045, 0.047, 2.36), walnut, 0.007)
    for x in [x0 - 0.5, x0 + 0.5]:
        box("Tall stile", (x, 1.979, 1.18), (0.045, 0.418, 2.36), walnut, 0.004)
    covers = [
        mat("Book linen", col)
        for col in [
            "734035",
            "274449",
            "CBA37D",
            "E3D8BC",
            "A2492B",
            "554030",
            "898B66",
        ]
    ]
    for j in range(6):
        z = 0.12 + j * 0.433
        box("Shelf", (x0, 1.975, z), (1.04, 0.417, 0.036), walnut, 0.003)
        x = x0 - 0.46
        for i in range([18, 13, 5, 10, 6, 0][j]):
            w = random.uniform(0.021, 0.055)
            h = random.uniform(0.194, 0.362)
            c = random.choice(covers)
            box(
                "Hardback",
                (x + w / 2, 1.947, z + 0.02 + h / 2),
                (w - 0.001, 0.25, h),
                c,
                0.002,
            )
            for dz in [0.054, 0.061, h - 0.04]:
                box(
                    "Foil", (x + w / 2, 1.821, z + dz), (w - 0.004, 0.001, 0.005), brass
                )
            x += w
    for j, x, m in [(2, 1.88, ceramic), (4, 1.722, copper), (3, 1.98, sage)]:
        lathe(
            "Studio vase",
            [
                (0.06, 0),
                (0.093, 0.02),
                (0.108, 0.128),
                (0.10, 0.162),
                (0.042, 0.205),
                (0.042, 0.29),
                (0.036, 0.29),
                (0.036, 0.231),
            ],
            m,
            pos=(x, 1.923, 0.138 + j * 0.433),
        )


def floorlamp():
    pos = (1.284, 1.196)
    disk("Lamp foot", (*pos, 0), 0.156, 0.03, brass)
    line("Lamp standard", (*pos, 0.02), (*pos, 1.44), 0.012, brass)
    linen = fabric("Shade", "EFE1BD")
    lathe(
        "Shade", [(0.253, 0), (0.17, 0.345)], linen, n=96, pos=(*pos, 1.224), caps=False
    )
    for z, r in [(1.224, 0.253), (1.569, 0.17)]:
        tube(
            "Bound rim",
            [
                (pos[0] + r * cos(i * pi / 48), pos[1] + r * sin(i * pi / 48), z)
                for i in range(97)
            ],
            0.003,
            walnut,
            None,
            1,
            False,
        )


def fig():
    x, y = -1.551, 0.796
    lathe(
        "Clay planter",
        [
            (0.13, 0),
            (0.175, 0.33),
            (0.19, 0.34),
            (0.19, 0.373),
            (0.173, 0.373),
            (0.173, 0.341),
            (0.16, 0.308),
            (0.002, 0.308),
        ],
        ceramic,
        pos=(x, y, 0),
    )
    disk("Soil", (x, y, 0.32), 0.166, 0.004, ink)
    leaves = [
        noise(mat("Leaf", col, 0.395), "1E4225", col, 8, 0.0007)
        for col in ["72904A", "4D7229", "899953"]
    ]
    for i in range(7):
        angle = i * 2 * pi / 7
        h = random.uniform(0.61, 1.41)
        a = Vector((x, y, 0.319))
        v = Vector((0.245 * cos(angle), 0.245 * sin(angle), h))
        line("Stem", a, a + v, 0.008, walnut)
        for j in range(9):
            t = 0.4 + 0.074 * j
            ang = angle + j * 2.45
            d = Vector(
                (0.243 * cos(ang), 0.243 * sin(ang), random.uniform(-0.15, 0.184))
            )
            leaf(
                "Rubber plant", None, a + v * t, d, 0.073, 0.061, random.choice(leaves)
            )


def light():
    S.world = b.data.worlds.new("West light")
    S.world.use_nodes = True
    bg = S.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.79, 0.888, 1, 1)
    bg.inputs[1].default_value = 0.52

    def panel(name, p, at, power, w, h, color):
        b.ops.object.light_add(type="AREA", location=p)
        o = b.context.object
        o.name = name
        o.data.energy = power
        o.data.shape = "RECTANGLE"
        o.data.size = w
        o.data.size_y = h
        o.data.color = color
        o.rotation_euler = (Vector(at) - o.location).to_track_quat("-Z", "Y").to_euler()

    panel(
        "Sky through window",
        (-2.33, -0.47, 1.71),
        (0, 0, 0.77),
        105,
        3,
        1.9,
        (0.87, 0.935, 1),
    )
    panel(
        "Bounce from wall",
        (2.35, 0.76, 1.74),
        (0.01, -0.1, 0.81),
        17,
        2,
        2,
        (1, 0.83, 0.69),
    )
    panel(
        "North sky", (0, -2.6, 2.12), (0, 0.32, 0.79), 48, 2.5, 1.86, (0.89, 0.955, 1)
    )
    b.ops.object.light_add(type="SUN", location=(-4, -2, 4))
    sun = b.context.object
    sun.name = "Late afternoon"
    sun.data.energy = 5.8
    sun.data.angle = 0.039
    sun.data.color = (1, 0.829, 0.618)
    sun.rotation_euler = Vector((1, 0.51, -0.515)).to_track_quat("-Z", "Y").to_euler()
    S.view_settings.view_transform = "AgX"
    S.view_settings.look = "AgX - Medium High Contrast"
    S.view_settings.exposure = -0.34
