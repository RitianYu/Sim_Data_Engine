"""Shapes of fruit and tableware. Each root corresponds to a free rigid body."""

from .palette import steel, china, green
from real2sim.backends.blender.art import (
    Vector,
    ball,
    box,
    cos,
    empty,
    lathe,
    leaf,
    mat,
    noise,
    pi,
    random,
    rings,
    sin,
    tube,
)
from real2sim.tasks.kitchen.spec import banana


def tomato(root, r, index):
    skin = noise(
        mat(
            "Tomato skin",
            "d52715",
            0.312,
            **{
                "Coat Weight": 0.16,
                "Subsurface Weight": 0.038,
                "Subsurface Scale": 0.002,
            },
        ),
        "aa0803" if index == 0 else "aa1b09",
        "e22008" if index == 0 else "e11e05",
        4,
        0.000038,
    )
    vertices = []
    for k in range(49):
        phi = pi * ((k + 0.18) / 48.36 - 0.5)
        for j in range(72):
            a = 2 * pi * j / 72
            d = (
                r
                * cos(phi)
                * (
                    1
                    + 0.027 * cos(6 * a + 0.8 * phi) * abs(sin(phi))
                    + 0.014 * sin(3 * a + 0.3)
                )
            )
            z = r * sin(phi) * (1 - 0.165 * max(0, sin(phi)) ** 22)
            vertices.append((d * cos(a), d * sin(a), z))
    rings("Vine tomato", vertices, 72, skin, root)
    top = r * 0.842
    ball("Calyx", (0, 0, top), (0.005, 0.005, 0.0028), green, root)
    for j in range(7):
        a = 2 * pi * j / 7 + index
        L = random.uniform(0.017, 0.024)
        leaf(
            "Calyx leaf",
            root,
            (0, 0, top + 0.001),
            (cos(a) * L, sin(a) * L, -0.001),
            0.0037,
            0.0023,
            green,
        )
    tube(
        "Stem",
        [
            (0, 0, top),
            (0.0003, 0, top + 0.004),
            (-0.003 - index * 0.002, 0.002, top + 0.009),
        ],
        0.0016,
        green,
        root,
    )


def vessels(roots, bundle):
    profile_m = bundle.geometry("bowl")["profile_m"]
    mug_geometry = bundle.geometry("mug")
    bottle_radius = bundle.geometry("bottle")["radius_m"]
    bowl = roots["bowl"]
    profile = (
        [(0.001, 0), (0.046, 0), (0.051, 0.0004)]
        + profile_m
        + [
            (0.0998, 0.079),
            (0.100, 0.0805),
            (0.099, 0.082),
            (0.097, 0.082),
            (0.096, 0.08),
        ]
    )
    profile += [(r - 0.0026, z + 0.0014) for r, z in reversed(profile_m)] + [
        (0.043, 0.005),
        (0.001, 0.005),
    ]
    lathe("Mixing bowl 20 cm", profile, steel, bowl, 128)
    mug = roots["mug"]
    lathe(
        "Glazed ceramic",
        [
            (0.001, 0.004),
            (0.026, 0.004),
            (0.029, 0.0004),
            (0.034, 0),
            (0.035, 0.002),
            (0.035, 0.004),
            (0.039, 0.005),
            (0.042, 0.010),
            (0.043, 0.019),
            (mug_geometry["radius_m"], 0.098),
            (0.0438, 0.101),
            (0.0427, mug_geometry["height_m"]),
            (0.041, mug_geometry["height_m"]),
            (0.040, 0.101),
            (0.0396, 0.099),
            (0.038, 0.019),
            (0.036, 0.013),
            (0.032, 0.010),
            (0.001, 0.01),
        ],
        china,
        mug,
        96,
    )
    tube(
        "Handle",
        [
            (0.039, 0, 0.083),
            (0.063, 0, 0.082),
            (0.076, 0, 0.068),
            (0.074, 0, 0.043),
            (0.058, 0, 0.026),
            (0.039, 0, 0.023),
        ],
        0.0064,
        china,
        mug,
        5,
    )
    for z in [0.083, 0.024]:
        ball("Handle joint", (0.042, 0, z), (0.006, 0.008, 0.008), china, mug)
    pet = mat(
        "Transparent PET", "e0f7ff", 0.075, **{"IOR": 1.49, "Transmission Weight": 1.0}
    )
    water = mat(
        "Spring water", "e0fcff", 0.028, **{"IOR": 1.333, "Transmission Weight": 1.0}
    )
    blue = mat("Cap • marine", "256c91", 0.34)
    bottle = roots["bottle"]
    wall = [
        (0.001, 0.008),
        (0.015, 0.007),
        (0.022, 0.0004),
        (0.029, 0.0004),
        (0.032, 0.004),
        (bottle_radius, 0.012),
    ]
    for z in [0.018, 0.028, 0.038, 0.048, 0.058, 0.068, 0.116, 0.126, 0.136, 0.146]:
        wall.extend(
            [
                (bottle_radius, z - 0.004),
                (0.0323, z - 0.002),
                (0.0306, z),
                (0.0323, z + 0.002),
                (bottle_radius, z + 0.004),
            ]
        )
    wall += [
        (0.032, 0.158),
        (0.029, 0.167),
        (0.024, 0.174),
        (0.016, 0.181),
        (0.014, 0.186),
        (0.014, 0.191),
        (0.017, 0.192),
        (0.017, 0.194),
        (0.013, 0.195),
        (0.013, 0.201),
    ]
    inner = [
        (0.0125, 0.201),
        (0.0125, 0.185),
        (0.025, 0.17),
        (0.030, 0.154),
        (0.030, 0.013),
        (0.021, 0.003),
        (0.001, 0.010),
    ]
    lathe("Ribbed bottle • PET", wall + inner, pet, bottle)
    lathe(
        "Water",
        [
            (0.001, 0.011),
            (0.026, 0.009),
            (0.0297, 0.013),
            (0.0297, 0.092),
            (0.0294, 0.093),
            (0.026, 0.092),
            (0.001, 0.092),
        ],
        water,
        bottle,
    )
    lathe(
        "Blue screw cap",
        [
            (0.015, 0.1945),
            (0.015, 0.197),
            (0.0144, 0.1975),
            (0.015, 0.198),
            (0.015, 0.211),
            (0.014, 0.212),
            (0.001, 0.212),
        ],
        blue,
        bottle,
    )
    for i in range(40):
        a = 2 * pi * i / 40
        box(
            "Knurl",
            (0.015 * cos(a), 0.015 * sin(a), 0.2045),
            (0.00066, 0.0006, 0.0108),
            blue,
            0,
            bottle,
            a,
        )


