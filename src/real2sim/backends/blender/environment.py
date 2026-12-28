"""Blender driver for a reviewed, local author script. Keep the rig out of this layer."""

import json
import runpy
import sys
import tempfile
from pathlib import Path

import bpy

p = Path(sys.argv[-1])
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.unit_settings.system = "METRIC"
s.unit_settings.scale_length = 1
recipe = json.loads((p.parent / "request.json").read_text())
assets = None
if "sourcing" in recipe:
    helper = runpy.run_path(str(Path(__file__).with_name("sourced.py")))
    assets = helper["Assets"](recipe["sourcing"]["receipt"])
runpy.run_path(
    str(p / "author.py"), init_globals={"recipe": recipe, "assets": assets}, run_name="__main__"
)
if assets:
    bindings = assets.check_bindings(s)
    scratch = tempfile.TemporaryDirectory(dir=p.parent / "work")
    assets.disambiguate(Path(scratch.name))
# Blender 5.1 writes the shader sockets to USD even for viewport-only authors.
# Fill untouched defaults only. A linked or explicitly edited BSDF wins.
for m in bpy.data.materials:
    if not m.node_tree or len(m.node_tree.nodes) != 2:
        continue
    shader = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if not shader or m.get("preserve_shader"):
        continue
    for key, value, default in (
        ("Base Color", m.diffuse_color, (0.8, 0.8, 0.8, 1.0)),
        ("Metallic", m.metallic, (0.0,)),
        ("Roughness", m.roughness, (0.5,)),
    ):
        socket = shader.inputs[key]
        cur = socket.default_value
        values = tuple(cur) if key == "Base Color" else (cur,)
        if not socket.is_linked and all(
            abs(a - b) < 1e-6 for a, b in zip(values, default)
        ):
            socket.default_value = value
bpy.context.view_layer.update()
if not any(o.type == "MESH" for o in s.objects) or any(
    o.type in {"CAMERA", "LIGHT"} or o.rigid_body for o in s.objects
):
    raise ValueError("World requires meshes, no cameras, lights or rigid bodies")


def export(path, prim, selection):
    for obj in s.objects:
        obj.select_set(obj.get("prop") == selection)
    if not bpy.context.selected_objects:
        raise ValueError("Missing mesh group " + prim)
    result = bpy.ops.wm.usd_export(
        filepath=str(path),
        root_prim_path="/" + prim,
        selected_objects_only=True,
        relative_paths=True,
        export_textures_mode="NEW",
        triangulate_meshes=True,
        generate_materialx_network=False,
    )
    if "FINISHED" not in result:
        raise ValueError("USD export failed " + prim)


skins = {k for k, obj in recipe.get("objects", {}).items() if obj.get("skin")}
if skins != {o["prop"] for o in s.objects if "prop" in o}:
    raise ValueError("Mismatched rigid object skins")
# Blender 5.1 maps transmission to USD Preview Surface opacity and loses
# the alpha factor. Approximate thin transparent layers by their non-transmitted
# coverage, a*(1-t), for unlinked controls only. Keep the Cycles shader intact.
restore = []
coverage = {}
try:
    for m in bpy.data.materials:
        if not m.node_tree:
            continue
        for node in m.node_tree.nodes:
            if node.type != "BSDF_PRINCIPLED":
                continue
            a = node.inputs["Alpha"]
            t = node.inputs["Transmission Weight"]
            if (
                a.is_linked
                or t.is_linked
                or a.default_value >= 1
                or t.default_value <= 0
            ):
                continue
            opacity = a.default_value * (1.0 - t.default_value)
            restore.append((t, t.default_value))
            coverage[node.id_data.name + "/" + m.name + "/" + node.name] = dict(
                alpha=a.default_value, transmission=t.default_value, opacity=opacity
            )
            t.default_value = 1.0 - opacity
    export(p / "environment.usdc", "Environment", None)
    for key in sorted(skins):
        export(p / ("skin_" + key + ".usdc"), "Skin", key)
finally:
    for socket, value in restore:
        socket.default_value = value
if assets:
    assets.check_export(p, bindings)
    (p / "asset_bindings.json").write_text(json.dumps(bindings, indent=2))
if coverage:
    (p / "thin_layers.json").write_text(json.dumps(coverage, indent=2))

# Place the editable skins for viewing only, after their local USD export.
for key in sorted(skins):
    root = bpy.data.objects.new("item_" + key, None)
    s.collection.objects.link(root)
    for obj in list(s.objects):
        if obj.get("prop") == key and not obj.parent:
            obj.parent = root
    row = json.loads((p.parent / "scene_spec.json").read_text())["instances"][key]
    root.location = row["position_m"]
    root.rotation_mode = "QUATERNION"
    root.rotation_quaternion = row["quat_wxyz"]
bpy.ops.object.select_all(action="DESELECT")
bpy.ops.file.pack_all()
if assets:
    scratch.cleanup()
bpy.ops.wm.save_as_mainfile(filepath=str(p / "environment.blend"), compress=True)
print("WORLD", len(s.objects))
