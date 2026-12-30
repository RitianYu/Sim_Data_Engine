"""Render authoring geometry in a common studio or an enhanced light rig."""

import json
import sys
from pathlib import Path

import bpy as b
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
out = Path(sys.argv[-1])
cfg = json.loads((out / "study.json").read_text())
scene = b.context.scene
source = Path(cfg["source"])
recipe = json.loads((source / "request.json").read_text())
items = recipe["objects"]
profile = cfg["profile"]
base = cfg["variant"] == "base"
roots = {o.name[5:]: o for o in scene.objects if o.name.startswith("item_")}
if set(roots) != set(cfg["expected"]) or set(roots) != set(items):
    raise ValueError("Blender authoring roots disagree with the published catalog")
if any(o.type in {"CAMERA", "LIGHT"} for o in scene.objects):
    raise ValueError("Expected a bare environment with no capture rig")
centers = {k: o.matrix_world.translation.copy() for k, o in roots.items()}
center = sum(centers.values(), Vector()) / len(centers)
span = max(
    0.38, max(v.x for v in centers.values()) - min(v.x for v in centers.values()) + 0.10
)
near = min(centers, key=lambda k: centers[k].y + 0.38 * abs(centers[k].x - center.x))
focus = centers[profile.get("focus", near)]
views = {
    "wide": [center + Vector((0.21, -1.27, 0.73)) * span, center, 38, 8.0],
    "close": [focus + Vector((-0.064, -0.34, 0.196)), focus, 49, 13.0],
}
for key, values in profile.get("views", {}).items():
    eye, at, lens, stop = values
    views[key] = [Vector(eye), Vector(at), lens, stop]

scene.render.engine = "CYCLES"
cycles = scene.cycles
cycles.samples = cfg["samples"]
cycles.use_denoising = True
cycles.use_adaptive_sampling = True
cycles.adaptive_threshold = 0.009
cycles.adaptive_min_samples = min(cycles.samples, 24)
cycles.max_bounces = 14
cycles.transmission_bounces = 12
cycles.glossy_bounces = 7
cycles.seed = 41
prefs = b.context.preferences.addons["cycles"].preferences
prefs.compute_device_type = "CUDA"
prefs.get_devices()
for dev in prefs.devices:
    dev.use = dev.type == "CUDA"
if not any(d.use and d.type == "CUDA" for d in prefs.devices):
    raise RuntimeError("CUDA unavailable")
cycles.device = "GPU"
scene.world = b.data.worlds.new("Studio")
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Medium High Contrast"
scene.render.resolution_x = cfg["width"]
scene.render.resolution_y = cfg["width"] * 3 // 4
scene.render.resolution_percentage = 100
scene.render.image_settings.color_mode = "RGB"
scene.render.image_settings.file_format = "OPEN_EXR"
scene.render.image_settings.color_depth = "16"
scene.render.use_file_extension = True
record = {"centers": {k: list(v) for k, v in centers.items()}, "views": {}, "lamps": []}
if base:
    scene.world.color = (0.32, 0.35, 0.42)
    lights = [
        ((-1.7, -0.45, 1.14), 145, 0.58, 0.58, (1, 0.82, 0.6)),
        ((1, -1, 1.52), 41, 1.6, 1.6, (0.9, 0.92, 1)),
    ]
else:
    from photo_surface import augment, light_plan

    sky, lights = light_plan(recipe["lighting"], profile)
    scene.world.color = sky
    record.update(augment(scene, cfg, recipe, roots, out))
record["sky"] = list(scene.world.color)
for i, (offset, watts, w, h, color) in enumerate(lights):
    sun = not h
    lamp = b.data.lights.new("Sun" if sun else "Panel", "SUN" if sun else "AREA")
    ob = b.data.objects.new(f"Studio {i:02d}", lamp)
    scene.collection.objects.link(ob)
    ob.location = center + Vector(offset)
    ob.rotation_euler = (-Vector(offset)).to_track_quat("-Z", "Y").to_euler()
    lamp.energy, lamp.color = watts, color
    if sun:
        lamp.angle = w
    else:
        lamp.shape, lamp.size, lamp.size_y = "RECTANGLE", w, h
    record["lamps"].append([list(ob.location), list(center), watts, w, h, color])

for name, (eye, look, lens, fstop) in views.items():
    sensor = b.data.cameras.new(name)
    camera = b.data.objects.new(name, sensor)
    scene.collection.objects.link(camera)
    camera.location = eye
    camera.rotation_euler = (look - eye).to_track_quat("-Z", "Y").to_euler()
    sensor.lens = lens
    sensor.clip_start = 0.01
    sensor.dof.use_dof = True
    sensor.dof.aperture_fstop = fstop
    sensor.dof.aperture_blades = 7
    sensor.dof.focus_distance = (look - eye).length
    b.context.view_layer.update()
    record["views"][name] = {
        "matrix": [list(v) for v in camera.matrix_world],
        "lens": lens,
        "fstop": fstop,
        "distance": sensor.dof.focus_distance,
    }
scene.camera = b.data.objects["wide"]
if cfg["variant"] == "detail":
    b.ops.wm.save_as_mainfile(
        filepath=str(out / "study.blend"), compress=True, copy=True
    )
for name in views:
    scene.camera = b.data.objects[name]
    scene.render.filepath = str(out / (name + ".exr"))
    b.ops.render.render(write_still=True)
    result = b.data.images["Render Result"]
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_depth = "8"
    result.save_render(str(out / (name + ".png")), scene=scene)
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "16"
    print("PHOTO", name, record["views"][name], flush=True)
(out / "capture.json").write_text(json.dumps(record, indent=2))
