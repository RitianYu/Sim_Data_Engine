"""Offline authoring helpers loaded by environment.py inside Blender."""

import json
from pathlib import Path

import bpy


class Assets:
    def __init__(self, receipt):
        self.data = json.loads(Path(receipt).read_text())

    def path(self, subject, kind="model"):
        key = self.data["choices"][subject][kind]
        package = self.data["packages"][key]
        return Path(package["directory"]) / package["entry"]

    def material(self, subject):
        """UVs, projection scale, wear and geometry are still the artist's decisions."""
        package = self.path(subject, "material").parent
        mat = bpy.data.materials.new(subject)
        mat.use_nodes = True
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        bsdf = nodes.get("Principled BSDF")
        for slot, names in (
            ("Base Color", ("Color", "Diffuse")),
            ("Roughness", ("Roughness", "Rough")),
            ("Normal", ("NormalGL", "nor_gl")),
            ("Metallic", ("Metalness", "Metal")),
        ):
            files = [package / (name + ".jpg") for name in names]
            path = next((f for f in files if f.is_file()), None)
            if not path and slot == "Metallic":
                continue
            if not path:
                raise ValueError("Missing PBR map for " + subject + " " + slot)
            node = nodes.new("ShaderNodeTexImage")
            node.image = bpy.data.images.load(str(path), check_existing=True)
            node.image.colorspace_settings.name = "sRGB" if slot == "Base Color" else "Non-Color"
            output = node.outputs["Color"]
            if slot == "Normal":
                normal = nodes.new("ShaderNodeNormalMap")
                links.new(output, normal.inputs["Color"])
                output = normal.outputs["Normal"]
            links.new(output, bsdf.inputs[slot])
        return mat

    def check_bindings(self, scene):
        """Follow connected material outputs. Unused image datablocks are not evidence."""
        linked = {}
        for obj in scene.objects:
            if obj.type != "MESH":
                continue
            group = obj.get("prop")
            paths = linked.setdefault(group, set())
            for slot in obj.material_slots:
                mat = slot.material
                if not mat or not mat.node_tree:
                    continue
                stack = [n for n in mat.node_tree.nodes
                         if n.type == "OUTPUT_MATERIAL" and n.is_active_output]
                seen = set()
                while stack:
                    n = stack.pop()
                    if n in seen:
                        continue
                    seen.add(n)
                    if n.type == "TEX_IMAGE" and n.image:
                        paths.add(Path(bpy.path.abspath(n.image.filepath)).resolve())
                    stack.extend(link.from_node for socket in n.inputs for link in socket.links)
        bindings = {}
        for subject, choice in self.data["choices"].items():
            group = subject.split("/")[1] if subject.startswith("object/") else None
            for kind in ("model", "material"):
                key = choice[kind]
                if not key or key.startswith(("supports:", "nvidia:")):
                    continue
                package = self.data["packages"][key]
                folder = Path(package["directory"])
                used = sorted(p.name for p in linked.get(group, set()) if folder in p.parents)
                required = {"Color.jpg", "Roughness.jpg", "NormalGL.jpg"} if key.startswith(
                    "ambientcg:") else {"Diffuse.jpg", "Rough.jpg", "nor_gl.jpg"}
                if not used or (kind == "material" and not required.issubset(used)):
                    raise ValueError("Missing linked source textures on " + subject + " for " + key)
                bindings[subject + "/" + kind] = used
        return bindings

    def disambiguate(self, scratch):
        """Blender flattens USD textures, including every scan's texture.png."""
        import shutil

        seen = {}
        for image in bpy.data.images:
            if image.source != "FILE" or not image.filepath:
                continue
            path = Path(bpy.path.abspath(image.filepath)).resolve()
            if path == seen.setdefault(path.name, path):
                continue
            dest = scratch / (str(len(seen)) + "_" + path.name)
            while dest.name in seen:
                dest = dest.with_name("x_" + dest.name)
            seen[dest.name] = dest
            shutil.copyfile(path, dest)
            image.filepath = str(dest)

    def check_export(self, world, bindings):
        """Check resolved texture bytes in each exported skin and the environment."""
        import hashlib
        from pxr import Usd

        exported = {}
        for name, maps in bindings.items():
            subject, kind = name.rsplit("/", 1)
            key = self.data["choices"][subject][kind]
            package = self.data["packages"][key]
            filename = ("skin_" + subject.split("/")[1] if subject.startswith("object/")
                        else "environment") + ".usdc"
            if filename not in exported:
                stage = Usd.Stage.Open(str(world / filename))
                digests = set()
                for prim in stage.Traverse():
                    attr = prim.GetAttribute("inputs:file")
                    if attr and attr.HasAuthoredValueOpinion():
                        texture = Path(attr.Get().resolvedPath)
                        if not texture.is_file():
                            raise ValueError("Missing USD texture in " + filename)
                        with texture.open("rb") as stream:
                            digests.add(hashlib.file_digest(stream, "sha256").hexdigest())
                exported[filename] = digests
            expected = {sha for file, sha in package["files"].items() if Path(file).name in maps}
            if not expected or not expected <= exported[filename]:
                raise ValueError("USD texture mismatch for " + name)
