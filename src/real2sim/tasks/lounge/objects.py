"""Individually editable tabletop objects, in their own local frames."""

from math import pi, cos, sin, exp
from real2sim.backends.blender.art import (
    mat,
    noise,
    leaf,
    tube,
    ball,
    lathe,
    rings,
    mesh,
    rgba,
)
from .surfaces import steel, brass, ink, cream, ceramic, letters, line, disk, fabric


def bowl(parent, geom):
    wall = geom["profile_m"]
    path = [(0.0001, 0), (0.042, 0), (0.045, 0.0006), (0.059, 0.0006)] + wall
    path += [
        (0.0985, 0.0615),
        (0.0996, 0.062),
        (0.1, 0.063),
        (0.0996, 0.064),
        (0.0988, 0.0646),
        (0.0975, 0.0646),
        (0.0965, 0.0635),
    ]
    path += [(r - 0.00195, z + 0.0015) for r, z in reversed(wall[1:])]
    path += [
        (0.066, 0.0055),
        (0.059, 0.0047),
        (0.05, 0.0047),
        (0.02, 0.0047),
        (0.0001, 0.0047),
    ]
    lathe("Double return rim / Ø200", path, steel, parent, 160)
    lathe(
        "Foot bead",
        [(0.039, 0.0008), (0.04, 0), (0.045, 0), (0.046, 0.0008)],
        steel,
        parent,
        128,
    )


