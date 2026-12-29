"""Physical-scale finish layers for editable Blender assets. Preserve authored textures."""

import re

import bpy as b


def light_plan(recipe, profile):
    day = profile.get("daylight", min(1.0, recipe["sun"] * 1.5))
    side = profile.get("side", -1)
    power = profile.get("power", 1.0)
    if not 0 <= day <= 1 or side not in (-1, 1) or not 0 < power <= 3:
        raise ValueError("Invalid lighting controls")
    sky = (0.078, 0.113, 0.197)
    lights = [
        ((side * 1.28, 0.48, 0.93), 35, 1.02, 1.45, (0.72, 0.856, 1.0)),
        ((side * 1.36, -0.77, 0.66), 12, 0.67, 1.53, (0.79, 0.92, 1.0)),
        ((-0.81 * side, -1.17, 0.81), 11, 1.02, 0.8, (1.0, 0.915, 0.84)),
        ((-0.71 * side, 0.69, 1.25), 17, 0.49, 0.23, (1.0, 0.709, 0.438)),
        ((0.55, 0.65, 0.89), 9, 1.18, 0.068, (1.0, 0.79, 0.53)),
        ((0.33, -0.2, 1.37), 45 * (1 - day) + 5, 1.12, 0.41, (0.93, 0.965, 1.0)),
        ((1.56 * side, -0.55, 1.17), 2.1 * day, 0.058, 0, (1.0, 0.828, 0.64)),
    ]
    # Near window, inside walls. Narrow source gives a direction even under a ceiling.
    if profile.get("shade"):
        lights.append(
            ((1.06 * side, -0.39, 0.81), 106 * day, 0.061, 0.075, (1.0, 0.832, 0.638))
        )
    else:
        lights.append(((0.86 * side, -0.24, 0.77), 79, 0.33, 0.82, (0.93, 0.962, 1.0)))
    return sky, [(p, e * power, w, h, rgb) for p, e, w, h, rgb in lights if e]


def finish_type(name, shader, profile):
    key = name.lower()
    for term, kind in profile.get("finishes", {}).items():
        if term.lower() in key:
            return kind
    if shader.inputs["Metallic"].default_value > 0.45 or re.search(
        "metal|alumi|steel|chrome|foil|brass|gold|nickel|copper|iron|brushed|rolled",
        key,
    ):
        return "metal"
    if shader.inputs["Transmission Weight"].default_value > 0.2 or re.search(
        "glass|vitrum|acrylic", key
    ):
        return "glass"
    if re.search("fabric|towel|wool|cotton|linen|canvas|couch|rug|velvet|fuzz", key):
        return "cloth"
    if re.search("wood|oak|grain|veneer|pine|bamboo|ash |walnut", key):
        return "wood"
    if re.search("print|label|kraft|paper|carton|pulp|sleeve", key):
        return "paper"
    if re.search("apple|kiwi|flesh|peel|lime_0", key):
        return "fruit"
    return "satin"


# Grain size, relief height (metres), roughness variation, tint variation.
FINISH = {
    "metal": (0.00042, 0.000009, 0.19, 0.048),
    "glass": (0.0021, 0.000004, 0.058, 0.012),
    "cloth": (0.00094, 0.00017, 0.17, 0.31),
    "wood": (0.00125, 0.000071, 0.22, 0.22),
    "paper": (0.00046, 0.000044, 0.19, 0.18),
    "fruit": (0.0011, 0.000068, 0.15, 0.15),
    "satin": (0.00078, 0.000036, 0.20, 0.12),
}


def finish(mat, shader, kind, strength):
    tree = mat.node_tree
    nodes = tree.nodes
    connect = tree.links.new
    scale, height, variation, tint = FINISH[kind]
    x, y = shader.location

    def node(t, dx, dy):
        n = nodes.new("ShaderNode" + t)
        n.location = (x + dx, y + dy)
        n.label = "Surface / " + kind
        return n

    def inherit(socket, target):
        if socket.is_linked:
            connect(socket.links[0].from_socket, target)
        else:
            target.default_value = socket.default_value

    pos = node("NewGeometry", -1520, -590).outputs["Position"]
    if kind in {"wood", "metal"}:
        grain = node("VectorMath", -1310, -350)
        grain.operation = "MULTIPLY"
        grain.inputs[1].default_value = (0.09 if kind == "wood" else 0.035, 1, 0.76)
        connect(pos, grain.inputs[0])
        fine = grain.outputs[0]
    else:
        fine = pos

    def noise(coords, freq, y):
        n = node("TexNoise", -1080, y)
        n.inputs["Scale"].default_value = freq
        n.inputs["Detail"].default_value = 3.0
        n.inputs["Roughness"].default_value = 0.63
        connect(coords, n.inputs["Vector"])
        return n.outputs["Fac"]

    micro = noise(fine, 1 / scale, -720)
    smudges = noise(pos, 31.0, -340)

    def linear(src, gain, bias, y):
        op = node("Math", -820, y)
        op.operation = "MULTIPLY_ADD"
        connect(src, op.inputs[0])
        op.inputs[1].default_value = gain
        op.inputs[2].default_value = bias
        return op.outputs[0]

    rough = shader.inputs["Roughness"]
    add = node("Math", -530, -290)
    add.operation = "ADD"
    add.use_clamp = True
    inherit(rough, add.inputs[0])
    connect(
        linear(smudges, variation * strength * 2, -variation * strength, -300),
        add.inputs[1],
    )
    connect(add.outputs[0], rough)
    base = shader.inputs["Base Color"]
    mix = node("MixRGB", -530, 40)
    mix.blend_type = "MULTIPLY"
    mix.inputs[0].default_value = 1.0
    inherit(base, mix.inputs[1])
    connect(
        linear(micro, tint * 2 * strength, 1.0 - tint * strength, 80), mix.inputs[2]
    )
    connect(mix.outputs[0], base)
    normal = shader.inputs["Normal"]
    bump = node("Bump", -520, -720)
    bump.inputs["Strength"].default_value = 0.42 * strength
    bump.inputs["Distance"].default_value = height
    if normal.is_linked:
        connect(normal.links[0].from_socket, bump.inputs["Normal"])
    connect(micro, bump.inputs["Height"])
    connect(bump.outputs["Normal"], normal)
    if kind == "cloth":
        shader.inputs["Sheen Weight"].default_value = 0.35
        shader.inputs["Sheen Roughness"].default_value = 0.62
    elif kind in {"fruit", "wood", "satin", "paper"}:
        shader.inputs["Coat Weight"].default_value = 0.065 if kind != "fruit" else 0.22
        shader.inputs["Coat Roughness"].default_value = (
            0.34 if kind != "fruit" else 0.23
        )
    elif kind == "metal":
        shader.inputs["Anisotropic"].default_value = 0.38


def augment(scene, cfg, recipe, roots, out):
    profile = cfg["profile"]
    finishes = {}
    for mat in list(b.data.materials):
        if not mat.node_tree or not mat.users or mat.name in profile.get("exclude", []):
            continue
        for shader in list(mat.node_tree.nodes):
            if shader.type != "BSDF_PRINCIPLED":
                continue
            kind = finish_type(mat.name, shader, profile)
            finish(mat, shader, kind, profile.get("strength", 1.0))
            finishes[mat.name] = kind
    if not finishes:
        raise ValueError("No compatible materials")
    extras = {}
    if cfg["variant"] == "detail":
        from photo_detail import decorate

        extras = decorate(scene, profile, recipe, roots, out)
    return {"finishes": finishes, "extras": extras}
