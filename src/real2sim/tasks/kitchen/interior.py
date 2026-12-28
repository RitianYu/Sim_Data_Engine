"""Daylit domestic kitchen. Background furnishings are render geometry."""

import math

from .palette import oak, steel, brass, china, green, dark
from real2sim.backends.blender.art import (
    S,
    Vector,
    b,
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
    sin,
    tube,
)
from real2sim.tasks.kitchen.spec import CLOTH, SALT


def kitchen(bundle):
    center = bundle.instances["table"]["position_m"]
    size = bundle.geometry("table")["size_m"]
    Z = center[2] + size[2] / 2
    sage = mat("Sage enamel", "78958b", 0.38)
    shadow = mat("Cabinet shadow", "394845")
    cream = mat("Warm limewash", "e9e5db")
    linen = noise(mat("Tea towel", "3d6a73"), "375c60", "76a1a1", 52, 0.00064)
    weave = mat("Cotton band", "fff1cc")
    maple = mat("Warm endgrain", "ac7347")
    backsplash = [
        mat("Handmade tile " + str(i), c, 0.19)
        for i, c in enumerate(("f2f0e5", "ebe9da", "fffcef", "edede4"))
    ]
    grout = mat("Mortar", "bbb6a9")
    quartz = noise(mat("Quartz", "f2ecdf"), "d3cdc0", "fbf7ec", 74, 0.00014)
    floor = mat("Floor", "b98b62")
    box("Floor", (0, 0, -0.02), (7, 8, 0.04), floor)
    box("Oak | 1200 × 800", center, size, oak, 0.006)
    for i in [-1, 1]:
        for j in [-1, 1]:
            box(
                "Table leg",
                (i * 0.519, j * 0.314, 0.36),
                (0.066, 0.066, 0.72),
                oak,
                0.006,
            )
        box("Apron", (0, i * 0.307, 0.675), (1.04, 0.025, 0.09), oak, 0.003)
    # Kitchen units
    box("Rear plaster", (0, 1.36, 1.4), (5.6, 0.04, 2.8), cream)
    box("Kitchen wall", (2.22, 0, 1.4), (0.04, 4, 2.8), cream)
    box("Plinth", (0, 1.05, 0.061), (4.32, 0.55, 0.122), shadow)
    box("Base units", (0, 1, 0.37), (4.32, 0.63, 0.56), shadow)
    box("Worktop", (-1.461, 0.99, 0.89), (1.448, 0.66, 0.04), quartz, 0.002)
    box("Worktop", (1.011, 0.99, 0.89), (2.348, 0.66, 0.04), quartz, 0.002)
    for y in (0.732, 1.24):
        box("Stone surround", (-0.45, y, 0.89), (0.58, 0.17, 0.04), quartz, 0.002)
    for i in range(9):
        x = (i - 4) * 0.48
        box("Sage cabinet", (x, 0.666, 0.48), (0.474, 0.036, 0.774), sage, 0.003)
        box("Raised panel", (x, 0.646, 0.48), (0.381, 0.015, 0.655), sage, 0.005)
        tube(
            "Pull",
            [
                (x - 0.075, 0.638, 0.762),
                (x - 0.075, 0.614, 0.762),
                (x + 0.075, 0.614, 0.762),
                (x + 0.075, 0.638, 0.762),
            ],
            0.0055,
            brass,
            None,
            3,
            False,
        )
    box("Grout", (0, 1.318, 1.35), (4.4, 0.024, 0.88), grout)
    for j in range(8):
        for i in range(-13, 14):
            box(
                "Subway tile",
                (i * 0.18 + j % 2 * 0.09, 1.30, 0.955 + j * 0.09),
                (0.177, 0.012, 0.087),
                random.choice(backsplash),
                0.002,
            )
    box("Shelf", (0, 1.164, 1.512), (4.1, 0.285, 0.04), oak, 0.004)
    for i in range(9):
        x = (i - 4) * 0.48
        box("Upper cabinet", (x, 1.105, 2.025), (0.475, 0.41, 0.83), cream, 0.004)
        ball("Brass knob", (x + 0.16, 0.88, 1.70), 0.016, brass)
    # Sink, faucet, chopping boards
    for x in (-0.735, -0.165):
        box("Sink rim", (x, 0.981, 0.913), (0.043, 0.395, 0.007), steel, 0.003)
        box("Sink side", (x, 0.981, 0.825), (0.042, 0.38, 0.174), steel, 0.006)
    for y in (0.800, 1.162):
        box("Sink lip", (-0.45, y, 0.913), (0.532, 0.034, 0.007), steel, 0.003)
        box("Sink side", (-0.45, y, 0.825), (0.53, 0.034, 0.174), steel, 0.004)
    box("Sink basin", (-0.45, 0.981, 0.735), (0.56, 0.35, 0.026), steel, 0.010)
    ball("Drain", (-0.45, 0.981, 0.749), (0.042, 0.042, 0.002), dark)
    tube(
        "Faucet",
        [
            (-0.45, 1.197, 0.912),
            (-0.45, 1.197, 1.198),
            (-0.45, 1.15, 1.258),
            (-0.45, 1.023, 1.231),
            (-0.45, 1.018, 1.172),
        ],
        0.014,
        steel,
        None,
        5,
    )
    tube(
        "Lever",
        [(-0.45, 1.197, 1.008), (-0.387, 1.197, 1.008), (-0.387, 1.197, 1.11)],
        0.009,
        steel,
        None,
        4,
        False,
    )
    for i, xx in enumerate([0.408, 0.635]):
        p = empty("Chopping board", (xx, 1.174 - 0.038 * i, 0.917))
        p.rotation_euler = (math.radians(-12), 0, 0.10 * i)
        h = 0.345 - i * 0.094
        box(
            "Board",
            (0, 0, h / 2),
            (0.281 - i * 0.04, 0.028, h),
            oak if i else maple,
            0.013,
            p,
        )
        box(
            "Grip",
            (0, 0, h + 0.028),
            (0.07, 0.025, 0.09),
            oak if i else maple,
            0.012,
            p,
        )
    for i, x in enumerate([-0.045, 0.091, 0.215]):
        h = 0.16 + i * 0.035
        lathe(
            "Pantry canister",
            [(0.045, 0), (0.056, 0.006), (0.056, h - 0.008), (0.046, h)],
            china,
            None,
            pos=(x, 0.983, 0.91),
        )
        lathe(
            "Lid",
            [(0.055, 0), (0.055, 0.015), (0.053, 0.019), (0.001, 0.02)],
            oak,
            None,
            pos=(x, 0.983, 0.91 + h),
        )
    # daylight window on left
    box("Wall below window", (-1.43, 0, 0.425), (0.1, 4, 0.85), cream)
    for y in (-1.56, 1.31):
        box("Window reveal", (-1.43, y, 1.65), (0.10, 1.32, 1.7), cream)
    for y in (-0.92, -0.31, 0.64):
        box("Window frame", (-1.41, y, 1.65), (0.09, 0.065, 1.69), china, 0.004)
    for z in (0.86, 1.56, 2.51):
        box("Window rail", (-1.41, -0.135, z), (0.09, 1.56, 0.06), china, 0.004)
    box("Sill", (-1.33, -0.135, 0.86), (0.31, 1.63, 0.043), oak, 0.004)
    foliage = [
        mat("Leaf " + h, h, 0.45) for h in ("24542b", "50772c", "4b7926", "74983e")
    ]
    clay = mat("Terracotta", "b96443")
    for x, y in [(0.852, 0.996), (-1.271, 1.045)]:
        pot = empty("Basil", (x, y, 0.91))
        lathe(
            "Clay pot",
            [
                (0.069, 0),
                (0.087, 0.133),
                (0.094, 0.134),
                (0.094, 0.16),
                (0.085, 0.16),
                (0.082, 0.147),
            ],
            clay,
            pot,
        )
        for k in range(29):
            a = random.uniform(0, 2 * pi)
            l = random.uniform(0.06, 0.18)
            peak = (l * 0.54 * cos(a), l * 0.54 * sin(a), random.uniform(0.22, 0.42))
            tube("Stalk", [(0, 0, 0.12), peak], 0.0017, green, pot, 1, False)
            leaf(
                "Basil",
                pot,
                peak,
                (l * 0.65 * cos(a), l * 0.65 * sin(a), -0.054),
                0.034,
                0.043,
                random.choice(foliage),
            )
    # Small tabletop clutter
    cloth = empty("Folded tea towel", (*CLOTH, Z))
    cloth.rotation_euler.z = -0.19
    for z in (0.002, 0.005, 0.008):
        box("Fold", (0, 0, z), (0.227, 0.156, 0.0038), linen, 0.0018, cloth)
    for x in (-0.091, -0.085, 0.085, 0.091):
        box("Woven line", (x, 0, 0.010), (0.0027, 0.155, 0.0004), weave, 0, cloth)
    spoon = empty("Coffee spoon", (-0.345, -0.24, Z + 0.012))
    spoon.rotation_euler.z = 0.22
    box("Handle", (-0.025, 0, 0.004), (0.126, 0.010, 0.003), steel, 0.0014, spoon)
    ball("Spoon bowl", (0.056, 0, 0.004), (0.029, 0.017, 0.005), steel, spoon)
    lathe(
        "Pepper mill",
        [
            (0.024, 0),
            (0.025, 0.004),
            (0.021, 0.010),
            (0.022, 0.017),
            (0.014, 0.042),
            (0.018, 0.055),
            (0.022, 0.059),
            (0.021, 0.061),
            (0.016, 0.066),
            (0.001, 0.066),
        ],
        maple,
        pos=(*SALT, Z),
    )
    ball("Mill top", (*SALT, Z + 0.071), (0.022, 0.022, 0.017), maple)
    ball("Nut", (*SALT, Z + 0.089), (0.005, 0.005, 0.003), steel)


