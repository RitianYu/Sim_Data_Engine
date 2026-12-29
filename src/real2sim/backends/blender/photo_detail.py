"""Contact-dependent surface details, expressed in metres. No physics edits."""

from math import cos, pi, sin
from random import Random

import bpy as b
from mathutils import Vector


def material(name, rgb, rough, transmission=0.0, metal=0.0):
    mat = b.data.materials.new(name)
    mat.use_nodes = True
    sh = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    sh.inputs["Base Color"].default_value = (*rgb, 1.0)
    sh.inputs["Roughness"].default_value = rough
    sh.inputs["Metallic"].default_value = metal
    if transmission:
        sh.inputs["Transmission Weight"].default_value = transmission
        sh.inputs["IOR"].default_value = 1.333
    return mat


def mesh(scene, name, verts, faces, mat):
    data = b.data.meshes.new(name)
    data.from_pydata(verts, [], faces)
    data.materials.append(mat)
    data.update()
    obj = b.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return obj


def patches(scene, trees, center, obj, size, style, rng):
    """Intersect only the specified asset. Vary bead radii and yarn ends per site."""
    from mathutils.bvhtree import BVHTree

    verts, faces = [], []
    for ob in trees[obj]:
        if ob.type != "MESH":
            continue
        evaluated = ob.evaluated_get(b.context.evaluated_depsgraph_get())
        data = evaluated.data
        start = len(verts)
        verts.extend(evaluated.matrix_world @ v.co for v in data.vertices)
        faces.extend(tuple(i + start for i in p.vertices) for p in data.polygons)
    if not faces:
        raise ValueError("No surface for " + obj)
    tree = BVHTree.FromPolygons(verts, faces)
    verts, faces = [], []
    fiber = style == "fiber"
    amount = {"fiber": 2600, "dew": 280, "dust": 180, "pore": 360}[style]
    hits = 0
    for _ in range(amount):
        az = rng.uniform(0, 2 * pi)
        aim = center + Vector(tuple(rng.uniform(-0.44, 0.44) * s for s in size))
        direction = Vector((cos(az), sin(az), rng.uniform(-0.25, 0.45)))
        if style in ("dust",) or rng.random() < 0.33:
            direction = Vector((0, 0, 1))
        co, normal, _, _ = tree.ray_cast(aim + direction, -direction, 1.16)
        if co is None:
            continue
        if normal.dot(direction) < 0:
            normal.negate()
        u = normal.orthogonal().normalized()
        v = normal.cross(u)
        start = len(verts)
        hits += 1
        if fiber:
            tangent = u * cos(az) + v * sin(az)
            width = normal.cross(tangent) * 0.000026
            length = rng.uniform(0.00045, 0.0026)
            for j in range(4):
                t = j / 3.0
                point = (
                    co
                    + tangent * length * t
                    + normal * (0.000035 + length * t * t * 0.26)
                )
                for sign in (-1, 1):
                    verts.append(point + sign * (1 - 0.86 * t) * width)
                if j:
                    i = start + j * 2
                    faces.append((i - 2, i - 1, i + 1, i))
        else:
            radius = {"dew": 0.00116, "dust": 0.00057, "pore": 0.00032}[style] * (
                0.14 + 0.86 * rng.random() ** 3
            )
            h = radius * (0.68 if style == "dew" else 0.3)
            for j in range(3):
                for i in range(8):
                    a = i * pi / 4
                    radial = (u * cos(a) + v * sin(a)) * (radius * cos(j * 0.58))
                    verts.append(co + radial + normal * (h * sin(j * 0.58) - 0.000009))
                    if j:
                        t = start + j * 8 + i
                        q = start + j * 8 + (i + 1) % 8
                        faces.append((t - 8, q - 8, q, t))
            faces.append(tuple(range(start + 16, start + 24)))
    if hits == 0:
        raise ValueError("All rays missed " + obj)
    color, rough, trans, metal = {
        "fiber": ((0.38, 0.28, 0.18), 0.91, 0.0, 0.0),
        "dew": ((0.86, 0.96, 1.0), 0.064, 0.94, 0.0),
        "pore": ((0.22, 0.105, 0.031), 0.71, 0.0, 0.0),
        "dust": ((0.125, 0.048, 0.009), 0.73, 0.0, 0.0),
    }[style]
    result = mesh(
        scene,
        style + "_" + obj,
        verts,
        faces,
        material(style, color, rough, trans, metal),
    )
    if style == "dew":
        for face in result.data.polygons:
            face.use_smooth = True
    return result, hits


