"""Low-resolution primary ray test. Counts are geometric samples, not segmentation labels."""

from collections import Counter
import json

import numpy as np
from mathutils import Matrix, Vector, Quaternion
from mathutils.bvhtree import BVHTree


def geometry(scene):
    groups = json.loads((scene / "materials.json").read_text())["groups"]
    names = json.loads((scene / "bodies.json").read_text())
    transforms = {}
    with np.load(scene / "initial.npz") as initial:
        for idx, name in enumerate(names):
            transforms[name] = Matrix.LocRotScale(
                Vector(initial["xpos"][0, idx]),
                Quaternion(initial["xquat"][0, idx]),
                None,
            )
    verts, faces, ids = [], [], []
    with np.load(scene / "buffers.npz") as arrays:
        for key, name, _ in groups:
            local = arrays[key + "v"]
            mat = np.array(transforms[name])
            triangles = arrays[key + "i"].reshape(-1, 3) + len(verts)
            verts.extend((local @ mat[:3, :3].T + mat[:3, 3]).tolist())
            faces.extend(triangles.tolist())
            ids.extend([name] * len(triangles))
    return BVHTree.FromPolygons(verts, faces, all_triangles=True), ids


def samples(scene, camera, geometry, width=160):
    tree, ids = geometry
    height = round(width * scene.render.resolution_y / scene.render.resolution_x)
    matrix = camera.matrix_world
    origin = matrix.translation
    frame = camera.data.view_frame(scene=scene)
    left = min(p.x for p in frame)
    bottom = min(p.y for p in frame)
    dx = (max(p.x for p in frame) - left) / width
    dy = (max(p.y for p in frame) - bottom) / height
    rot = matrix.to_3x3()
    count = Counter()
    for i in range(width):
        for j in range(height):
            ray = rot @ Vector(
                (left + (i + 0.5) * dx, bottom + (j + 0.5) * dy, frame[0].z)
            )
            ray.normalize()
            index = tree.ray_cast(
                origin + ray * camera.data.clip_start, ray, camera.data.clip_end
            )[2]
            if index is not None:
                count[ids[index]] += 1
    return dict(grid=[width, height], first_hits=dict(count))
