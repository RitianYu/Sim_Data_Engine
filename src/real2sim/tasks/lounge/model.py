"""Author the lounge from its instance graph. Review cameras are never robot sensors."""

from pathlib import Path
import sys
from math import pi, cos, sin
from real2sim.backends.blender.art import camera, empty, box, mat, ball, tube, lathe
from . import objects, room
from .surfaces import (
    group,
    disk,
    line,
    letters,
    brass,
    ink,
    cream,
    copper,
    ceramic,
    walnut,
    sage,
)


def reading(z):
    # Shallow wooden coaster stack beside the cup.
    for i in range(3):
        disk(
            "Cork coaster",
            (-0.541 + 0.004 * i, 0.145 + 0.002 * i, z + i * 0.0072),
            0.052,
            0.007,
            walnut,
        )
    for k in range(3):
        tube(
            "Burnished circle",
            [
                (
                    -0.533 + (0.042 - 0.003 * k) * cos(i * pi / 32),
                    0.149 + (0.042 - 0.003 * k) * sin(i * pi / 32),
                    z + 0.02155,
                )
                for i in range(65)
            ],
            0.0004,
            brass,
            None,
            1,
            False,
        )
    parent = group("Art books", (0.449, 0.307, z), angle=-0.129)
    for j, (size, col, title) in enumerate(
        [((0.268, 0.302), sage, "PLACES"), ((0.229, 0.282), copper, "FORM")]
    ):
        w, h = size
        pivot = group(title, (0, 0, j * 0.031), parent, j * 0.28)
        for dh in [0.0016, 0.0294]:
            box("Linen cover", (0, 0, dh), (w, h, 0.0032), col, 0.001, pivot)
        box(
            "Pages",
            (0.001, 0, 0.0155),
            (w - 0.008, h - 0.009, 0.025),
            cream,
            0.001,
            pivot,
        )
        box("Spine", (-w / 2 + 0.003, 0, 0.0155), (0.006, h, 0.031), col, 0.002, pivot)
        letters(title, (0, h * 0.31, 0.0313), 0.059, cream, pivot)
        disk("Print circle", (0, -0.021, 0.0312), 0.066, 0.00015, cream, pivot)
        for k in range(11):
            box(
                "Ink",
                (-0.045 + 0.009 * k, -0.029, 0.03142),
                (0.004, 0.117 - 0.00096 * (k - 4) ** 2, 0.0001),
                sage,
                0,
                pivot,
                -0.3,
            )
        letters(
            "VOLUME  08     /     ART & LIFE",
            (0, -h * 0.414, 0.03155),
            0.009,
            cream,
            pivot,
        )
    p = group("Reading glasses", (0.13, 0.254, z + 0.01), angle=-0.28)
    shell = mat("Tortoise shell", "492721", 0.24)
    for side in [-1, 1]:
        tube(
            "Reading rim",
            [
                (side * 0.032 + 0.028 * cos(i * pi / 32), 0.021 * sin(i * pi / 32), 0)
                for i in range(65)
            ],
            0.00195,
            shell,
            p,
            2,
            False,
        )
        line(
            "Temple",
            (side * 0.059, 0.004, 0),
            (-side * 0.035, 0.018, -0.006),
            0.0019,
            shell,
            p,
        )
        ball("Rivet", (side * 0.058, 0, 0.001), 0.001, brass, p)
    tube(
        "Bridge",
        [(-0.006, 0.003, 0), (0, 0.006, 0.003), (0.006, 0.003, 0)],
        0.0011,
        brass,
        p,
    )
    r = group("Remote", (-0.589, -0.179, z), angle=-0.36)
    m = mat("Buttons", "8D8A82", 0.45)
    box("TV remote", (0, 0, 0.010), (0.048, 0.181, 0.02), ink, 0.009, r)
    disk("Navigation wheel", (0, 0.034, 0.02), 0.016, 0.002, m, r)
    disk("Select", (0, 0.034, 0.022), 0.009, 0.001, ink, r)
    for j in range(6):
        for i in range(3):
            box(
                "Button",
                ((i - 1) * 0.013, 0.007 - 0.015 * j, 0.0205),
                (0.009, 0.006, 0.003),
                m,
                0.001,
                r,
            )
    disk("Power", (-0.012, 0.068, 0.019), 0.004, 0.003, copper, r)
    for i in range(3):
        o = group(
            "Postcard",
            (-0.21 - 0.012 * i, 0.333 - 0.013 * i, z + 0.0013 * i),
            angle=0.092 * i - 0.16,
        )
        box("Matte stock", (0, 0, 0.00051), (0.14, 0.108, 0.001), cream, 0.00025, o)
        if i == 2:
            box(
                "Postcard print",
                (0, 0.008, 0.00104),
                (0.125, 0.076, 0.0001),
                sage,
                0,
                o,
            )
            disk("Moon", (0.028, 0.024, 0.00117), 0.012, 0.00011, cream, o)
            letters("N O R D    /    2 4", (0, -0.039, 0.00116), 0.008, ink, o)
    diary = group("Pocket journal", (-0.312, 0.172, z), angle=0.29)
    cloth = mat("Linen binding", "A4794F", 0.64)
    box("Notes", (0.0, 0, 0.007), (0.112, 0.153, 0.012), cream, 0.002, diary)
    for dz in [0.001, 0.014]:
        box("Binding", (0, 0, dz), (0.117, 0.158, 0.002), cloth, 0.001, diary)
    box("Elastic", (0.04, 0, 0.0152), (0.006, 0.158, 0.001), ink, 0.00025, diary)
    letters("NOTES", (-0.009, 0.027, 0.0152), 0.013, cream, diary)
    for i in range(4):
        box(
            "Rule",
            (-0.009, 0.01 - i * 0.004, 0.01518),
            (0.054, 0.00045, 0.00018),
            cream,
            0,
            diary,
        )
    line(
        "Ribbon", (-0.019, -0.07, 0.008), (-0.027, -0.096, 0.001), 0.0018, copper, diary
    )
    dish = group("Catchall", (-0.008, 0.133, z))
    lathe(
        "Trinket tray",
        [
            (0.001, 0.001),
            (0.064, 0),
            (0.071, 0.007),
            (0.074, 0.019),
            (0.072, 0.021),
            (0.068, 0.017),
            (0.064, 0.007),
            (0.005, 0.005),
        ],
        ceramic,
        dish,
    )
    tube(
        "Key ring",
        [
            (0.011 + 0.016 * cos(i * pi / 20), 0.012 + 0.016 * sin(i * pi / 20), 0.009)
            for i in range(41)
        ],
        0.001,
        brass,
        dish,
        1,
        False,
    )
    for i in [0, 1]:
        k = group("Key", (-0.005, 0.004, 0.009 + 0.003 * i), dish, i + 0.32)
        disk("Head", (0, 0, 0), 0.01, 0.002, brass, k)
        box("Blade", (-0.02, 0, 0.001), (0.037, 0.006, 0.002), brass, 0.0004, k)
        for a in range(5):
            box(
                "Tooth",
                (-0.021 - 0.004 * a, 0.004, 0.001),
                (0.002, 0.003, 0.002),
                brass,
                0.0003,
                k,
            )


