# Native world layer. Import only this study's independently authored room.
import json
import math
from math import cos, sin, tau
from pathlib import Path

import bpy as b
import numpy as np
from mathutils import Matrix, Vector

cfg = globals()["room_layout"]
recipe = globals()["recipe"]
R = Path(cfg["project"])
scene = b.context.scene
M = Matrix(cfg["T"])


def paint(name, color, rough=0.4, metal=0.0, image=None, trans=0.0):
    mat = b.data.materials.new(name)
    mat.use_nodes = True
    bs = mat.node_tree.nodes.get("Principled BSDF")
    bs.inputs["Base Color"].default_value = (*color, 1)
    bs.inputs["Roughness"].default_value = rough
    bs.inputs["Metallic"].default_value = metal
    bs.inputs["Transmission Weight"].default_value = trans
    if trans:
        bs.inputs["Alpha"].default_value = 0.44
    if image:
        n = mat.node_tree.nodes.new("ShaderNodeTexImage")
        n.image = b.data.images.load(str(image), check_existing=True)
        mat.node_tree.links.new(n.outputs["Color"], bs.inputs["Base Color"])
    return mat


def new(name, verts, faces, mat, prop=None, uv=None):
    mesh = b.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh.materials.append(mat)
    ob = b.data.objects.new(name, mesh)
    scene.collection.objects.link(ob)
    if prop:
        ob["prop"] = prop
    if uv:
        lay = mesh.uv_layers.new()
        for p, arr in zip(mesh.polygons, uv):
            for loop, t in zip(p.loop_indices, arr):
                lay.data[loop].uv = t
    return ob


def lathe(name, profile, mat, key, label=False, n=80):
    V = []
    F = []
    U = []
    for r, z in profile:
        for j in range(n):
            a = tau * (j / n - 0.5)
            V.append((r * sin(a), -r * cos(a), z))
    for k in range(len(profile) - 1):
        for j in range(n):
            a = k * n + j
            b1 = k * n + (j + 1) % n
            F.append((a, b1, b1 + n, a + n))
            U.append(((j / n, 0), ((j + 1) / n, 0), ((j + 1) / n, 1), (j / n, 1)))
    obj = new(name, V, F, mat, key, U if label else None)
    for p in obj.data.polygons:
        p.use_smooth = True
    return obj


def box(name, pos, dims, mat, key=None, bev=0.001):
    b.ops.mesh.primitive_cube_add(size=1, location=pos)
    o = b.context.object
    o.name = name
    for v in o.data.vertices:
        v.co = Vector(tuple(t * k for t, k in zip(v.co, dims)))
    o.data.materials.append(mat)
    if key:
        o["prop"] = key
    if bev:
        mod = o.modifiers.new("Pressed edge", "BEVEL")
        mod.width = bev
        mod.segments = 4
        mod.harden_normals = True
    return o


src = Path(cfg["source"])
if not src.is_file():
    raise FileNotFoundError(src)
with b.data.libraries.load(str(src), link=False) as (inside, added):
    added.objects = list(inside.objects)
b.context.view_layer.update()


def omit(ob):
    while ob:
        if ob.name.lower().startswith(tuple(cfg["remove"])):
            return True
        ob = ob.parent
    return False


objects = [
    o
    for o in added.objects
    if o
    and not omit(o)
    and not o.hide_render
    and o.type in ("MESH", "CURVE", "SURFACE", "FONT")
]
# Evaluate transform in the original file space before dropping parent Empties.
for o in added.objects:
    if o and o.type not in ("CAMERA", "LIGHT"):
        scene.collection.objects.link(o)
b.context.view_layer.update()
matrices = {o: o.matrix_world.copy() for o in objects}
keep = set(objects)
for o in objects:
    o.parent = None
    o.matrix_world = M @ matrices[o]
    o.hide_viewport = False
    o.hide_set(False)
    o.hide_select = False
    if "prop" in o:
        del o["prop"]
    if o.rigid_body:
        raise RuntimeError(o.name + " unexpected physics")
for o in list(scene.objects):
    if o not in keep:
        b.data.objects.remove(o, do_unlink=True)
b.context.view_layer.update()
# Ceiling and the narrow diagnostic sightline behind the pedestal have no bearing
# on the room study. Leave the unmodified room intact, only open these in the X5 copy.
hidden = []
for o in list(scene.objects):
    v = np.array([tuple(o.matrix_world @ Vector(c)) for c in o.bound_box])
    low, high = v.min(axis=0), v.max(axis=0)
    if cfg["open_sightline"] and (
        low[2] > 2.0
        or (high[1] < -0.88 and low[2] > 0.30)
        or (high[1] < -0.97 and high[2] > 0.92 and high[2] - low[2] > 1.6)
    ):
        hidden.append(o.name)
        b.data.objects.remove(o, do_unlink=True)
print("INSPECTION_OPENINGS", json.dumps(hidden), flush=True)
print("ROOM", src, len(scene.objects), flush=True)
if not scene.objects:
    raise RuntimeError("Missing author geometry")