def fruit(parent, pear=False):
    stem = noise(mat("Stem", "5C3522"), "362216", "957448", 9)
    green = noise(mat("Leaf", "536320", 0.44), "2C4810", "789437", 9)
    color = "C4B84B" if pear else "B4231E"
    m = mat(
        "Conference pear" if pear else "Gala apple",
        color,
        0.445 if pear else 0.325,
        **{
            "Coat Weight": 0.045 if pear else 0.16,
            "Coat Roughness": 0.26,
            "Subsurface Weight": 0.04,
            "Subsurface Scale": 0.002,
        },
    )
    nd = m.node_tree.nodes
    wire = m.node_tree.links.new
    p = nd.get("Principled BSDF")
    tex = nd.new("ShaderNodeTexNoise")
    tex.inputs["Scale"].default_value = 3.6 if pear else 4.4
    tex.inputs["Detail"].default_value = 5.0
    mult = nd.new("ShaderNodeVectorMath")
    mult.operation = "MULTIPLY"
    mult.inputs[1].default_value = (1.4, 1.4, 0.52) if pear else (3.4, 3.4, 0.31)
    wire(nd.new("ShaderNodeTexCoord").outputs["Generated"], mult.inputs[0])
    wire(mult.outputs[0], tex.inputs[0])
    ramp = nd.new("ShaderNodeValToRGB")
    cr = ramp.color_ramp
    colors = (
        ["826123", "A09B2A", "CAC042", "E2C663"]
        if pear
        else ["841014", "AC1720", "C4231A", "DF7932"]
    )
    cr.elements[0].position = 0.24
    cr.elements[1].position = 0.77
    cr.elements.new(0.43)
    cr.elements.new(0.606)
    for k, col in zip(cr.elements, colors):
        k.color = rgba(col)
    wire(tex.outputs[0], ramp.inputs[0])
    fine = nd.new("ShaderNodeTexNoise")
    fine.inputs["Scale"].default_value = 100
    fine.inputs["Detail"].default_value = 2
    spots = nd.new("ShaderNodeValToRGB")
    spots.color_ramp.elements[0].position = 0.643 if pear else 0.676
    spots.color_ramp.elements[1].position = 0.70 if pear else 0.731
    wire(fine.outputs[0], spots.inputs[0])
    mix = nd.new("ShaderNodeMixRGB")
    mix.inputs[2].default_value = rgba("6D4D1D" if pear else "FFC386")
    wire(spots.outputs[0], mix.inputs[0])
    wire(ramp.outputs[0], mix.inputs[1])
    wire(mix.outputs[0], p.inputs[0])
    bump = nd.new("ShaderNodeBump")
    bump.inputs["Distance"].default_value = 0.00019
    bump.inputs["Strength"].default_value = 0.32
    wire(fine.outputs[0], bump.inputs["Height"])
    wire(bump.outputs[0], p.inputs["Normal"])
    verts = []
    for i in range(81):
        t = 0.0001 + (pi - 0.0002) * i / 80
        h = -cos(t)
        for j in range(112):
            a = j * pi / 56
            if pear:
                f = (h + 1) / 2
                r = (
                    0.039
                    * sin(t)
                    * (1.16 - 0.68 * f + 0.086 * cos(2 * pi * (f - 0.31)))
                )
                z = (
                    0.055 * h
                    + 0.020
                    + 0.0032 * exp(-t * t * 33)
                    - 0.005 * exp(-((pi - t) ** 2) * 58)
                )
                dx = 0.004 * f * f
            else:
                r = 0.0363 * sin(t) ** 0.83 * (1 + 0.096 * h)
                z = (
                    0.0365 * h
                    + 0.0058 * exp(-t * t * 13)
                    - 0.0097 * exp(-((pi - t) ** 2) * 10)
                )
                dx = 0.001 * h
            r *= 1 + 0.024 * cos(5 * a + 0.6) * (0.4 + h * h) + 0.009 * sin(a * 3 - t)
            z += 0.00165 * cos(5 * a + 0.6) * sin(t) ** 0.6 * h**4
            verts.append((r * cos(a) + dx, r * sin(a), z))
    rings("Yellow pear" if pear else "Red apple", verts, 112, m, parent)
    z = 0.069 if pear else 0.026
    x = 0.004 if pear else 0.001
    tube(
        "Fruit stem",
        [
            (x, 0, z),
            (x - 0.001, 0, z + 0.008),
            (x - 0.006, 0.002, z + 0.016),
            (x - 0.006, 0.005, z + 0.022),
        ],
        0.00175,
        stem,
        parent,
    )
    if not pear:
        leaf(
            "Apple leaf",
            parent,
            (x - 0.004, 0, z + 0.016),
            (0.024, 0.015, 0.002),
            0.0064,
            0.004,
            green,
        )
        line(
            "Leaf spine",
            (x - 0.004, 0, z + 0.016),
            (0.021, 0.015, z + 0.018),
            0.00019,
            green,
            parent,
        )


def mug(parent):
    glaze = noise(
        mat("Cobalt glaze", "1A59A4", 0.185, **{"Coat Weight": 0.36}),
        "104786",
        "236DAF",
        4,
        0.00011,
    )
    lathe(
        "Glazed blue cup",
        [
            (0.0001, 0.001),
            (0.028, 0.001),
            (0.029, 0),
            (0.033, 0),
            (0.035, 0.003),
            (0.04, 0.009),
            (0.043, 0.021),
            (0.044, 0.094),
            (0.044, 0.097),
            (0.043, 0.098),
            (0.041, 0.098),
            (0.040, 0.096),
            (0.039, 0.028),
            (0.038, 0.018),
            (0.035, 0.012),
            (0.030, 0.009),
            (0.002, 0.009),
        ],
        glaze,
        parent,
        120,
    )
    tube(
        "Ceramic handle",
        [
            (0.039, 0, 0.078),
            (0.064, 0, 0.078),
            (0.075, 0, 0.061),
            (0.071, 0, 0.038),
            (0.057, 0, 0.024),
            (0.039, 0, 0.025),
        ],
        0.0069,
        glaze,
        parent,
        5,
    )
    lathe(
        "Pale rim",
        [(0.0437, 0.0974), (0.043, 0.0983), (0.0417, 0.0984), (0.0405, 0.0979)],
        ceramic,
        parent,
        120,
        caps=False,
    )
    disk(
        "Tea", (0, 0, 0.061), 0.0402, 0.0008, mat("Black tea", "4C2212", 0.116), parent
    )


