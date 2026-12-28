"""Cache a procedural base-colour signal without baking in Blender's lights."""

import bpy


def bake_albedo(scene, dest, recipes):
    if not recipes:
        return
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.render.bake.use_selected_to_active = False
    for key, file in recipes.items():
        (obj,) = [
            o
            for o in scene.objects
            if o.type == "MESH" and o.active_material and o.active_material.name == key
        ]
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        obj.data.uv_layers.new(name="baked")
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(island_margin=0.008)
        bpy.ops.object.mode_set(mode="OBJECT")
        tree = obj.active_material.node_tree
        color = tree.nodes["Principled BSDF"].inputs["Base Color"].links[0].from_socket
        surface = tree.nodes["Material Output"].inputs["Surface"]
        old = surface.links[0].from_socket
        emit = tree.nodes.new("ShaderNodeEmission")
        tree.links.new(color, emit.inputs["Color"])
        tree.links.new(emit.outputs["Emission"], surface)
        target = tree.nodes.new("ShaderNodeTexImage")
        image = bpy.data.images.new(file, width=1024, height=1024, alpha=False)
        target.image = image
        tree.nodes.active = target
        try:
            status = bpy.ops.object.bake(type="EMIT", margin=4, use_clear=True)
            if "FINISHED" not in status:
                raise RuntimeError((key, status))
            image.filepath_raw = str(dest / file)
            image.file_format = "PNG"
            image.save()
        finally:
            tree.links.new(old, surface)
            tree.nodes.remove(target)
            tree.nodes.remove(emit)