def studio():
    S.world = b.data.worlds.new("Morning")
    S.world.use_nodes = True
    bg = S.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.78, 0.86, 1, 1)
    bg.inputs[1].default_value = 0.235

    def light(name, p, w, size, color, at):
        b.ops.object.light_add(type="AREA", location=p)
        o = b.context.object
        o.name = name
        o.data.energy = w
        o.data.color = color
        o.data.shape = "RECTANGLE"
        o.data.size = size
        o.data.size_y = size * 1.3
        o.rotation_euler = (Vector(at) - o.location).to_track_quat("-Z", "Y").to_euler()

    light("Daylight", (-1.56, -0.28, 1.84), 89, 1.52, (0.94, 0.97, 1), (0, 0.1, 0.86))
    light("Bounce", (1.36, -0.52, 2.11), 22, 1.64, (1, 0.90, 0.78), (0.14, 0, 0.59))
    light("Sky reflection", (0.25, 0.74, 2.31), 21, 1.38, (1, 1, 0.97), (0.14, 0, 0.64))
    b.ops.object.light_add(type="SUN", location=(-3.4, -1.38, 3.9))
    sun = b.context.object
    sun.data.energy = 3.1
    sun.data.angle = 0.054
    sun.data.color = (1, 0.84, 0.62)
    sun.rotation_euler = Vector((1, 0.30, -0.637)).to_track_quat("-Z", "Y").to_euler()
