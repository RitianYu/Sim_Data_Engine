"""Render the authored animated camera and two independent inspection poses."""

import json
import math
import time

import bpy
import numpy as np


def frames(scene, out, plan):
    work = out / "work"
    src = scene.camera
    if src is None or any(m.camera for m in scene.timeline_markers):
        raise ValueError("One continuous demonstration camera is required")
    if any(im.source in {"MOVIE", "SEQUENCE"} for im in bpy.data.images):
        raise ValueError("Do not composite video or source frames")
    fmt = scene.render.image_settings
    fmt.file_format, fmt.color_mode = "OPEN_EXR", "RGB"
    fmt.color_depth, fmt.exr_codec = "16", "ZIPS"
    width = plan["width"]
    w, h = plan["size"]
    height = round(width * h / w)
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.use_persistent_data = True
    poses = []
    for j, view in enumerate(plan["frames"]):
        i = view["frame"]
        if not scene.frame_start <= i + 1 <= scene.frame_end:
            raise ValueError(f"Missing animation at {i}")
        scene.frame_set(i + 1)
        novel = view["role"] == "novel"
        camera = scene.objects.get(view["key"]) if novel else src
        if not camera or camera.type != "CAMERA":
            raise ValueError("Missing inspection camera: " + view["key"])
        scene.camera = camera
        bpy.context.view_layer.update()
        pose = np.array(camera.matrix_world)
        if novel and any(np.allclose(pose, p, atol=1e-6) for p in poses):
            raise ValueError("Duplicated novel camera pose")
        poses.append(pose)
        scene.cycles.seed = i + 41
        begin = time.monotonic()
        path = work / f"{j}.exr"
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        data = {
            "key": view["key"], "size": [width, height], "frame": i,
            "device": scene.cycles.device, "camera": camera.name,
            "c2w_blender": pose.tolist(), "lens_mm": camera.data.lens,
            "exposure": math.log2(plan["exposure_gain"]), "error_px": None,
            "bounces": scene.cycles.max_bounces, "samples": scene.cycles.samples,
            "seconds": time.monotonic() - begin,
        }
        path.with_suffix(".json").write_text(json.dumps(data))
        print("Rendered", view["key"], data["seconds"], flush=True)
