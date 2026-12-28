"""Render the fixed cameras and explicitly tagged design views without changing the blend file."""

import json
import sys
import time
from pathlib import Path

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from real2sim.backends.blender.visibility import geometry, samples

p, quality = sys.argv[sys.argv.index("--") + 1 :]
folder = Path(p)
cfg = json.loads((folder / "scene/calibration.json").read_text())
dest = folder / "preview"
s = bpy.context.scene
s.render.engine = "CYCLES"
prefs = bpy.context.preferences.addons["cycles"].preferences
prefs.compute_device_type = "CUDA"
devices = prefs.get_devices_for_type("CUDA")
for d in devices:
    d.use = d.type == "CUDA"
gpu = [d.name for d in devices if d.use]
if len(gpu) != 1:
    raise RuntimeError(f"One visible CUDA device required: {gpu}")
s.cycles.device = "GPU"
s.cycles.use_denoising = True
s.cycles.denoiser = "OPENIMAGEDENOISE"
s.cycles.denoising_use_gpu = False
s.cycles.use_adaptive_sampling = True
s.cycles.adaptive_threshold = 0.015 if quality == "final" else 0.06
s.cycles.max_bounces = 9
s.cycles.transmission_bounces = 7
s.cycles.sample_clamp_indirect = 8
s.render.use_persistent_data = True
s.render.resolution_percentage = 100
s.render.image_settings.file_format = "PNG"
s.render.image_settings.color_mode = "RGB"
s.frame_set(1)
report = {
    "blender": bpy.app.version_string,
    "engine": "CYCLES",
    "device": "CUDA",
    "gpu": gpu,
    "quality": quality,
    "images": {},
}
sensors = cfg["camera_order"]
design = sorted(
    o.name for o in s.objects if o.type == "CAMERA" and o.name.startswith("review_")
)
for i, key in enumerate(sensors):
    ob = s.objects[key]
    local = cfg["T_base_head_cv"] if not i else cfg["T_link6_wrist_cv"][i - 1]
    parent = "x5_base" if not i else cfg["arm_order"][i - 1] + "_link6"
    residual = ob.matrix_local - Matrix(local) @ Matrix(cfg["T_cv_gl"])
    expected = cfg["K"][i][0][0] * ob.data.sensor_width / cfg["size_wh"][0]
    if (
        ob.parent.name != parent
        or max(abs(v) for row in residual for v in row) > 2e-6
        or abs(ob.data.lens - expected) > 1e-4
    ):
        raise ValueError(f"Changed calibration for {key}")
model = geometry(folder / "scene")
for key in design + sensors:
    tic = time.monotonic()
    cam = s.objects[key]
    s.camera = cam
    sensor = key in sensors
    scale = 2 if quality == "final" else 1
    wh = cfg["size_wh"] if sensor else [scale * 960, scale * 640]
    s.render.resolution_x, s.render.resolution_y = wh
    s.cycles.samples = (48 if sensor else 96) if quality == "final" else 10
    s.render.filepath = str(dest / (key + ".png"))
    bpy.ops.render.render(write_still=True)
    record = dict(
        visibility=samples(s, cam, model),
        role="sensor" if sensor else "design",
        size_wh=wh,
        spp_limit=s.cycles.samples,
        lens_mm=cam.data.lens,
        world_from_camera_gl=[list(row) for row in cam.matrix_world],
        seconds=time.monotonic() - tic,
    )
    report["images"][key] = record
    print("PREVIEW", key, record["seconds"], flush=True)
(dest / "settings.json").write_text(json.dumps(report, indent=2))
