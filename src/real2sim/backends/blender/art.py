"""Blender asset primitives. Geometry in metres. Build from inside Blender only."""

import random
from math import cos, pi, sin

import bpy as b
from mathutils import Vector


b.ops.wm.read_factory_settings(use_empty=True)
S = b.context.scene
S.unit_settings.system = "METRIC"
random.seed(402)


def rgba(h):
    if not isinstance(h, str):
        return (*h, 1)
    return (*[(int(h[i : i + 2], 16) / 255.0) ** 2.2 for i in (0, 2, 4)], 1.0)


def mat(name, color, rough=0.48, metal=0, **kwargs):
    m = b.data.materials.new(name)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    m.diffuse_color = rgba(color)
    for k, v in {
        "Base Color": rgba(color),
        "Roughness": rough,
        "Metallic": metal,
        **kwargs,
    }.items():
        p.inputs[k].default_value = v
    return m


def noise(m, lo, hi, scale=12, amount=0.0002, detail=4):
    n = m.node_tree.nodes
    wire = m.node_tree.links.new
    nc = n.new("ShaderNodeTexNoise")
    nc.inputs["Scale"].default_value = scale
    nc.inputs["Detail"].default_value = detail
    ramp = n.new("ShaderNodeValToRGB")
    a, c = ramp.color_ramp.elements
    a.position = 0.29
    c.position = 0.7
    a.color = rgba(lo)
    c.color = rgba(hi)
    p = n.get("Principled BSDF")
    wire(nc.outputs[0], ramp.inputs[0])
    wire(ramp.outputs[0], p.inputs["Base Color"])
    if amount:
        fine = n.new("ShaderNodeTexNoise")
        fine.inputs["Scale"].default_value = 125
        bump = n.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.22
        bump.inputs["Distance"].default_value = amount
        wire(fine.outputs[0], bump.inputs["Height"])
        wire(bump.outputs[0], p.inputs["Normal"])
    return m


def empty(name, xyz):
    ob = b.data.objects.new(name, None)
    S.collection.objects.link(ob)
    ob.location = xyz
    ob.empty_display_size = 0.016
    return ob


def finish(o, name, m, par=None, smooth=True):
    o.name = name
    if m:
        o.data.materials.append(m)
    if par:
        o.parent = par
    if smooth and o.type == "MESH":
        o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
    return o


def mesh(name, verts, faces, m, par=None):
    d = b.data.meshes.new(name)
    d.from_pydata(verts, [], faces)
    d.update()
    ob = b.data.objects.new(name, d)
    S.collection.objects.link(ob)
    return finish(ob, name, m, par)


def rings(name, vs, n, m, par=None, closed=False, caps=True):
    fs = []
    N = len(vs) // n
    for i in range(N if closed else N - 1):
        for j in range(n):
            u = (j + 1) % n
            q = (i + 1) % N
            fs.append((i * n + j, i * n + u, q * n + u, q * n + j))
    if not closed and caps:
        fs.extend([tuple(reversed(range(n))), tuple(range((N - 1) * n, N * n))])
    return mesh(name, vs, fs, m, par)


def lathe(name, profile, m, par=None, n=80, pos=(0, 0, 0), *, caps=True):
    vs = [
        (
            max(r, 0.00006) * cos(2 * pi * j / n),
            max(r, 0.00006) * sin(2 * pi * j / n),
            z,
        )
        for r, z in profile
        for j in range(n)
    ]
    obj = rings(name, vs, n, m, par, caps=caps)
    obj.location = pos
    return obj


def smooth_bevel(o, size):
    if size:
        a = o.modifiers.new("Edge radius", "BEVEL")
        a.width = size
        a.segments = 4
        a.harden_normals = True
        o.modifiers.new("Face normals", "WEIGHTED_NORMAL")
    return o


def box(name, p, dim, m, edge=0, par=None, rz=0):
    x, y, z = [d / 2 for d in dim]
    vs = [
        (i * x, j * y, k * z)
        for k in [-1, 1]
        for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    ]
    o = rings(name, vs, 4, m, par)
    o.location = p
    o.rotation_euler.z = rz
    for f in o.data.polygons:
        f.use_smooth = False
    return smooth_bevel(o, edge)


def ball(name, p, r, m, par=None, seg=32):
    b.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=seg // 2, location=p)
    o = finish(b.context.object, name, m, par)
    o.scale = (r, r, r) if isinstance(r, (int, float)) else r
    return o


def tube(name, coords, r, m, par=None, steps=3, smooth=True):
    c = b.data.curves.new(name, "CURVE")
    c.dimensions = "3D"
    c.resolution_u = 10
    c.bevel_depth = r
    c.bevel_resolution = steps
    c.use_fill_caps = True
    sp = c.splines.new("BEZIER" if smooth else "POLY")
    points = sp.bezier_points if smooth else sp.points
    points.add(len(coords) - 1)
    for p, v in zip(points, coords):
        p.co = v if smooth else (*v, 1)
        if smooth:
            p.handle_left_type = p.handle_right_type = "AUTO"
    o = b.data.objects.new(name, c)
    S.collection.objects.link(o)
    return finish(o, name, m, par)


def leaf(name, par, p, v, w, drop, m):
    forward = Vector(v)
    side = Vector((-v[1], v[0], 0)).normalized()
    verts = []
    faces = []
    for j in range(11):
        t = j / 10
        for i in range(5):
            f = i / 2 - 1
            a = Vector(p) + t * forward + side * (w * f * sin(pi * t) ** 0.78)
            a.z += drop * sin(t * pi) - w * 0.25 * f * f * sin(pi * t)
            verts.append(a)
            if i * j:
                n = j * 5 + i
                faces.append((n - 6, n - 5, n, n - 1))
    return mesh(name, verts, faces, m, par)


def camera(name, p, aim, focal):
    b.ops.object.camera_add(location=p)
    cam = b.context.object
    cam.name = name
    cam.data.lens = focal
    cam.data.clip_start = 0.01
    cam.data.clip_end = 50.0
    cam.rotation_euler = (
        (Vector(aim) - cam.location).to_track_quat("-Z", "Y").to_euler()
    )
    return cam
