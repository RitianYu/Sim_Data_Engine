"""Photo-guided variant of the same apartment task. Geometry, lights and shaders only."""

from math import pi, cos
from random import Random
from mathutils import Vector
from real2sim.backends.blender.art import S, b, box, noise, mat, rgba
from .surfaces import (
    line,
    group,
    brass,
    walnut,
    cream,
    ink,
    sage,
    copper,
    ceramic,
    disk,
)
from . import foliage as plants
from .finishes import sofa, finishes, dye, palette, base, relief

rng = Random(377)


def shell(colors):
    plaster = noise(
        mat("Chalk plaster", dye(colors["wall"], 1.07), 0.76),
        dye(colors["wall"], 1.015),
        dye(colors["wall"], 1.19, 3),
        3,
        0.00061,
    )
    box("Warm plaster", (0, 2.20, 1.6), (5.8, 0.12, 3.2), plaster)
    box("Skirting", (0, 2.12, 0.056), (5.54, 0.045, 0.112), cream, 0.006)
    box("Return", (-2.65, -0.41, 1.6), (0.095, 5.4, 3.2), plaster)
    box("Wall behind robot", (0, -3.08, 1.6), (5.8, 0.08, 3.2), plaster)
    box("Ceiling", (0, 0, 3.24), (5.6, 6.6, 0.11), cream)
    woods = []
    for i in range(6):
        tone = 1 + rng.uniform(-0.13, 0.13)
        woods.append(
            noise(
                mat("Oak strip", "674131", 0.445),
                dye([66, 41, 21], tone),
                dye([147, 98, 57], tone),
                4,
                0.00065,
            )
        )
    for j in range(33):
        start = -2.76
        for width in [(0.44 + (0.59 * j) % 1.52), 1.89, 2.1, 1.2]:
            width = min(width, 2.58 - start)
            if width <= 0:
                break
            box(
                "Floorboard",
                (start + width / 2, -3.135 + 0.166 * j, -0.021),
                (width - 0.001, 0.165, 0.042),
                rng.choice(woods),
                0.0015,
            )
            start += width
    # Model the entire light path, including the gaps in the slats.
    x = 2.34
    for z, h in [(0.333, 0.666), (2.984, 0.432)]:
        box("Window reveal", (x, -0.40, z), (0.14, 5.3, h), plaster)
    for y in [-2.95, -1.9, -0.65, 0.56, 1.785, 2.11]:
        box("White sash", (x, y, 1.72), (0.096, 0.044, 2.2), cream, 0.003)
    for z in [0.70, 2.738]:
        box("Rail", (x, -0.39, z), (0.12, 5.22, 0.062), cream, 0.005)
    for i in range(20):
        z = 2.677 - 0.055 * i
        slat = box(
            "Tilting slat", (x - 0.073, -0.395, z), (0.056, 5.11, 0.002), cream, 0.00056
        )
        slat.rotation_euler.y = 0.014
    for y in [-2.16, -0.94, 0.70, 1.65]:
        line("Blind cord", (x - 0.096, y, 1.622), (x - 0.096, y, 2.74), 0.0013, cream)
    ext = mat("Sky out of focus", "E4F3FB")
    base(ext).inputs["Emission Color"].default_value = (0.88, 0.956, 1.0, 1.0)
    base(ext).inputs["Emission Strength"].default_value = 5
    pane = box("Window beyond", (3.3, 0, 1.62), (0.025, 9, 4.1), ext)
    pane.visible_shadow = False
    pane.visible_diffuse = False
    pane.visible_glossy = False