def build(bundle):
    path = Path(sys.argv[sys.argv.index("--") + 1]) / "wood.png"
    z = room.table(bundle, path)
    roots = {k: empty(k, (0, 0, 0)) for k in bundle.instances if k != "table"}
    for name in ("fruit_bowl", "empty_bowl"):
        objects.bowl(roots[name], bundle.geometry(name))
    objects.fruit(roots["apple"])
    objects.fruit(roots["pear"], True)
    objects.mug(roots["blue_mug"])
    objects.soda(roots["cola"])
    objects.towel(roots["rag"])
    objects.pencils(roots, bundle)
    reading(z)
    if "style_reference" in bundle.spec:
        from .sunroom import furnish

        furnish(bundle.spec["style_reference"])
    else:
        room.lounge()
        room.light()
    camera("review_room", (-0.045, -2.05, 1.971), (0, 0.235, 0.93), 37)
    camera("review_detail", (0.006, -0.365, 1.227), (0.014, -0.106, 0.765), 34)
    camera("review_layout", (0, -0.001, 2.95), (0, 0, 0.72), 42)
    camera("review_oblique", (-1.18, -1.14, 2.21), (0.04, 0.09, 0.82), 34)
    camera("review_context", (0.874, -2.42, 1.64), (-0.04, 0.53, 1.01), 33)
    return roots
