"""Minimal world for smoke testing only. Build the final room to fit the brief."""

import bpy


def cuboid(name, loc, size, color):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc)
    obj = bpy.context.object
    obj.name = name
    obj.dimensions = size
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    obj.data.materials.append(mat)


cuboid("Floor", (0, 0, -0.03), (7, 7, 0.06), (0.35, 0.21, 0.08))
cuboid("Wall", (0, 1.7, 1.45), (7, 0.08, 3.0), (0.34, 0.38, 0.32))
for i in range(3):
    cuboid("Shelf", (0, 1.51, 0.9 + i * 0.45), (2.4, 0.3, 0.045), (0.65, 0.42, 0.18))