# RTX 5.1 can assert on curve width interpolation in USD. Tessellate only the robot derivative.
deps = b.context.evaluated_depsgraph_get()
prepared = []
for o in list(scene.objects):
    if o.type == "MESH":
        continue
    m = b.data.meshes.new_from_object(
        o.evaluated_get(deps), preserve_all_data_layers=True, depsgraph=deps
    )
    prepared.append((o, m, o.name, o.matrix_world.copy()))
for o, m, name, transform in prepared:
    b.data.objects.remove(o, do_unlink=True)
    if len(m.polygons) > 0:
        neo = b.data.objects.new(name, m)
        scene.collection.objects.link(neo)
        neo.matrix_world = transform
b.context.view_layer.update()
print("TESSELLATED", len(prepared), "CURVES", flush=True)
# USD PreviewSurface cannot resolve procedural mix nodes. Connect the actual
# colour image if present, otherwise retain a diffuse constant from the author.
for mat in b.data.materials:
    if not mat.node_tree:
        continue
    for node in list(mat.node_tree.nodes):
        if node.type != "BSDF_PRINCIPLED":
            continue
        c = node.inputs["Base Color"]
        if c.is_linked and c.links[0].from_node.type != "TEX_IMAGE":

            def images(socket, seen):
                for lk in socket.links:
                    t = lk.from_node
                    if t in seen:
                        continue
                    seen.add(t)
                    if (
                        t.type == "TEX_IMAGE"
                        and t.image
                        and t.image.colorspace_settings.name == "sRGB"
                    ):
                        yield t
                    else:
                        for s in t.inputs:
                            yield from images(s, seen)

            candidates = list(images(c, set()))
            if candidates:
                mat.node_tree.links.new(candidates[0].outputs["Color"], c)
        if (
            node.inputs["Transmission Weight"].default_value > 0.5
            and not node.inputs["Alpha"].is_linked
        ):
            node.inputs["Alpha"].default_value = 0.43
        # Thin fabric commonly mixes diffuse and translucent BSDFs in Cycles.
        # Reproduce partial transmission with PreviewSurface coverage.
        for mix in list(mat.node_tree.nodes):
            if mix.type != "MIX_SHADER" or mix.inputs[0].is_linked:
                continue
            branches = [
                port.links[0].from_node if port.is_linked else None
                for port in list(mix.inputs)[1:]
            ]
            if node not in branches or not any(
                x and x.type == "BSDF_TRANSLUCENT" for x in branches
            ):
                continue
            fraction = mix.inputs[0].default_value
            if branches[0] != node:
                fraction = 1 - fraction
            for edge in list(mix.outputs[0].links):
                if edge.to_node.type == "OUTPUT_MATERIAL":
                    node.inputs["Alpha"].default_value = 1 - 0.82 * fraction
                    node.inputs["Transmission Weight"].default_value = fraction
                    mat.node_tree.links.new(node.outputs[0], edge.to_socket)

# Preserve authored colour corrections that USD PreviewSurface cannot express.
# Only an explicitly selected material can have a new map. Never modify the
# original image or change the UV of another surface sharing its mesh.
for name, settings in cfg.get("surfaces", {}).items():
    mat = b.data.materials[name]
    if "uv" in settings:
        x, y, w, h = settings["uv"]
        for ob in scene.objects:
            if ob.type != "MESH" or mat.name not in ob.data.materials:
                continue
            if ob.data.users > 1:
                ob.data = ob.data.copy()
            uv = ob.data.uv_layers.active.data
            for poly in ob.data.polygons:
                if ob.data.materials[poly.material_index] != mat:
                    continue
                for i in poly.loop_indices:
                    u, v = uv[i].uv
                    uv[i].uv = (x + w * u, y + h * v)
    if "diffuse_gain" in settings or "contrast" in settings:
        shader = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        tex = shader.inputs["Base Color"].links[0].from_node
        source = tex.image
        pixels = np.empty(len(source.pixels), dtype=np.float32)
        source.pixels.foreach_get(pixels)
        rgb = pixels.reshape((-1, 4))[:, :3]
        mean = rgb.mean(axis=0, dtype=np.float64)
        rgb[:] = np.clip(
            (mean + (rgb - mean) * settings.get("contrast", [1] * 3))
            * settings.get("diffuse_gain", [1] * 3),
            0,
            1,
        )
        duplicate = b.data.images.new(
            "Preview_" + source.name,
            width=source.size[0],
            height=source.size[1],
            alpha=False,
        )
        duplicate.pixels.foreach_set(pixels)
        duplicate.update()
        duplicate.pack()
        tex.image = duplicate