def art():
    frame = group("Abstract in black ash", (-0.072, 2.092, 1.578))
    box("Frame", (0, 0, 0), (1.153, 0.042, 0.783), ink, 0.004, frame)
    box("Matboard", (0, -0.021, 0), (1.108, 0.003, 0.739), cream, 0.001, frame)
    oil = mat("Painted canvas", "C09970", 0.65)
    tree = oil.node_tree
    nd = tree.nodes
    wire = tree.links.new
    tex = nd.new("ShaderNodeTexNoise")
    tex.inputs["Scale"].default_value = 2.84
    tex.inputs["Roughness"].default_value = 0.63
    tex.inputs["Detail"].default_value = 7
    tex.inputs["Distortion"].default_value = 2.55
    ramp = nd.new("ShaderNodeValToRGB")
    cr = ramp.color_ramp
    cr.interpolation = "CONSTANT"
    cr.elements[0].position = 0.13
    cr.elements[1].position = 0.812
    for pos in (0.31, 0.375, 0.429, 0.456, 0.488, 0.52, 0.545, 0.574, 0.61):
        cr.elements.new(pos)
    for el, col in zip(
        cr.elements,
        [
            "2F363D",
            "CC7734",
            "E6C598",
            "F1DFBB",
            "DCA060",
            "C05D23",
            "57473B",
            "293333",
            "12212C",
            "EDDBB5",
            "723616",
        ],
    ):
        el.color = rgba(col)
    wire(tex.outputs[0], ramp.inputs[0])
    wire(ramp.outputs[0], base(oil).inputs[0])
    relief(oil, tex.outputs[0], 0.003, 0.27)
    box("Impasto", (0, -0.023, 0), (1.012, 0.002, 0.623), oil, 0.0004, frame)


def shelf(mats):
    wood = noise(mat("Oiled ash", "A77343", 0.387), "88532C", "BA8858", 3, 0.00044)
    cx = 1.358
    for x in [cx - 0.287, cx + 0.287]:
        box(
            "Leaning ladder rail", (x, 1.709, 0.82), (0.035, 0.044, 1.654), wood, 0.004
        ).rotation_euler.x = -0.168
        box("Rear rail", (x, 2.035, 0.816), (0.027, 0.029, 1.632), wood, 0.003)
    for j in range(5):
        z = 0.081 + j * 0.366
        front = 1.525 + j * 0.062
        box(
            "Shelf",
            (cx, (front + 2.07) / 2, z),
            (0.579, 2.07 - front, 0.024),
            wood,
            0.0023,
        )
        if j in (1, 2):
            for i in range(5):
                w = 0.059
                h = 0.189 + 0.032 * cos(i * 3)
                box(
                    "Used book",
                    (cx - 0.22 + i * w, front + 0.123, z + 0.012 + h / 2),
                    (w - 0.002, 0.205, h),
                    [ink, cream, copper, walnut, sage][i],
                    0.002,
                )
                box(
                    "Spine mark",
                    (cx - 0.22 + i * w, front + 0.02, z + 0.12),
                    (0.032, 0.001, 0.01),
                    cream,
                )
        if j == 2:
            plants.small_plant(cx + 0.15, front + 0.119, z + 0.012, 0.098, mats)
    disk("Humidifier", (cx - 0.12, 1.832, 0.093), 0.114, 0.245, ceramic, edge=0.011)
    disk("Vapor vent", (cx - 0.12, 1.832, 0.339), 0.071, 0.003, ink)
    disk("Watering can", (cx + 0.139, 1.762, 0.093), 0.059, 0.138, brass)
    line("Spout", (cx + 0.175, 1.75, 0.17), (cx + 0.24, 1.755, 0.309), 0.009, brass)
    plants.small_plant(1.49, 1.816, 1.191, 0.127, mats)
    plants.small_plant(1.253, 1.902, 1.557, 0.148, mats)
    plants.small_plant(1.504, 1.894, 1.557, 0.086, mats)
    gear = group("Rangefinder camera", (1.207, 1.788, 1.246), angle=-0.145)
    box("Body", (0, 0, 0), (0.158, 0.074, 0.104), ink, 0.008, gear)
    silver = mat("Camera alloy", "BAB4AC", 0.32, 0.71)
    box("Top plate", (0, 0, 0.041), (0.158, 0.074, 0.026), silver, 0.003, gear)
    disk("Winder", (-0.046, 0, 0.054), 0.019, 0.013, silver, gear)
    for y, r, m in [
        (-0.037, 0.041, silver),
        (-0.046, 0.036, ink),
        (-0.054, 0.034, silver),
        (-0.062, 0.029, ink),
    ]:
        disk("Lens", (0, y, -0.005), r, 0.011, m, gear).rotation_euler.x = pi / 2
    plants.vine(
        [
            (1.24, 1.89, 1.68),
            (0.946, 2.054, 1.862),
            (0.595, 2.046, 1.922),
            (0.453, 2.045, 1.987),
            (0.11, 2.036, 1.979),
            (-0.321, 2.021, 1.985),
        ],
        mats,
        19,
        0.129,
    )
    plants.vine(
        [
            (1.23, 1.91, 1.71),
            (0.917, 1.928, 1.85),
            (0.684, 2.02, 1.792),
            (0.421, 2.01, 1.96),
            (0.228, 2.012, 2.05),
            (0.094, 2.032, 1.95),
        ],
        mats,
        17,
        0.127,
    )
    plants.vine(
        [
            (1.253, 1.882, 1.694),
            (1.09, 1.756, 1.634),
            (1.054, 1.647, 1.236),
            (0.991, 1.598, 0.895),
        ],
        mats,
        19,
        0.117,
    )
    plants.vine(
        [
            (1.48, 1.919, 1.636),
            (1.652, 1.886, 1.868),
            (1.466, 1.979, 2.158),
            (0.986, 2.11, 2.219),
            (0.864, 2.109, 1.923),
        ],
        mats,
        18,
        0.143,
    )
    plants.vine(
        [
            (1.517, 1.844, 1.299),
            (1.574, 1.631, 1.081),
            (1.465, 1.608, 0.945),
            (1.609, 1.529, 0.661),
        ],
        mats,
        14,
    )
    for i in range(3):
        box(
            "Sideboard drawer",
            (1.987, -0.514, 0.17 + i * 0.166),
            (0.47, 1.93, 0.159),
            walnut,
            0.005,
        )
        line(
            "Pull",
            (1.738, -0.649, 0.17 + i * 0.166),
            (1.738, -0.387, 0.17 + i * 0.166),
            0.008,
            brass,
        )
    box("Window console", (1.987, -0.514, 0.608), (0.536, 2.0, 0.046), walnut, 0.007)
    plants.small_plant(1.92, 0.028, 0.631, 0.192, mats)
    plants.small_plant(1.998, -0.55, 0.631, 0.138, mats)


