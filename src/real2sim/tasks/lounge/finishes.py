"""Materials observed in the sunroom reference. All surface variation is evaluated in 3D."""

from math import sin, cos, pi, exp, copysign
import bpy
from real2sim.backends.blender.art import mat, noise, rgba, box, mesh, tube
from .surfaces import group, line, fabric, steel


def palette(ref):
    colors = {}
    for name, (real, edited) in ref["samples_srgb"].items():
        colors[name] = [0.32 * a + 0.68 * b for a, b in zip(real, edited)]
    return colors


def dye(col, gain=1, lift=0):
    return "".join(f"{max(0, min(255, round(x * gain + lift))):02x}" for x in col)


def base(m):
    return m.node_tree.nodes.get("Principled BSDF")


def mottling(m, stretch, scale, detail):
    tree = m.node_tree
    node = tree.nodes.new
    wire = tree.links.new
    mult = node("ShaderNodeVectorMath")
    mult.operation = "MULTIPLY"
    mult.inputs[1].default_value = stretch
    wire(node("ShaderNodeTexCoord").outputs["Object"], mult.inputs[0])
    tex = node("ShaderNodeTexNoise")
    tex.inputs["Scale"].default_value = scale
    tex.inputs["Detail"].default_value = detail
    tex.inputs["Roughness"].default_value = 0.695
    wire(mult.outputs[0], tex.inputs["Vector"])
    return tex.outputs[0]


def relief(m, value, depth, strength):
    tree = m.node_tree
    pin = base(m).inputs["Normal"]
    bump = tree.nodes.new("ShaderNodeBump")
    bump.inputs["Distance"].default_value = depth
    bump.inputs["Strength"].default_value = strength
    tree.links.new(value, bump.inputs["Height"])
    if pin.links:
        tree.links.new(pin.links[0].from_socket, bump.inputs["Normal"])
    tree.links.new(bump.outputs[0], pin)


def ranged(m, src, a, b):
    node = m.node_tree.nodes.new("ShaderNodeMapRange")
    node.inputs[1].default_value = 0.27
    node.inputs[2].default_value = 0.73
    node.inputs[3].default_value = a
    node.inputs[4].default_value = b
    m.node_tree.links.new(src, node.inputs[0])
    return node.outputs[0]


def finishes():
    # Natural lap marks and variations in the finish of the existing walnut.
    m = bpy.data.materials["Smoked walnut tabletop"]
    tree = m.node_tree
    wire = tree.links.new
    p = base(m)
    original = p.inputs["Base Color"].links[0].from_socket
    grain = mottling(m, (0.53, 7.5, 2.5), 10, 6)
    fine = mottling(m, (0.65, 16, 9), 52, 3)
    mix = tree.nodes.new("ShaderNodeMixRGB")
    mix.blend_type = "MULTIPLY"
    mix.inputs[0].default_value = 1.0
    wire(original, mix.inputs[1])
    wire(ranged(m, grain, 0.56, 2.14), mix.inputs[2])
    # Fine streaks run with the grain. Only worn patches show through the finish.
    patina = tree.nodes.new("ShaderNodeMixRGB")
    wire(mix.outputs[0], patina.inputs[1])
    patina.inputs[2].default_value = rgba("B57B42")
    marks = mottling(m, (0.131, 9, 4), 145, 2)
    wear = tree.nodes.new("ShaderNodeMapRange")
    for socket, value in zip(list(wear.inputs)[1:5], [0.625, 0.798, 0, 0.386]):
        socket.default_value = value
    wire(marks, wear.inputs[0])
    wire(wear.outputs[0], patina.inputs[0])
    wire(patina.outputs[0], p.inputs["Base Color"])
    wire(ranged(m, mottling(m, (1.2, 3.0, 2), 8, 7), 0.27, 0.53), p.inputs["Roughness"])
    relief(m, fine, 0.00019, 0.33)
    relief(m, grain, 0.00033, 0.34)
    # A lathed surface with close machining rings instead of a mirror coating.
    p = base(steel)
    p.inputs["Anisotropic"].default_value = 0.39
    tangent = steel.node_tree.nodes.new("ShaderNodeTangent")
    tangent.direction_type = "RADIAL"
    tangent.axis = "Z"
    steel.node_tree.links.new(tangent.outputs[0], p.inputs["Tangent"])
    rings = steel.node_tree.nodes.new("ShaderNodeTexWave")
    rings.wave_type = "RINGS"
    rings.rings_direction = "Z"
    rings.inputs["Scale"].default_value = 580
    rings.inputs["Distortion"].default_value = 0.42
    steel.node_tree.links.new(
        steel.node_tree.nodes.new("ShaderNodeTexCoord").outputs["Object"],
        rings.inputs[0],
    )
    relief(steel, rings.outputs[0], 0.000028, 0.11)
    steel.node_tree.links.new(
        ranged(steel, mottling(steel, (0.4, 0.4, 4), 250, 3), 0.158, 0.209),
        p.inputs["Roughness"],
    )
    # Blue glaze and fruit skin keep the task colors. Add glaze speckle and skin pores.
    for label in ("Gala apple", "Conference pear", "Cobalt glaze", "Recycled PET"):
        m = bpy.data.materials[label]
        relief(
            m,
            mottling(m, (1, 1, 1), 850 if label != "Cobalt glaze" else 490, 3),
            0.00009,
            0.15,
        )
    for label in ("Gala apple", "Conference pear"):
        fruit = bpy.data.materials[label]
        for node in fruit.node_tree.nodes:
            if node.type == "TEX_NOISE" and node.inputs["Scale"].default_value == 100:
                node.inputs["Scale"].default_value = 79
            if node.type == "VALTORGB" and len(node.color_ramp.elements) == 2:
                for stop in node.color_ramp.elements:
                    stop.position -= 0.015
    base(bpy.data.materials["Gala apple"]).inputs["Coat Weight"].default_value = 0.103
    g = bpy.data.materials["Cobalt glaze"]
    ramp = next(x for x in g.node_tree.nodes if x.type == "VALTORGB")
    ramp.color_ramp.elements[0].color = rgba("10314C")
    ramp.color_ramp.elements[1].color = rgba("136894")


