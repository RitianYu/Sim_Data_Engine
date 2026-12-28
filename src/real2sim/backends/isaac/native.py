"""Non-destructive OpenUSD composition. Do not let source dynamics shadow SI bodies."""

from pathlib import Path
import json, os
import numpy as np
from scipy.spatial.transform import Rotation
from pxr import Usd, UsdGeom as G, UsdPhysics as P, UsdShade, Gf


def instances(scene):
    spec = json.loads((scene.parent / "scene_spec.json").read_text())
    assets = json.loads((scene / "assets.json").read_text())["assets"]
    return {
        name: assets[obj["asset_id"]]
        for name, obj in spec["instances"].items()
        if assets[obj["asset_id"]]["source"] == "simready"
    }


def attach(stage, path, item):
    reg = item["registration"]
    rec = item["usd"]
    folder = Path(os.environ["REAL2SIM_ASSETS"]) / "simready/nvidia" / rec["revision"]
    file = folder / rec["path"]
    node = G.Xform.Define(stage, path + "/Registration")
    matrix = np.eye(4)
    matrix[:3, :3] = Rotation.from_quat(reg["rotation_xyzw"]).as_matrix() * reg["scale"]
    matrix[:3, 3] = reg["translate_m"]
    node.AddTransformOp().Set(Gf.Matrix4d(*matrix.T.ravel().tolist()))
    root = stage.DefinePrim(path + "/Registration/Source")
    if not root.GetReferences().AddReference(str(file), rec["default_prim"]):
        raise ValueError("USD reference failed")
    for variant, choice in rec["variants"].items():
        if choice != "Disabled" or not root.GetVariantSet(variant).SetVariantSelection(
            choice
        ):
            raise ValueError("Conflicting physics variant")
    # Disabled simulation variants can still contribute generic USD Physics APIs.
    # Compose stronger local opinions, including inside model instances. Keep materials instanced.
    for _ in range(12):
        models = [
            p
            for p in Usd.PrimRange(root)
            if p.IsInstance() and not p.IsA(UsdShade.Material)
        ]
        if not models:
            break
        for p in models:
            p.SetInstanceable(False)
    for p in Usd.PrimRange(root):
        for schema in (P.RigidBodyAPI, P.CollisionAPI, P.MassAPI, P.MeshCollisionAPI):
            if p.HasAPI(schema):
                p.RemoveAPI(schema)
    print("ASSET", path, rec["id"], reg["scale"], flush=True)


def inspect(stage, scene, paths):
    report = {}
    alignment = json.loads((scene / "alignment.json").read_text())
    for name, item in instances(scene).items():
        path = paths[name]
        body = stage.GetPrimAtPath(path)
        obj = stage.GetPrimAtPath(path + "/Registration/Source")
        mats = []
        resources = set()
        points = []
        back = np.array(
            G.Xformable(body)
            .ComputeLocalToWorldTransform(Usd.TimeCode.Default())
            .GetInverse()
        )
        for prim in Usd.PrimRange(obj, Usd.TraverseInstanceProxies()):
            if prim.HasAPI(P.RigidBodyAPI) or prim.HasAPI(P.CollisionAPI):
                raise ValueError("Nested physics " + str(prim.GetPath()))
            if prim.IsA(G.Mesh):
                mesh = G.Mesh(prim)
                if mesh.ComputeVisibility() == "invisible":
                    continue
                mat, _ = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()
                if not mat:
                    raise ValueError("Missing native material " + name)
                mats.append(mat.GetPrim().GetName())
                m = (
                    np.array(mesh.ComputeLocalToWorldTransform(Usd.TimeCode.Default()))
                    @ back
                )
                points.append(
                    np.array(mesh.GetPointsAttr().Get()) @ m[:3, :3] + m[3, :3]
                )
            for a in prim.GetAttributes():
                if str(a.GetTypeName()) == "asset" and a.Get():
                    file = a.Get().resolvedPath
                    if not file:
                        raise ValueError("Unresolved USD dependency " + str(a.Get()))
                    resources.add(Path(file).name)
        verts = np.concatenate(points)
        bounds = np.stack([verts.min(0), verts.max(0)])
        err = float(abs(bounds - alignment[name]["visual_bounds_m"]).max())
        if (
            err > 1e-5
            or not mats
            or resources != {Path(f).name for f in item["usd"]["resources"]}
        ):
            raise ValueError(("USD registration failed", name, err, resources))
        report[name] = dict(
            id=item["usd"]["id"],
            materials=mats,
            resources=sorted(resources),
            error_m=err,
            bounds_m=bounds.tolist(),
        )
    return report