brass = paint("Brass edge", (0.53, 0.34, 0.135), 0.27, 0.86)
tin = paint("Tinplate", (0.54, 0.53, 0.49), 0.225, 0.91)
dark = paint("Blue black", (0.022, 0.028, 0.027), 0.28, 0.3)
white = paint("Folded paper", (0.84, 0.78, 0.66), 0.6)
crystal = paint("Flint", (0.92, 0.97, 0.96), 0.08, 0, None, 0.92)
for key, d in recipe["objects"].items():
    w, dep, h = d["size_m"]
    r = w / 2
    H = h / 2
    base = paint("Colour " + key, d["color"], 0.36, 0.09)
    lab = paint(
        "Ink on laid stock " + key,
        (0.94, 0.89, 0.8),
        0.55,
        0,
        R / "print" / (key + ".png"),
    )
    if d["kind"] == "box":
        box(
            "Board " + key,
            (0, 0, 0),
            (w - 0.0003, dep - 0.0004, h - 0.0005),
            base,
            key,
            0.0008,
        )
        # Printed tuck top. Reuse the matching panel artwork inside the stock rim.
        x, y, z = w * 0.425, dep * 0.36, H - 0.000015
        new(
            key + " top print",
            [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)],
            [(0, 1, 2, 3)],
            lab,
            key,
            [[(0.045, 0.233), (0.955, 0.233), (0.955, 0.842), (0.045, 0.842)]],
        )
        for side in (-1, 1):
            x = w / 2 - 0.00062
            y = dep / 2
            z = H - 0.00064
            verts = [
                (-x * side, side * y, -z),
                (x * side, side * y, -z),
                (x * side, side * y, z),
                (-x * side, side * y, z),
            ]
            new(
                key + " face",
                verts,
                [(3, 2, 1, 0)],
                lab,
                key,
                [[(1, 0), (0, 0), (0, 1), (1, 1)]],
            )
            box(
                key + " dust flap",
                (0, 0, side * (H - 0.00020)),
                (w - 0.0011, dep - 0.0012, 0.00034),
                base,
                key,
                0.00014,
            )
            box(
                key + " tucked seam",
                (0, 0.38 * dep, side * (H - 0.00007)),
                (w - 0.0013, 0.00044, 0.00014),
                white,
                key,
                0.000052,
            )
    else:
        jar = key in ("basil", "nutmeg", "wax")
        lt = 0.0108 if jar else 0.0062
        limit = H - lt
        cap = (
            brass
            if key in ("nutmeg", "tea", "espresso", "wax")
            else dark
            if key in ("basil", "pencil")
            else tin
        )
        shell = crystal if jar else base
        lathe(
            key + " body",
            [
                (0, -H),
                (r - 0.003, -H),
                (r - 0.001, -H + 0.0006),
                (r - 0.00055, -H + 0.0025),
                (r - 0.00055, limit - 0.006),
                (r - 0.001, limit - 0.003),
                (r - 0.003, limit - 0.001),
                (r - 0.003, limit + 0.0004),
                (0, limit + 0.0004),
            ],
            shell,
            key,
        )
        if jar:
            fill = paint(
                key + " filling",
                {
                    "wax": (0.85, 0.74, 0.55),
                    "basil": (0.082, 0.116, 0.028),
                    "nutmeg": (0.28, 0.113, 0.028),
                }[key],
                0.74,
            )
            lathe(
                key + " actual contents",
                [
                    (0, -H + 0.0028),
                    (r - 0.002, -H + 0.0028),
                    (r - 0.002, limit - 0.007),
                    (r - 0.004, limit - 0.0055),
                    (0.0001, limit - 0.0055),
                ],
                fill,
                key,
            )
        lathe(
            key + " paper sleeve",
            [
                (r - 0.00029, -H + (0.009 if jar else 0.004)),
                (r - 0.00029, limit - (0.009 if jar else 0.003)),
            ],
            lab,
            key,
            True,
        )
        lathe(
            key + " rolled rim",
            [
                (r - 0.0006, -H + 0.0006),
                (r - 0.00016, -H + 0.0011),
                (r - 0.00006, -H + 0.0016),
                (r - 0.00033, -H + 0.0023),
                (r - 0.0006, -H + 0.0026),
            ],
            shell if jar else tin,
            key,
        )
        lathe(
            key + " lid",
            [
                (0, limit),
                (r - 0.001, limit),
                (r - 0.0001, limit + 0.00065),
                (r, limit + 0.0013),
                (r - 0.0003, limit + 0.0018),
                (r - 0.0003, H - 0.0009),
                (r - 0.0011, H),
                (r - 0.0024, H),
                (r - 0.0032, H - 0.00061),
                (0.0002, H - 0.00061),
            ],
            cap,
            key,
        )
        lathe(
            key + " stamp",
            [
                (r * 0.72, H - 0.00056),
                (r * 0.71, H - 0.00031),
                (r * 0.70, H - 0.00028),
                (r * 0.69, H - 0.00056),
            ],
            base,
            key,
        )
        if jar and key != "wax":
            for q in range(5):
                a = q * 2.4
                dr = 0.002 * math.sqrt(q)
                b.ops.mesh.primitive_cylinder_add(
                    vertices=18,
                    radius=0.00125,
                    depth=0.0004,
                    location=(dr * sin(a), dr * cos(a), H - 0.00048),
                )
                o = b.context.object
                o.name = "Lid punch"
                o["prop"] = key
                o.data.materials.append(dark)
