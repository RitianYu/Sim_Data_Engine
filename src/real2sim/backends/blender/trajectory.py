"""Cycles pass for a single shard of a measured X5 episode. Blender runtime only."""

import json
import sys
from pathlib import Path

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from room_camera import set_camera


def read(path):
    return json.loads(path.read_text())


def load_scene(source, scene_root, names, payloads):
    layout = source["layout"]
    environment = scene_root / "world/environment.blend"
    bpy.ops.wm.open_mainfile(filepath=source["blend"], load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    if abs(scene.unit_settings.scale_length - 1) > 1e-6:
        raise ValueError("Require metre-scale scene")
    inverse = np.linalg.inv(np.array(layout["T"]))
    if str(environment) != source["blend"]:
        # Keep the original ceiling, walls and photometric lighting. Apply only
        # the station's intentional furniture removals, not USD preview cuts.
        removals = tuple(layout["remove"])
        for obj in scene.objects:
            parent = obj
            while parent:
                if parent.name.lower().startswith(removals):
                    obj.hide_render = True
                    break
                parent = parent.parent
        with bpy.data.libraries.load(str(environment), link=False) as (library, target):
            target.objects = list(library.objects)
        objects = [o for o in target.objects if o]
    else:
        objects = list(scene.objects)
    joints = []
    for name in payloads:
        matches = [o for o in objects if o.name == "item_" + name and o.type == "EMPTY"]
        if len(matches) != 1:
            raise ValueError(
                f"Missing or ambiguous editable skin for {name}. Use --renderer isaac for USD-only assets."
            )
        root = matches[0]
        children = root.children_recursive[:]
        if not children or not any(o.type == "MESH" for o in children):
            raise ValueError("Empty visual payload " + name)
        for child in (root, *children):
            if child.name not in scene.objects:
                scene.collection.objects.link(child)
        joints.append((root, names.index(name), np.eye(4)))
    return scene, inverse, joints


def finish(label, color, roughness, metallic):
    mat = bpy.data.materials.new(label)
    mat.use_nodes = True
    bs = mat.node_tree.nodes["Principled BSDF"]
    bs.inputs["Base Color"].default_value = (*color, 1)
    bs.inputs["Roughness"].default_value = roughness
    bs.inputs["Metallic"].default_value = metallic
    return mat


def attach_robot(scene, rig, names):
    # Approximate the stock finish where USD shader networks cannot be reused.
    rubber = finish("Elastomer", (0.008, 0.009, 0.011), 0.595, 0.07)
    metal = finish("Gunmetal", (0.041, 0.046, 0.057), 0.312, 0.732)
    housing = finish("Arm enamel", (0.711, 0.699, 0.666), 0.372, 0.04)
    bracket = finish("Extruded base", (0.091, 0.095, 0.112), 0.33, 0.61)
    parts = []
    with np.load(rig / "hardware.npz") as gear:
        for path, label, index, local, cube in read(rig / "hardware.json"):
            if cube:
                bpy.ops.mesh.primitive_cube_add(size=1)
                obj = bpy.context.object
            else:
                mesh = bpy.data.meshes.new(label)
                v = np.ascontiguousarray(gear[label + "v"], np.float32)
                f = np.ascontiguousarray(gear[label + "f"], np.int32)
                mesh.vertices.add(len(v))
                mesh.vertices.foreach_set("co", v.ravel())
                mesh.loops.add(f.size)
                mesh.loops.foreach_set("vertex_index", f.ravel())
                mesh.polygons.add(len(f))
                mesh.polygons.foreach_set(
                    "loop_start", np.arange(0, f.size, 3, dtype=np.int32)
                )
                mesh.update(calc_edges=True)
                obj = bpy.data.objects.new(label, mesh)
                scene.collection.objects.link(obj)
            obj.name = "X5 " + path
            if names[index] == "world":
                mat = bracket
            elif "/link7/" in path or "/link8/" in path:
                mat = rubber
            elif "/link2/" in path or "/link3/" in path:
                mat = housing
            else:
                mat = metal
            obj.data.materials.append(mat)
            parts.append((obj, index, np.asarray(local)))
    return parts


def configure(scene):
    scene.render.engine = "CYCLES"
    scene.render.film_transparent = False
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    scene.render.use_motion_blur = False
    scene.render.use_persistent_data = True
    scene.render.use_border = False
    scene.render.resolution_percentage = 100
    fmt = scene.render.image_settings
    fmt.file_format = "OPEN_EXR"
    fmt.color_mode = "RGB"
    fmt.color_depth = "16"
    fmt.exr_codec = "NONE"
    cy = scene.cycles
    cy.diffuse_bounces = 4
    cy.glossy_bounces = 7
    cy.transmission_bounces = 14
    cy.transparent_max_bounces = 20
    cy.caustics_refractive = False
    cy.caustics_reflective = False
    cy.sample_clamp_indirect = 6
    cy.sample_clamp_direct = 45
    cy.blur_glossy = 0.45
    cy.filter_width = 1.234
    cy.seed = 41
    cy.use_animated_seed = False
    cy.use_denoising = True
    cy.use_adaptive_sampling = False
    cy.max_bounces = 16
    cy.time_limit = 0
    cy.samples = 32
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "CUDA"
    prefs.get_devices()
    for dev in prefs.devices:
        dev.use = dev.type == "CUDA"
    devices = [d.name for d in prefs.devices if d.use]
    if len(devices) != 1:
        raise ValueError(f"Expected one CUDA device, found {devices}")
    cy.device = "GPU"
    return dict(
        engine=scene.render.engine,
        device=cy.device,
        cuda=devices,
        blender=bpy.app.version_string,
        spp=cy.samples,
        bounces=cy.max_bounces,
        denoise=cy.use_denoising,
        adaptive=cy.use_adaptive_sampling,
        seed=cy.seed,
        ev=scene.view_settings.exposure,
        sensor="vtt-x5-pinhole-v1",
    )


def camera(scene, cam, T, K, clip):
    set_camera(
        scene,
        cam,
        dict(
            size=[640, 480],
            intrinsics=(K[0][0], K[1][1], K[0][2], K[1][2]),
            c2w_blender=T,
        ),
    )
    cam.data.clip_start, cam.data.clip_end = clip
    pixels = []
    for u, v in ((0, 0), (640, 0), (0, 480), (640, 480), (320, 240)):
        point = Vector(
            T[:3, 3]
            + T[:3, :3]
            @ np.array([(u - K[0][2]) / K[0][0], -(v - K[1][2]) / K[1][1], -1.0])
        )
        z = world_to_camera_view(scene, cam, point)
        pixels.append(float(np.hypot(z.x * 640 - u, (1 - z.y) * 480 - v)))
    if max(pixels) >= 0.003:
        raise ValueError("Projection mismatch")
    return np.array(cam.matrix_world), max(pixels)


def main(out, shard):
    plan = read(out / "work/plan.json")
    home = Path(plan["scene"])
    names = read(home / "scene/bodies.json")
    cal = read(out / "calibration.json")
    clips = read(home / "support.json")["cameras"]
    scene, inverse, joints = load_scene(plan["source"], home, names, plan["payloads"])
    joints += attach_robot(scene, out / "work/rig", names)
    settings = configure(scene)
    settings["parts"] = len(joints)
    cam = bpy.data.objects.new("X5 trajectory", bpy.data.cameras.new("X5 trajectory"))
    scene.collection.objects.link(cam)
    cam.rotation_mode = "QUATERNION"
    for obj, _, _ in joints:
        obj.rotation_mode = "QUATERNION"
    print("SETTINGS", settings, flush=True)
    with np.load(out / "work/poses.npz") as poses:
        bodies = inverse @ poses["body"]
        cameras = inverse @ poses["camera"]
    for i in read(shard / "indices.json"):
        dst = out / "rgb" / f"{i:04d}"
        dst.mkdir(parents=True)
        for obj, j, rel in joints:
            obj.matrix_world = Matrix(bodies[i, j] @ rel)
        bpy.context.view_layer.update()
        delta = float(
            max(
                abs(np.array(o.matrix_world) - bodies[i, j] @ rel).max()
                for o, j, rel in joints
            )
        )
        if not delta < 2e-5:
            raise ValueError(f"Rigid body transform mismatch at {i}: {delta}")
        measured = []
        pixels = []
        for k, key in enumerate(cal["camera_order"]):
            pose, err = camera(
                scene, cam, cameras[i, k], cal["K"][k], clips[key]["clip"]
            )
            measured.append((np.array(plan["source"]["layout"]["T"]) @ pose).tolist())
            pixels.append(err)
            scene.render.filepath = str(shard / f"{i:04d}-{key}.exr")
            if "FINISHED" not in bpy.ops.render.render(write_still=True):
                raise RuntimeError("Incomplete Cycles pass")
        row = dict(
            step=1500 + 10 * i,
            settings=settings,
            cameras=measured,
            pixel_error=max(pixels),
            body_error=delta,
        )
        (dst / "frame.json").write_text(json.dumps(row, allow_nan=False))
        print("FRAME", i, row["step"], delta, max(pixels), flush=True)


if __name__ == "__main__":
    main(*map(Path, sys.argv[sys.argv.index("--") + 1 :]))
