"""Compose a sparse OpenUSD layer above one immutable base and simulate it."""

import json, sys, traceback
from pathlib import Path
from kit import SLOT, start

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


def substitute(stage, name, record):
    """Import only the registered asset root. Author no stronger opinions on shared materials."""
    from pxr import Sdf

    origin = Usd.Stage.Open(str(Path(record["episode"]) / "scene/ready.usdc"))
    layer = stage.GetRootLayer()
    path = "/Props/" + name
    current = stage.GetPrimAtPath(path)
    source = origin.GetPrimAtPath(path)
    if not source.GetChild("Registration") or current.GetChild("Registration"):
        raise ValueError("Expected procedural to native")
    obsolete = {p.GetName() for p in current.GetChildren()} - {
        p.GetName() for p in source.GetChildren()
    }
    Sdf.CreatePrimInLayer(layer, "/Props")
    stage.DefinePrim("/Overrides", "Scope")
    if not Sdf.CopySpec(origin.GetRootLayer(), path, layer, path):
        raise RuntimeError("Asset override failed")
    for key in obsolete:
        stage.OverridePrim(path + "/" + key).SetActive(False)
    current = stage.GetPrimAtPath(path)
    if set(p.GetName() for p in current.GetChildren()) != set(
        p.GetName() for p in source.GetChildren()
    ):
        raise ValueError("Extra render or collision shapes")
    for shape in current.GetChildren():
        if shape.HasAPI(P.CollisionAPI):
            rel = shape.GetRelationship("material:binding:physics")
            (material,) = rel.GetTargets()
            replacement = Sdf.Path("/Overrides/" + name + "_" + material.name)
            if not stage.GetPrimAtPath(replacement):
                if not Sdf.CopySpec(
                    origin.GetRootLayer(), material, layer, replacement
                ):
                    raise ValueError("Missing physical material")
            rel.SetTargets([replacement])
    print("SUBSTITUTE", name, record["asset_version"], flush=True)


def compose(p, parent, recipe):
    scene = p / "scene"
    usd = scene / "candidate.usdc"
    stage = Usd.Stage.CreateNew(str(usd))
    layer = stage.GetRootLayer()
    layer.subLayerPaths = [str(parent / "scene/ready.usdc")]
    G.SetStageUpAxis(stage, "Z")
    G.SetStageMetersPerUnit(stage, 1.0)
    for key, record in recipe.get("donors", {}).items():
        substitute(stage, key, record)
    for key, obj in recipe["instances"].items():
        if key == "table":
            continue
        prim = stage.GetPrimAtPath("/Props/" + key)
        if not prim or not prim.HasAPI(P.RigidBodyAPI):
            raise ValueError("No rigid body " + key)
        prim.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*obj["position_m"]))
        prim.GetAttribute("xformOp:orient").Set(physics.q(obj["quat_wxyz"]))
    look = recipe["variation"]["look"]
    batch = json.loads((parent / "scene/materials.json").read_text())
    for i, (_, kind, *_) in enumerate(batch["lights"]):
        light = stage.GetPrimAtPath("/Kitchen/Light" + str(i))
        power = light.GetAttribute("inputs:intensity")
        power.Set(power.Get() * look["sun" if kind == "SUN" else "fill"])
    for mat, color in look["colors"].items():
        idx = list(batch["mats"]).index(mat)
        surface = stage.GetPrimAtPath("/Kitchen/Looks/Mat" + str(idx) + "/Surface")
        if not surface.GetAttribute("inputs:diffuseColor").Set(Gf.Vec3f(*color)):
            raise ValueError("Cannot apply color")
    layer.Save()
    return stage


def run(p, parent):
    scene = p / "scene"
    dst = scene / "settle"
    recipe = json.loads((p / "scene_spec.json").read_text())
    stage = compose(p, parent, recipe)
    paths = {
        prim.GetName(): str(prim.GetPath())
        for prim in stage.Traverse()
        if prim.HasAPI(P.RigidBodyAPI)
    }
    names = json.loads((scene / "bodies.json").read_text())
    if set(paths) != set(names[2:]):
        raise ValueError("Body inventory mismatch")
    from visual import matrices

    initial = matrices(dict(np.load(scene / "initial.npz")), 0)
    for i, key in enumerate(names[20:], 20):
        M = G.Xformable(stage.GetPrimAtPath(paths[key])).ComputeLocalToWorldTransform(
            Usd.TimeCode.Default()
        )
        actual = np.asarray(M).T
        # Gf decomposes float USD rotations with acos, ill-conditioned near identity.
        # Validate the original quaternion directly, in addition to the world matrix.
        orient = stage.GetPrimAtPath(paths[key]).GetAttribute("xformOp:orient").Get()
        q = np.array([orient.GetReal(), *orient.GetImaginary()])
        expected = np.array(recipe["instances"][key]["quat_wxyz"])
        if (
            abs(actual[:3, 3] - initial[i, :3, 3]).max() > 1e-6
            or abs(actual[:3, :3] - initial[i, :3, :3]).max() > 1e-5
            or abs(q - expected).max() > 6e-8
        ):
            raise ValueError(("Authored pose mismatch", key, actual, initial[i]))
    report = native.inspect(stage, scene, paths)
    (dst / "native.json").write_text(json.dumps(report, indent=2))
    try:
        physics.run(scene, None, dst, None, composed_stage=stage)
    finally:
        omni.physx.get_physx_simulation_interface().detach_stage()
    raw = dict(np.load(dst / "raw.npz"))
    start = dict(np.load(scene / "initial.npz"))
    # After contact initialization PhysX can resolve a few hundredths of a millimetre.
    if (
        abs(raw["xpos"][0, 20:] - start["xpos"][0, 20:]).max() > 1e-4
        or np.abs(
            1 - np.abs((raw["xquat"][0, 20:] * start["xquat"][0, 20:]).sum(-1))
        ).max()
        > 1e-5
    ):
        raise ValueError("Composed pose drift")
    return float(raw["seconds"])


root = Path(sys.argv[1])
parent = Path(sys.argv[2])
app = start("PathTracing")
try:
    import numpy as np, omni.physx, physics
    from real2sim.backends.isaac import native
    from pxr import Usd, UsdGeom as G, UsdPhysics as P, Gf

    result = {}
    for key in sys.argv[3:]:
        print("BEGIN", key, flush=True)
        result[key] = run(root / key, parent)
        print("DONE", key, result[key], flush=True)
    (SLOT / "complete.json").write_text(json.dumps(result))
except BaseException:
    traceback.print_exc()
    raise
finally:
    app.close()
