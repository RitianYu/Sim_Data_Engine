"""Build a three-camera Blender scene directly from the recorded ARX link states."""

import json
import math
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from real2sim.backends.blender.art import S, b, ball, box, empty, mat
from real2sim.tasks import plugin
from real2sim.schemas.scene import Scene

p = Path(sys.argv[sys.argv.index("--") + 1])
config = json.loads((p / "calibration.json").read_text())
trace = dict(np.load(p / "initial.npz"))
names = json.loads((p / "bodies.json").read_text())
ur = ET.parse(p / "scene.xml")
meshes = {m.get("name"): m.get("file") for m in ur.findall("./asset/mesh")}
bundle = Scene.load(p.parent)
roots = plugin(bundle.spec["task"], "model").build(bundle)
carbon = mat("ARX | graphite", "282a30", 0.34, 0.33)
silver = mat("ARX | brushed alloy", "d6d9df", 0.38, 0.48)
motor = mat("ARX | black anodized", "1d2024", 0.36, 0.5)
grip = mat("ARX | elastomer pad", "222326", 0.54)
lens = mat("Stereo optics", "152b38", 0.13, 0.62)
housing = mat("Stereo body", "535559", 0.37, 0.41)
for s in config["arm_order"]:
    for label in ["base_link"] + ["link" + str(i) for i in range(1, 9)]:
        name = s + "_" + label
        parent = roots[name] = empty(name, (0, 0, 0))
        b.ops.object.select_all(action="DESELECT")
        b.ops.wm.stl_import(filepath=meshes[label], forward_axis="Y", up_axis="Z")
        obj = b.context.selected_objects[0]
        obj.name = name + "_visual"
        obj.parent = parent
        obj.data.materials.append(
            silver
            if label == "link3"
            else grip
            if label in ("link7", "link8")
            else motor
            if label in ("link1", "link4")
            else carbon
        )
        obj.data.polygons.foreach_set("use_smooth", [True] * len(obj.data.polygons))
        obj.data.set_sharp_from_angle(angle=math.radians(32))
        if label == "link6":
            g = ur.find(f".//geom[@name='{s}_wrist_unit']")
            center = empty(s + "_housing", tuple(map(float, g.get("pos").split())))
            center.parent = parent
            center.rotation_mode = "QUATERNION"
            center.rotation_quaternion = tuple(map(float, g.get("quat").split()))
            box(
                "Stereo camera shell",
                (0, 0, 0),
                (0.024, 0.086, 0.024),
                housing,
                0.004,
                center,
            )
            box(
                "Front glass",
                (0.0118, 0, 0),
                (0.0008, 0.079, 0.018),
                motor,
                0.00032,
                center,
            )
            for y in (-0.029, -0.018, 0.028):
                ball("Lens", (0.0123, y, 0), (0.0006, 0.005, 0.005), lens, center, 20)
            box(
                "Bracket",
                (0.057, 0, 0.029),
                (0.028, 0.029, 0.037),
                carbon,
                0.002,
                parent,
            )
base = empty("x5_base", (0, 0, 0))
base.matrix_world = Matrix(config["T_world_base"])
box("Fixed rail", (0, 0, -0.018), (0.096, 0.766, 0.036), carbon, 0.004, base)
box("Head mast", (-0.054, 0, 0.247), (0.022, 0.028, 0.53), carbon, 0.002, base)
# Connect the mast to the upper bridge. This cosmetic sleeve leaves the sensor extrinsics unchanged.
box("Head riser", (-0.054, 0, 0.526), (0.025, 0.031, 0.054), motor, 0.002, base)
for yy in [-0.009, 0.009]:
    ball("Clamp bolt", (-0.0665, yy, 0.532), (0.001, 0.002, 0.002), silver, base, 16)
box("Head bridge", (-0.013, 0, 0.551), (0.094, 0.026, 0.018), carbon, 0.002, base)
box("Head unit", (0.018, 0, 0.549), (0.036, 0.117, 0.028), motor, 0.004, base)
# Both mounts and the head remain fixed. Wrist cameras are literal children of link6.
for i, key in enumerate(config["camera_order"]):
    par = base if not i else roots[config["arm_order"][i - 1] + "_link6"]
    local = config["T_base_head_cv"] if not i else config["T_link6_wrist_cv"][i - 1]
    c = b.data.cameras.new(key)
    obj = b.data.objects.new(key, c)
    S.collection.objects.link(obj)
    obj.parent = par
    obj.matrix_local = Matrix(local) @ Matrix(config["T_cv_gl"])
    c.sensor_fit = "HORIZONTAL"
    c.lens = config["K"][i][0][0] * c.sensor_width / config["size_wh"][0]
    c.clip_start = 0.003
    c.clip_end = 20
    c.display_size = 0.035
    if not i:
        S.camera = obj

S.render.resolution_x, S.render.resolution_y = config["size_wh"]
S.render.resolution_percentage = 100
S.render.fps = config["fps"]
for key, ob in roots.items():
    idx = names.index(key)
    ob.rotation_mode = "QUATERNION"
    ob.location = trace["xpos"][0, idx]
    ob.rotation_quaternion = trace["xquat"][0, idx]
S.frame_set(1)
S.render.engine = "CYCLES"
S.cycles.samples = 64
S.cycles.use_denoising = True
S.render.image_settings.file_format = "PNG"
S.render.image_settings.color_mode = "RGB"
S["base_scene_id"] = bundle.spec["base_scene_id"]
S["instruction"] = bundle.spec["instruction"]
S["units"] = "metres"
b.ops.file.pack_all()
b.ops.wm.save_as_mainfile(filepath=str(p / "scene.blend"), compress=True)