def upholstery(col):
    hide = noise(
        mat(
            "Cognac aniline",
            dye(col),
            0.47,
            **{"Coat Weight": 0.13, "Coat Roughness": 0.315},
        ),
        dye(col, 0.76, -3),
        dye(col, 1.08, 3),
        17,
        0.00031,
        5,
    )
    relief(hide, mottling(hide, (1, 1, 1), 365, 3), 0.00066, 0.36)
    hide.node_tree.links.new(
        ranged(hide, mottling(hide, (1, 1, 1), 9, 6), 0.32, 0.59),
        base(hide).inputs["Roughness"],
    )
    return hide


def softblock(name, p, dims, material, angle=0, seat=False):
    # Parametric squarish cushion, puffed panels, rolled hems and small compression folds.
    origin = group(name, p)
    origin.rotation_euler.x = angle
    w, d, h = [v * 0.5 for v in dims]

    def sp(x, n):
        return copysign(abs(x) ** n, x)

    def surface(a, t):
        x = sp(cos(a), 0.17) * sp(cos(t), 0.19)
        y = sp(sin(a), 0.22) * sp(cos(t), 0.19)
        z = sp(sin(t), 0.26)
        u, v, face = (x, y, z) if seat else (x, z, -y)
        edge = 1 - max(abs(u), abs(v))
        flanks = sin(54 * u + 5 * v + 2 * sin(v * 8)) ** 7
        ends = sin(51 * v + 4 * u + sin(13 * u)) ** 9
        wrinkle = flanks * exp(-12 * (1 - abs(v))) + ends * exp(-11 * (1 - abs(u)))
        puff = (
            0.018 * (1 - u * u) * (1 - v * v)
            + 0.005 * wrinkle
            - 0.0025 * sin(24 * u + 8 * v) * exp(-7 * edge)
        ) * max(0, face) ** 3
        sag = 0.006 * (1 - u * u) * (1 - v * v) * cos(6 * u + 1.1)
        return (
            x * w,
            y * d if seat else y * d - puff,
            z * h + (puff - sag if seat else 0.004 * cos(11 * x) * z**2),
        )

    n, k = 152, 64
    verts = [
        surface(2 * pi * (j + 0.5) / n, -pi / 2 + pi * (i + 0.02) / (k + 0.04))
        for i in range(k + 1)
        for j in range(n)
    ]
    faces = []
    for i in range(k):
        for j in range(n):
            a = i * n + j
            b = i * n + (j + 1) % n
            faces.append((a, b, b + n, a + n))
    faces += [tuple(reversed(range(n))), tuple(range(n * k, n * (k + 1)))]
    mesh(name + " / hide", verts, faces, material, origin)
    for angle in [-0.65, 0.73] if seat else [-0.72, 0.71]:
        tube(
            "Hand rolled seam",
            [surface(2 * pi * (j + 0.5) / n, angle) for j in range(n + 1)],
            0.0024,
            material,
            origin,
            2,
            False,
        )


def sofa(colors):
    from .room import pillow

    hide = upholstery(colors["leather"])
    brass = mat("Patinated feet", "453427", 0.4, 0.68)
    linen = fabric("Ochre bouclé", dye(colors["linen"], 1.035, 8), 0.0014)
    for x in [-0.845, 0.845]:
        for y in [1.13, 1.707]:
            line(
                "Tapered metal leg",
                (1.047 * x, y - 0.035, 0),
                (x, y, 0.222),
                0.022,
                brass,
            )
    box("Divan frame", (0, 1.445, 0.247), (1.995, 0.816, 0.103), hide, 0.032)
    for s in [-1, 1]:
        softblock(
            "Seat", (0.5 * s, 1.40, 0.378), (0.999, 0.781, 0.161), hide, seat=True
        )
        for j in range(2):
            softblock(
                "Back panel",
                (0.5 * s, 1.717 + 0.052 * j, 0.584 + 0.278 * j),
                (0.997, 0.191, 0.278),
                hide,
                -0.175,
            )
        pillow(
            "Washed ochre",
            (s * 0.484 + 0.038, 1.392 + s * 0.032, 0.669 + s * 0.009),
            (0.47, 0.181, 0.461 + s * 0.029),
            linen,
            -0.174 * s + 0.122,
            -0.25 + s * 0.08,
        )
    line("Divan welt", (-0.963, 1.037, 0.294), (0.963, 1.037, 0.294), 0.0035, hide)