def paper(scene, card, image):
    x, y, z, angle, w, h = card["pose"]
    mat = material("Uncoated stock", (0.82, 0.8, 0.77), 0.78)
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    t = tree.nodes.new("ShaderNodeTexImage")
    t.image = b.data.images.load(str(image))
    t.image.pack()
    tree.links.new(t.outputs[0], shader.inputs["Base Color"])
    verts, faces, uv = [], [], []
    for j in range(49):
        v = j / 48.0
        for i in range(13):
            u = i / 12.0
            a, d = w * (u - 0.5), h * (v - 0.5)
            curl = (
                0.0002
                + 0.00011 * sin(d * 187 + u * 2)
                + 0.004 * v**14
                + 0.00145 * (1 - v) ** 9
            )
            verts.append(
                (
                    x + a * cos(angle) - d * sin(angle),
                    y + a * sin(angle) + d * cos(angle),
                    z + curl,
                )
            )
            uv.append((u, v))
            if i and j:
                k = len(verts) - 1
                faces.append((k - 14, k - 13, k, k - 1))
    obj = mesh(scene, "Slip", verts, faces, mat)
    layer = obj.data.uv_layers.new()
    for loop in obj.data.loops:
        layer.data[loop.index].uv = uv[loop.vertex_index]
    return obj


def shade(scene, center, style, side, rng):
    # An off-camera frame intercepts daylight. Keep it out of the robot stage.
    verts, faces = [], []
    axis = Vector((1.56 * side, -0.55, 1.17)).normalized()
    u = Vector((-axis.y, axis.x, 0.0)).normalized()
    v = axis.cross(u)

    def slat(a, d, w, h, angle=0):
        start = len(verts)
        for i, j in [(-1, -1), (1, -1), (1, 1), (-1, 1)]:
            verts.append(
                center
                + axis * 0.75
                + u * (a + i * w * cos(angle) - j * h * sin(angle))
                + v * (d + i * w * sin(angle) + j * h * cos(angle))
            )
        faces.append((start, start + 1, start + 2, start + 3))

    if style == "leaves":
        for _ in range(190):
            a, d = rng.uniform(-0.55, 0.55), rng.uniform(-0.5, 0.5)
            if abs(a + 0.42 * d) > 0.085:
                slat(a, d, rng.uniform(0.011, 0.056), 0.012, rng.random() * pi)
    elif style == "blinds":
        for i in range(-6, 7):
            slat(0.0, i * 0.092 + 0.02, 0.85, 0.018, 0.13)
    elif style == "sash":
        slat(-0.26, 0, 0.041, 0.84)
        slat(0.28, 0, 0.046, 0.84)
        slat(0, -0.125, 0.84, 0.026)
    else:
        raise ValueError("Unknown daylight mask")
    frame = mesh(
        scene,
        "Daylight mask",
        verts,
        faces,
        material("Frame", (0.018, 0.017, 0.016), 0.8),
    )
    frame.visible_camera = frame.visible_glossy = frame.visible_transmission = False
    frame.visible_diffuse = False


def decorate(scene, profile, recipe, roots, out):
    rng = Random(profile.get("seed", 41))
    trees = {k: [ob for ob in scene.objects if ob.get("prop") == k] for k in roots}
    parts, counts = {}, {}
    for key, style in profile.get("micro", {}).items():
        root = roots[key]
        ob, n = patches(
            scene,
            trees,
            root.matrix_world.translation.copy(),
            key,
            recipe["objects"][key]["size_m"],
            style,
            rng,
        )
        parts[key], counts[key] = [ob], n
    for i, card in enumerate(profile.get("print", [])):
        ob = paper(scene, card, out / f"print{i}.png")
        parts.setdefault("environment", []).append(ob)
        counts["environment"] = i + 1
    b.context.view_layer.update()
    for i, card in enumerate(
        profile.get("labels", []), start=len(profile.get("print", []))
    ):
        key = card["target"]
        ob = label(scene, roots[key], trees[key], card, i, out)
        parts.setdefault(key, []).append(ob)
        counts[key] = counts.get(key, 0) + 1
    for key in profile.get("seal", []):
        parts.setdefault(key, []).append(seal(scene, trees[key], rng))
        counts[key] = counts.get(key, 0) + 1
    if profile.get("rings") or profile.get("scuffs"):
        parts.setdefault("environment", []).append(traces(scene, profile, rng))
        counts["environment"] = counts.get("environment", 0) + 1
    # Export additions in the destination body's frame, then reattach in Blender.
    for key, group in parts.items():
        b.ops.object.select_all(action="DESELECT")
        for ob in group:
            ob.select_set(True)
            if key in roots:
                ob.data.transform(roots[key].matrix_world.inverted())
        path = out / ("finish_" + key + ".usdc")
        result = b.ops.wm.usd_export(
            filepath=str(path),
            root_prim_path="/Finish",
            selected_objects_only=True,
            relative_paths=True,
            export_textures_mode="NEW",
            triangulate_meshes=True,
            generate_materialx_network=False,
        )
        if "FINISHED" not in result:
            raise RuntimeError("Cannot export visual finish " + key)
        if key in roots:
            for ob in group:
                ob.parent = roots[key]
                ob["prop"] = key
    if profile.get("shade"):
        center = sum(
            (ob.matrix_world.translation for ob in roots.values()), Vector()
        ) / len(roots)
        shade(scene, center, profile["shade"], profile.get("side", -1), rng)
    b.context.view_layer.update()
    return counts


