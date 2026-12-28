"""Non-destructive X5 surface overrides. Author only on the composing stage."""

from collections import Counter

import numpy as np
from pxr import Usd, Vt
from pxr import UsdGeom as G
from pxr import UsdShade as M
from stand_usd import paint

# Linear RGB. These are appearance priors, independent of binding:physics.
PALETTE = {
    "enamel": ((0.61, 0.625, 0.612), 0.08, 0.34),
    "graphite": ((0.069, 0.075, 0.084), 0.37, 0.42),
    "anodized": ((0.125, 0.142, 0.157), 0.65, 0.36),
    "camera": ((0.047, 0.052, 0.056), 0.10, 0.49),
    "pad": ((0.029, 0.031, 0.033), 0.01, 0.71),
    "trim": ((0.37, 0.385, 0.39), 0.82, 0.28),
}
FINISHES = {
    "base_link": "graphite",
    "link1": "anodized",
    "link2": "graphite",
    "link3": "enamel",
    "link4": "graphite",
    "link5": "anodized",
    "link6": "graphite",
    "link7": "jaw",
    "link8": "jaw",
    "camera_base": "graphite",
    "camera": "camera",
}


def finish_texture(stage, material, folder, kind):
    """Create a repeating, metric finish on the original finger geometry."""
    from PIL import Image
    from pxr import Sdf

    n = 512
    _y, x = np.mgrid[:n, :n] / n
    rng = np.random.default_rng(512)
    noise = rng.standard_normal((n, n))
    if kind == "pad":
        # 32 mm tile, 2 mm moulded tread. Changes shading only.
        tread = (0.5 + 0.5 * np.cos(2 * np.pi * 16 * x)) ** 6
        rgb = np.array([0.054, 0.057, 0.058])
        strength = 1 - 0.54 * tread + 0.06 * noise
        rough = 0.71 + 0.07 * tread + 0.035 * noise
    else:
        brush = rng.normal(0, 0.12, (n, 1))
        rgb = np.array([0.128, 0.143, 0.162])
        strength = 1 + brush + 0.073 * noise
        rough = 0.39 + 0.3 * brush + 0.036 * noise
    root = str(material.GetPath())
    shader = M.Shader.Get(stage, root + "/PBR")
    coord = M.Shader.Define(stage, root + "/UV")
    coord.CreateIdAttr("UsdPrimvarReader_float2")
    coord.CreateInput("varname", Sdf.ValueTypeNames.Token).Set("st")
    coord.CreateOutput("result", Sdf.ValueTypeNames.Float2)
    for key, pixels, out, output_type in [
        ("diffuseColor", strength[:, :, None] * rgb, "rgb", Sdf.ValueTypeNames.Float3),
        ("roughness", rough, "r", Sdf.ValueTypeNames.Float),
    ]:
        filename = "x5_" + kind + "_" + key + ".png"
        Image.fromarray(np.uint8(255 * pixels.clip(0, 1))).save(folder / filename)
        tex = M.Shader.Define(stage, root + "/" + key)
        tex.CreateIdAttr("UsdUVTexture")
        tex.CreateInput("file", Sdf.ValueTypeNames.Asset).Set(
            Sdf.AssetPath("./" + filename)
        )
        for name, val in [
            ("sourceColorSpace", "raw"),
            ("wrapS", "repeat"),
            ("wrapT", "repeat"),
        ]:
            tex.CreateInput(name, Sdf.ValueTypeNames.Token).Set(val)
        tex.CreateInput("st", Sdf.ValueTypeNames.Float2).ConnectToSource(
            coord.ConnectableAPI(), "result"
        )
        tex.CreateOutput(out, output_type)
        shader.GetInput(key).ConnectToSource(tex.ConnectableAPI(), out)


def apply(stage, folder):
    materials = {
        key: paint(stage, "X5_" + key, *values) for key, values in PALETTE.items()
    }
    materials["jaw"] = paint(stage, "X5_jaw", *PALETTE["anodized"])
    for name in ["pad", "jaw"]:
        finish_texture(stage, materials[name], folder, name)
    result = {}
    cache = G.XformCache()
    for i in range(2):
        root = stage.GetPrimAtPath(f"/World/envs/env_0/robot{i}")
        counts = Counter()
        for link, key in FINISHES.items():
            part = stage.GetPrimAtPath(root.GetPath().AppendChild(link))
            group = stage.GetPrimAtPath(part.GetPath().AppendChild("visuals"))
            meshes = [pr for pr in Usd.PrimRange(group) if pr.IsA(G.Mesh)]
            if not meshes:
                raise ValueError("No X5 visual geometry for " + link)
            for pr in meshes:
                binding = M.MaterialBindingAPI.Apply(pr)
                binding.Bind(materials[key])
                resolved = binding.ComputeBoundMaterial()[0]
                if not resolved or resolved.GetPath() != materials[key].GetPath():
                    raise ValueError("Unresolved visual material " + str(pr.GetPath()))
                counts[link] += 1
                if link not in ("link7", "link8", "link6"):
                    continue
                mesh = G.Mesh(pr)
                matrix = np.array(cache.ComputeRelativeTransform(pr, part)[0])
                verts = (
                    np.asarray(mesh.GetPointsAttr().Get()) @ matrix[:3, :3]
                    + matrix[3, :3]
                )
                lengths = np.asarray(mesh.GetFaceVertexCountsAttr().Get())
                ids = np.asarray(mesh.GetFaceVertexIndicesAttr().Get())
                xyz = (
                    np.add.reduceat(verts[ids], np.cumsum(lengths) - lengths)
                    / lengths[:, None]
                )
                # Separate distal gripping surfaces and rail hardware using actual faces.
                if link == "link6":
                    use = (abs(xyz[:, 1]) > 0.041) & (xyz[:, 0] > 0.068)
                    detail = "trim"
                else:
                    from pxr import Sdf

                    uv = G.PrimvarsAPI(pr).CreatePrimvar(
                        "st", Sdf.ValueTypeNames.TexCoord2fArray, G.Tokens.vertex
                    )
                    coords = verts[:, [0, 2]] / 0.032
                    uv.Set(
                        Vt.Vec2fArray.FromNumpy(
                            np.ascontiguousarray(coords, dtype=np.float32)
                        )
                    )
                    use = xyz[:, 0] > 0.048
                    detail = "pad"
                if not use.any():
                    raise ValueError("No detail region for " + link)
                faces = Vt.IntArray.FromNumpy(np.flatnonzero(use).astype(np.int32))
                subset = binding.CreateMaterialBindSubset("Finish_" + detail, faces)
                M.MaterialBindingAPI.Apply(subset.GetPrim()).Bind(materials[detail])
                counts[link + "_" + detail] = len(faces)
        result[root.GetName()] = dict(counts)
    return result