def curved_label(text, angle, size, parent, shear):
    from real2sim.backends.blender.art import b

    label = letters(text, (0, 0, 0), size, cream, parent, shear=shear)
    b.context.view_layer.update()
    geo = b.data.meshes.new_from_object(
        label.evaluated_get(b.context.evaluated_depsgraph_get())
    )
    if size > 0.01:
        import bmesh

        # Split the long straight strokes too. Unsliced triangles form chords under the label.
        bm = bmesh.new()
        bm.from_mesh(geo)
        bmesh.ops.triangulate(bm, faces=bm.faces[:])
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=5, use_grid_fill=True)
        bm.to_mesh(geo)
        bm.free()
    for v in geo.vertices:
        x, y, _ = v.co
        t = angle - y / 0.03355
        v.co = (0.03356 * cos(t), 0.03356 * sin(t), 0.116 + x)
    geo.update()
    wrapped = b.data.objects.new("Printed " + text, geo)
    b.context.scene.collection.objects.link(wrapped)
    wrapped.parent = parent
    if not geo.materials:
        geo.materials.append(cream)
    b.data.objects.remove(label, do_unlink=True)


def soda(parent):
    pet = mat(
        "Recycled PET",
        "573533",
        0.11,
        0,
        **{"Transmission Weight": 0.55, "IOR": 1.47, "Coat Weight": 0.3},
    )
    syrup = mat(
        "Cola concentrate",
        "230903",
        0.116,
        0,
        **{"Transmission Weight": 0.09, "Coat Weight": 0.35},
    )
    red = mat("Vermilion label", "D50D17", 0.285)
    shape = [
        (0.002, 0.004),
        (0.017, 0.002),
        (0.027, 0.001),
        (0.031, 0.003),
        (0.033, 0.007),
        (0.034, 0.019),
        (0.0338, 0.026),
        (0.03, 0.048),
        (0.029, 0.058),
        (0.030, 0.067),
        (0.034, 0.079),
        (0.033, 0.083),
        (0.033, 0.149),
        (0.034, 0.151),
        (0.0337, 0.16),
        (0.032, 0.171),
        (0.028, 0.18),
        (0.019, 0.192),
        (0.014, 0.199),
        (0.013, 0.208),
        (0.013, 0.219),
    ]
    o = lathe("Cola PET shell", shape, pet, parent, 112)
    o.modifiers.new("Plastic", "SOLIDIFY").thickness = 0.00048
    lathe(
        "Dark cola",
        [(r - 0.00092, z + 0.0006) for r, z in shape[:-2]],
        syrup,
        parent,
        112,
    )
    for i in range(5):
        a = i * 2 * pi / 5
        ball(
            "Base lobe",
            (0.021 * cos(a), 0.021 * sin(a), 0.0066),
            (0.0112, 0.0112, 0.0067),
            syrup,
            parent,
        )
    lathe(
        "Wrap",
        [(0.0332, 0.083), (0.0333, 0.084), (0.0333, 0.148), (0.0332, 0.149)],
        red,
        parent,
        128,
        caps=False,
    )
    for k in [0.0845, 0.1468]:
        lathe(
            "White label trim",
            [(0.03338, k), (0.03338, k + 0.00065)],
            cream,
            parent,
            128,
            caps=False,
        )
    # Wrap the type on the bottle, so the print never protrudes below the support plane.
    for a in [3.57, 0.428]:
        curved_label("Cola", a, 0.027, parent, 0.24)
        curved_label("O R I G I N A L", a + 0.343, 0.0043, parent, 0)
        curved_label("CLASSIC   /   500 mL", a - 0.35, 0.0035, parent, 0)
    disk("Neck band", (0, 0, 0.204), 0.0158, 0.0024, pet, parent)
    disk("Red screw cap", (0, 0, 0.209), 0.0153, 0.018, red, parent)
    for i in range(56):
        a = pi * i / 28
        line(
            "Grip flute",
            (0.0153 * cos(a), 0.0153 * sin(a), 0.212),
            (0.0153 * cos(a), 0.0153 * sin(a), 0.225),
            0.00028,
            red,
            parent,
        )


