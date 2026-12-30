"""Measure an authored room in Blender with calibrated rays. No dataset assets are loaded."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from room_camera import open_room, set_camera

model, folder = map(Path, sys.argv[sys.argv.index("--") + 1 :])
meta = json.loads((folder / "cameras.json").read_text())
scene = open_room(model, meta)
deps = bpy.context.evaluated_depsgraph_get()
vertices = []
faces = []
count = 0
items = 0
n_triangles = 0
needs_bvh = any(v["measure_depth"] for v in meta["frames"])
for inst in deps.object_instances:
    ob = inst.object
    if (
        ob.type not in ("MESH", "FONT", "CURVE", "SURFACE")
        or ob.hide_render
        or not ob.visible_camera
    ):
        continue
    m = ob.to_mesh()
    if m is None:
        continue
    try:
        m.calc_loop_triangles()
        if not len(m.loop_triangles):
            continue
        items += 1
        n_triangles += len(m.loop_triangles)
        if not needs_bvh:
            continue
        a = np.empty((len(m.vertices), 3), dtype=np.float32)
        b = np.empty((len(m.loop_triangles), 3), dtype=np.int32)
        m.vertices.foreach_get("co", a.ravel())
        m.loop_triangles.foreach_get("vertices", b.ravel())
        trans = np.array(inst.matrix_world, dtype=np.float32)
        vertices.append(a @ trans[:3, :3].T + trans[:3, 3])
        faces.append(b + count)
        count += len(a)
    finally:
        ob.to_mesh_clear()
if not items:
    raise ValueError("Empty model")
mesh = (
    BVHTree.FromPolygons(np.vstack(vertices), np.vstack(faces), all_triangles=True)
    if needs_bvh
    else None
)
audit = {
    "objects": items,
    "triangles": n_triangles,
    "images": [i.name for i in bpy.data.images if i.source == "FILE"],
    "cameras": {},
}
del vertices, faces
data = bpy.data.cameras.new("Metric verification")
cam = bpy.data.objects.new("Metric verification", data)
scene.collection.objects.link(cam)
for i, r in enumerate(meta["frames"]):
    set_camera(scene, cam, r)
    w, h = r["size"]
    fx, fy, cx, cy = r["intrinsics"]
    M = cam.matrix_world.copy()
    R = M.to_3x3()
    eye = M.translation
    axis = R @ Vector((0, 0, -1))
    z = np.zeros((len(range(6, h, 12)), len(range(6, w, 12))), np.float32)
    errors = []
    stride = 12 if r["measure_depth"] else 240
    for a, y in enumerate(range(6, h, stride)):
        for b, x in enumerate(range(6, w, stride)):
            d = Vector(((x - cx) / fx, (cy - y) / fy, -1))
            if stride == 240 or (a % 20 == 0 and b % 20 == 0):
                p = world_to_camera_view(scene, cam, M @ d)
                errors.append(float(np.hypot(p.x * w - x, (1 - p.y) * h - y)))
            if not r["measure_depth"]:
                continue
            hit = mesh.ray_cast(eye, R @ d)[0]
            if hit is not None:
                z[a, b] = (hit - eye).dot(axis)
    if r["measure_depth"]:
        np.save(folder / (str(i) + ".npy"), z)
    audit["cameras"][r["key"]] = {"max_error_px": max(errors), "samples": len(errors)}
(folder / "audit.json").write_text(json.dumps(audit, indent=2))