def label(scene, root, objects, card, index, out):
    """Project a rectangular sticker along radial rays onto a tapered container."""
    from mathutils.bvhtree import BVHTree

    verts, faces = [], []
    inv = root.matrix_world.inverted()
    graph = b.context.evaluated_depsgraph_get()
    for ob in objects:
        if ob.type != "MESH":
            continue
        source = ob.evaluated_get(graph)
        start = len(verts)
        xf = inv @ source.matrix_world
        verts.extend(xf @ v.co for v in source.data.vertices)
        faces.extend(tuple(i + start for i in p.vertices) for p in source.data.polygons)
    tree = BVHTree.FromPolygons(verts, faces)
    radius = max(v.xy.length for v in verts)
    obj = paper(scene, dict(pose=[0, 0, 0, 0, 1, 1]), out / f"print{index}.png")
    for v in obj.data.vertices:
        u, d, _ = v.co
        angle = card["angle"] + u * card["width"] / radius
        direction = Vector((sin(angle), -cos(angle), 0))
        offset = Vector((0, 0, card["z"] + d * card["height"] + 0.0004 * u))
        hit, _, _, _ = tree.ray_cast(
            offset + direction * (radius + 0.003), -direction, radius + 0.003
        )
        if hit is None:
            raise ValueError("Sticker outside surface " + card["target"])
        v.co = root.matrix_world @ (hit + direction * 0.00014)
    obj.data.update()
    return obj


def seal(scene, objects, rng):
    """A pressed foil lip along the measured seal outline, with a short pull tab."""
    ob = max(objects, key=lambda o: o.matrix_world.translation.z + o.dimensions.z * 0.5)
    corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
    location = sum(corners, Vector()) / 8
    location.z = max(c.z for c in corners)
    r = min(ob.dimensions.x, ob.dimensions.y) * 0.5
    if not 0.015 < r < 0.075:
        raise ValueError("Expected a horizontal foil seal")
    phase = rng.uniform(-2.6, -0.6)
    verts, faces = [], []
    for j in range(240):
        a = j * pi / 120
        ridge = 0.00014 * sin(95 * a) + rng.uniform(-0.00011, 0.00011)
        tab = max(0.0, (cos(a - phase) - 0.98) / 0.02) ** 0.42
        for i, (radius, dz) in enumerate(
            [
                (r - 0.0014, 0.00009),
                (r, 0.00019),
                (r + 0.0006 + 0.006 * tab, -0.00046 + 0.0014 * tab),
            ]
        ):
            verts.append(
                location + Vector((radius * cos(a), radius * sin(a), dz + i * ridge))
            )
            if i:
                k = j * 3 + i
                f = (k + 3) % 720
                faces.append((k - 1, k, f, f - 1))
    return mesh(
        scene,
        "Crimped foil",
        verts,
        faces,
        material("Crimp", (0.54, 0.55, 0.52), 0.37, metal=0.8),
    )


def traces(scene, profile, rng):
    verts, faces = [], []

    def strip(p0, p1, width):
        i = len(verts)
        v = (p1 - p0).cross(Vector((0, 0, 1))).normalized() * width
        verts.extend((p0 - v, p1 - v, p1 + v, p0 + v))
        faces.append((i, i + 1, i + 2, i + 3))

    for x, y, z, r in profile.get("rings", []):
        for i in range(280):
            a = rng.uniform(0, pi * 2)
            if 0.4 < a < 1.2 or 2.7 < a < 3.3:
                continue
            offset = r + rng.uniform(-0.0018, 0.0018)
            here = Vector((x + offset * cos(a), y + offset * sin(a), z + 0.000058))
            strip(
                here,
                here + Vector((-sin(a), cos(a), 0)) * rng.uniform(0.0002, 0.0028),
                rng.uniform(0.00006, 0.00038),
            )
    for x, y, z, w, h in profile.get("scuffs", []):
        for i in range(340):
            a = rng.gauss(0.15, 0.39)
            here = Vector((x + rng.uniform(-w, w), y + rng.uniform(-h, h), z + 0.00005))
            strip(
                here,
                here + Vector((cos(a), sin(a), 0)) * rng.uniform(0.0005, 0.011),
                rng.uniform(0.000016, 0.000048),
            )
    mat = material("Wear", (0.19, 0.121, 0.06), 0.55)
    return mesh(scene, "Use marks", verts, faces, mat)