def pencils(roots, bundle):
    parent = roots["pencil_cup"]
    m = noise(mat("Chalk speckle", "dcd0b8", 0.54), "B39D7B", "E8D8BC", 72, 0.0006)
    lathe(
        "Thrown pencil cup",
        [
            (0.0001, 0),
            (0.039, 0),
            (0.043, 0.004),
            (0.043, 0.103),
            (0.042, 0.105),
            (0.038, 0.105),
            (0.037, 0.104),
            (0.037, 0.008),
            (0.034, 0.005),
            (0.001, 0.005),
        ],
        m,
        parent,
    )
    lathe("Glaze stripe", [(0.0431, 0.014), (0.0431, 0.028)], ink, parent, caps=False)
    for i in range(3):
        name = f"pencil_{i + 1}"
        parent = roots[name]
        g = bundle.geometry(name)
        h = g["length_m"]
        paint = mat("Enamel " + str(i), g["color"], 0.36)
        lathe("Hexagonal shaft", [(0.004, 0.009), (0.004, h - 0.018)], paint, parent, 6)
        lathe("Cedar", [(0.004, h - 0.018), (0.0009, h - 0.003)], cream, parent, 6)
        lathe("Graphite point", [(0.001, h - 0.003), (0.0001, h)], ink, parent, 16)
        disk("Ferrule", (0, 0, 0.006), 0.0042, 0.009, brass, parent, edge=0.0002)
        disk("Eraser", (0, 0, 0), 0.00395, 0.006, mat("Eraser", "BD725D"), parent)


def towel(parent):
    base = fabric("Oatmeal herringbone", "DFD5BA")
    stripe = fabric("Teal yarn", "306065")

    def point(i, j):
        u = i / 86
        v = j / 72
        x = (u - 0.5) * 0.248 + 0.009 * sin(v * 6 + 3 * u) + 0.005 * cos(v * 9 + u)
        y = (v - 0.5) * 0.176 + 0.010 * cos(u * 8 + v * 3) + 0.004 * sin(13 * u + 3 * v)
        f = sin(17 * u + 4 * sin(4 * v) + 2 * v) * 0.5 + 0.5
        g = sin(28 * u + 7 * v + sin(u * 8)) * 0.5 + 0.5
        z = (
            0.002
            + 0.013 * f**3 * (1 - v)
            + 0.011 * g**3 * v
            + 0.022 * exp(-(((v - 0.67 + 0.18 * sin(7 * u)) / 0.095) ** 2)) * u
            + 0.004 * sin(17 * v + 5 * u) ** 4
        )
        return (x, y, z)

    verts = [point(i, j) for j in range(73) for i in range(87)]
    faces = []
    for j in range(72):
        for i in range(86):
            k = i + j * 87
            faces.append((k, k + 1, k + 88, k + 87))
    obj = mesh("Gathered dishcloth", verts, faces, base, parent)
    obj.data.materials.append(stripe)
    for j in range(72):
        for i in [3, 5, 6, 7, 10, 75, 78, 79, 80, 82]:
            obj.data.polygons[j * 86 + i].material_index = 1
    obj.modifiers.new("Cotton", "SOLIDIFY").thickness = 0.0015
    for row in [[point(i, j) for i in range(87)] for j in [0, 72]] + [
        [point(i, j) for j in range(73)] for i in [0, 86]
    ]:
        tube("Rolled hem", row, 0.00125, base, parent, 2, False)
