"""Bake evaluated Blender meshes to link-local triangles for USD. No dynamics or animation baked in."""

import json
import sys
from collections import defaultdict
from pathlib import Path

import bpy as b
import numpy as np

scene, out = map(Path, sys.argv[sys.argv.index("--") + 1 :])
names = json.loads((scene / "bodies.json").read_text())
s = b.context.scene
s.frame_set(1)
trace = np.load(scene / "initial.npz")
roots = {}
for i, name in enumerate(names[1:], 1):
    ob = s.objects[name]
    assert np.linalg.norm(np.array(ob.matrix_world)[:3, 3] - trace["xpos"][0, i]) < 1e-5
    roots[ob] = i
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from real2sim.backends.blender.bake import bake_albedo

bakes = json.loads((scene.parent / "scene_spec.json").read_text()).get("bakes", {})
bake_albedo(s, out, bakes)
deps = b.context.evaluated_depsgraph_get()
batches = defaultdict(list)
mats = {}
for ob in s.objects:
    if ob.type not in {"MESH", "CURVE", "SURFACE", "FONT"} or ob.hide_render:
        continue
    parent = ob
    while parent.parent:
        parent = parent.parent
    idx = roots.get(parent, 0)
    mat = ob.active_material
    matname = mat.name if mat else "none"
    if matname not in mats:
        bsdf = (
            mat.node_tree.nodes.get("Principled BSDF")
            if mat and mat.node_tree
            else None
        )

        def value(key, default):
            return bsdf.inputs[key].default_value if bsdf else default

        color = tuple(value("Base Color", [0.45] * 3)[:3])
        mats[matname] = [
            color,
            value("Roughness", 0.45),
            value("Metallic", 0.0),
            value("Transmission Weight", 0.0),
            value("IOR", 1.5),
        ]
    o = ob.evaluated_get(deps)
    mesh = o.to_mesh()
    try:
        mesh.calc_loop_triangles()
        if not len(mesh.loop_triangles):
            continue
        face = np.empty(3 * len(mesh.loop_triangles), np.int32)
        mesh.loop_triangles.foreach_get("loops", face)
        vertex = np.empty(len(mesh.loops), np.int32)
        mesh.loops.foreach_get("vertex_index", vertex)
        coord = np.empty((len(mesh.vertices), 3), "f")
        mesh.vertices.foreach_get("co", coord.ravel())
        n = np.empty((len(mesh.loops), 3), "f")
        mesh.corner_normals.foreach_get("vector", n.ravel())
        M = np.asarray(o.matrix_world)
        if idx:
            M = np.linalg.inv(np.asarray(parent.matrix_world)) @ M
        xyz = coord @ M[:3, :3].T + M[:3, 3]
        normal = n[face] @ np.linalg.inv(M[:3, :3])
        normal /= np.maximum(1e-10, np.linalg.norm(normal, axis=1)[:, None])
        ix = vertex[face]
        uv = None
        if matname in bakes:
            layer = mesh.uv_layers.active.data
            coords = np.empty((len(layer), 2), "f")
            layer.foreach_get("uv", coords.ravel())
            uv = coords[face]
        elif matname.startswith("Natural oak") or matname == "Smoked walnut tabletop":
            # Box projection, matching the tabletop's 90-degree rotation and scale.
            local = (coord - coord.min(0)) / np.maximum(np.ptp(coord, axis=0), 1e-7)
            uv = np.stack(
                [-0.84 * local[:, 1], local[:, 0]]
                if matname.startswith("Natural oak")
                else [-1.12 * local[:, 1], 0.91 * local[:, 0]],
                axis=1,
            )
        batches[idx, matname].append((xyz, ix, normal, uv))
    finally:
        o.to_mesh_clear()
arrays = {}
catalog = []
for i, ((idx, mat), items) in enumerate(batches.items()):
    offset = 0
    faces = []
    for v, f, n, uv in items:
        faces.append(f + offset)
        offset += len(v)
    k = str(i)
    arrays[k + "v"] = np.concatenate([t[0] for t in items]).astype("f")
    arrays[k + "i"] = np.concatenate(faces).astype(np.int32)
    arrays[k + "n"] = np.concatenate([t[2] for t in items]).astype("f")
    if items[0][-1] is not None:
        arrays[k + "uv"] = np.concatenate([t[3] for t in items]).astype("f")
    catalog.append([k, names[idx], mat])
np.savez(out / "buffers.npz", **arrays)
lights = []
for ob in s.objects:
    if ob.type == "LIGHT":
        d = ob.data
        lights.append(
            [
                ob.name,
                d.type,
                list(d.color),
                d.energy,
                np.array(ob.matrix_world).tolist(),
                [d.size, d.size_y] if d.type == "AREA" else [d.angle],
            ]
        )
(out / "materials.json").write_text(
    json.dumps(dict(mats=mats, groups=catalog, lights=lights), indent=2)
)
print(
    "EXPORT",
    len(catalog),
    len(mats),
    len(lights),
    sum(len(v) // 3 for k, v in arrays.items() if k.endswith("i")),
)
