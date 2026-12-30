"""Measure an authored room in Blender with calibrated rays. No dataset assets are loaded."""

from pathlib import Path

import bpy
from mathutils import Matrix


def open_room(model, meta):
    bpy.ops.wm.open_mainfile(filepath=str(model), use_scripts=False, load_ui=False)
    scene = bpy.context.scene
    if abs(scene.unit_settings.scale_length - 1) > 1e-6:
        raise ValueError("Provide a room in metres")
    keys = {f["key"] for f in meta["frames"]}
    for img in bpy.data.images:
        names = [img.name, img.filepath]
        if any(
            Path(n).stem in keys
            or (meta["id"].isdigit() and meta["id"] + "_" in n)
            or "/rgb/" in n
            or "/depth/" in n
            for n in names
        ):
            raise ValueError("Source photo or depth map used as an asset")
        if (
            img.source == "FILE"
            and not img.packed_file
            and not Path(bpy.path.abspath(img.filepath)).is_file()
        ):
            raise ValueError("Missing texture " + img.name)
    for ob in scene.objects:
        if ob.name.startswith(("Measured surroundings ", "ARKitScenes ")) or (
            ob.type == "MESH"
            and ob.data.name in ("Captured surfaces", "Trimmed ARKit surroundings")
        ):
            raise ValueError("Rebuild the room without the scan")
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.use_border = False
    scene.render.resolution_percentage = 100
    return scene


def set_camera(scene, cam, r):
    data = cam.data
    scene.camera = cam
    data.sensor_fit = "HORIZONTAL"
    data.sensor_width = 36
    data.clip_start = 0.012
    data.clip_end = 150
    data.dof.use_dof = False
    w, h = r["size"]
    fx, fy, cx, cy = r["intrinsics"]
    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.pixel_aspect_x = max(1, fy / fx)
    scene.render.pixel_aspect_y = max(1, fx / fy)
    data.lens = 36 * fx / w
    data.shift_x = (w * 0.5 - cx) / w
    data.shift_y = (cy - h * 0.5) * fx / (w * fy)
    cam.matrix_world = Matrix(r["c2w_blender"])
    bpy.context.view_layer.update()
