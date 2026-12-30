"""Render a frozen author file in Cycles, without passing any reference pixels."""

import json
import os
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from room_camera import open_room, set_camera

model, out = map(Path, sys.argv[sys.argv.index("--") + 1 :])
plan = json.loads((out / "plan.json").read_text())
scene = open_room(model, plan)
scene.render.engine = "CYCLES"
scene.render.film_transparent = False
cy = scene.cycles
# Adapted Cycles settings from the submission identified in third_party/vtt.
cy.samples = plan["samples"]
cy.time_limit = 0
cy.use_adaptive_sampling = True
cy.adaptive_threshold = 0.0115
cy.adaptive_min_samples = min(cy.samples, 40)
cy.use_denoising = True
cy.max_bounces = 16
cy.diffuse_bounces = 4
cy.glossy_bounces = 7
cy.transmission_bounces = 14
cy.transparent_max_bounces = 20
cy.volume_bounces = 2
cy.caustics_refractive = False
cy.caustics_reflective = False
cy.sample_clamp_indirect = 6
cy.sample_clamp_direct = 45
cy.blur_glossy = 0.45
cy.filter_width = 1.234
cy.use_auto_tile = False

cy.device = "CPU"
if os.environ.get("CUDA_VISIBLE_DEVICES"):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "CUDA"
    prefs.get_devices()
    for dev in prefs.devices:
        dev.use = dev.type == "CUDA"
    if not any(dev.use for dev in prefs.devices):
        raise RuntimeError("Requested CUDA device is unavailable")
    cy.device = "GPU"

if not plan["draft"]:
    bpy.ops.file.pack_all()
    if any(im.source == "FILE" and not im.packed_file for im in bpy.data.images):
        raise ValueError("Unpacked texture")
    bpy.ops.wm.save_as_mainfile(filepath=str(out / "room.blend"), compress=True)
cam = bpy.data.objects.new("Calibrated", bpy.data.cameras.new("Calibrated"))
scene.collection.objects.link(cam)
fmt = scene.render.image_settings
fmt.file_format = "OPEN_EXR"
fmt.color_mode = "RGB"
fmt.color_depth = "16"
fmt.exr_codec = "ZIP"
for i, v in enumerate(plan["frames"]):
    set_camera(scene, cam, v)
    w, h = v["size"]
    fx, fy, cx, cyy = v["intrinsics"]
    width = plan["width"]
    height = round(width * h / w)
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    # Compensate for integer rounding of the output height on non-4:3 cameras.
    ratio = (fy / fx) * (height * w) / (width * h)
    scene.render.pixel_aspect_x = max(1.0, ratio)
    scene.render.pixel_aspect_y = max(1.0, 1.0 / ratio)
    bpy.context.view_layer.update()
    errors = []
    for u, t in [(0, 0), (w, 0), (w, h), (0, h), (cx, cyy)]:
        vec = Vector(((u - cx) / fx, (cyy - t) / fy, -1))
        p = world_to_camera_view(scene, cam, cam.matrix_world @ vec)
        errors.append(float(np.hypot(p.x * w - u, (1 - p.y) * h - t)))
    if max(errors) > 0.5:
        raise ValueError("Scaled camera calibration error")
    path = out / "work" / f"{i}.exr"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(str(path))
    rgba = np.empty((height, width, 4), "f")
    image.pixels.foreach_get(rgba.ravel())
    bpy.data.images.remove(image)
    ev = scene.view_settings.exposure + v["ev"]
    linear = np.ascontiguousarray(rgba[::-1, :, 2::-1] * (2.0**ev), dtype=np.float32)
    if not np.isfinite(linear).all():
        raise ValueError("Invalid linear radiance")
    np.save(path.with_suffix(".npy"), linear)
    path.unlink()
    path.with_suffix(".json").write_text(
        json.dumps(
            {
                "key": v["key"],
                "size": [width, height],
                "device": cy.device,
                "exposure": ev,
                "error_px": max(errors),
                "bounces": cy.max_bounces,
                "samples": cy.samples,
            }
        )
    )
    print("Rendered", v["key"], flush=True)