def bananas(group, count):
    peel = noise(mat("Banana", "f6ce23", 0.43), "da9111", "ffdc22", 7, 0.00017)
    ochre = mat("Ridge", "c08b18", 0.54)
    brown = mat("Blossom", "593214", 0.67)
    freckles = mat("Ripeness", "875322", 0.65)
    for i in range(count):
        vertices = []
        stripe = []
        for k in range(41):
            t = k / 40
            p, r = banana(i, t)
            v = (
                Vector(banana(i, t + 0.002)[0]) - Vector(banana(i, t - 0.002)[0])
            ).normalized()
            f = Vector((0, 0, 1)).cross(v).normalized()
            g = v.cross(f)
            for j in range(24):
                a = j * pi / 12
                pt = Vector(p) + r * (1 + 0.041 * cos(5 * a + 0.4)) * (
                    cos(a) * f + sin(a) * g
                )
                vertices.append(pt)
                if j == 2:
                    stripe.append(pt)
        rings("Cavendish " + str(i + 1), vertices, 24, peel, group)
        tube("Flute", stripe[4:-3], 0.00025, ochre, group, 1, False)
        for k in range(18):
            p = vertices[24 * random.randint(6, 36) + random.randint(2, 11)]
            ball("Peel mark", p, random.uniform(0.00035, 0.00091), freckles, group, 8)
        p, r = banana(i, 1)
        ball("Dark tip", p, (0.0061, 0.0056, 0.007), brown, group, 16)
        p, r = banana(i, 0)
        tube(
            "Stalk",
            [p, (-0.102, 0.018, 0.092), (-0.102, 0.025, 0.113)],
            0.0068,
            peel,
            group,
        )
    tube(
        "Crown",
        [(-0.100, 0.019, 0.085), (-0.106, 0.018, 0.105), (-0.104, 0.025, 0.121)],
        0.012,
        ochre,
        group,
    )
    ball("Cut crown", (-0.104, 0.025, 0.121), (0.011, 0.010, 0.004), brown, group)


def create(bundle):
    roots = {
        name: empty(name, (0, 0, 0))
        for name in bundle.instances
        if bundle.body(name)["body"] == "dynamic"
    }
    for name, root in roots.items():
        asset = bundle.assets[bundle.instances[name]["asset_id"]]
        if asset["category"] == "tomato":
            g = asset["geometry"]
            tomato(root, g["radius_m"], g["variant"])
    vessels(roots, bundle)
    bananas(roots["bananas"], bundle.geometry("bananas")["count"])
    return roots