def lighting():
    S.world = b.data.worlds.new("Window daylight")
    S.world.use_nodes = True
    bg = S.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.68, 0.804, 1, 1)
    bg.inputs[1].default_value = 0.33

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
        "North sky",
        (2.169, 0.167, 1.722),
        (0, 0.25, 0.75),
        106,
        3.23,
        1.875,
        (0.812, 0.913, 1.0),
    )
    panel(
        "Soft bounce",
        (-2.41, -0.474, 1.824),
        (0.2, 0.21, 0.74),
        19,
        2.6,
        2.34,
        (1, 0.85, 0.66),
    )
    panel(
        "Front room",
        (0.03, -2.53, 1.78),
        (-0.35, 0.61, 1.04),
        40,
        2.09,
        1.67,
        (0.94, 0.963, 1),
    )
    b.ops.object.light_add(type="SUN", location=(4, -3, 4))
    o = b.context.object
    o.data.energy = 8.15
    o.data.angle = 0.009
    o.name = "Afternoon sun"
    o.data.color = (1, 0.789, 0.512)
    o.rotation_euler = Vector((-1, 0.864, -0.331)).to_track_quat("-Z", "Y").to_euler()
    S.view_settings.view_transform = "AgX"
    S.view_settings.look = "AgX - Medium High Contrast"
    S.view_settings.exposure = -0.34


def furnish(style):
    colors = palette(style)
    finishes()
    shell(colors)
    sofa(colors)
    art()
    mats = plants.leaves(colors)
    shelf(mats)
    plants.monstera((-1.438, 1.398), mats)
    plants.monstera((1.585, 0.804), mats, -1, 1.055)
    lighting()
