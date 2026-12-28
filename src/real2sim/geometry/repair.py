"""Diagnostic USD overlays. Never overwrite, publish or promote a frozen scene."""

import os
import sys
from pathlib import Path
from shutil import copyfile

import numpy as np
from pxr import Gf, Sdf, Usd, UsdPhysics
from pxr import UsdGeom as G

from real2sim.motion.io import read, write
from real2sim.pick_library import root as library_root

from . import rays, scene, usd
from .batch import source_state
from .fit import fit, flat_base


def replace(stage, path, parts):
    original = [u for u in usd.prims(stage, path) if u.HasAPI(UsdPhysics.CollisionAPI)]
    if len(original) != 1 or not (
        original[0].IsA(G.Cylinder) or original[0].IsA(G.Cube)
    ):
        raise ValueError("single primitive collision required")
    old = original[0]
    mat = old.GetRelationship("material:binding").GetTargets()
    attrs = [
        (a.GetName(), a.GetTypeName(), a.Get())
        for a in old.GetAuthoredAttributes()
        if str(a.GetName()).startswith(("physxCollision:", "physics:"))
    ]
    if not mat:
        raise ValueError("no physics material")
    old.SetActive(False)
    for part in parts:
        name = path + "/" + part["id"]
        if stage.GetPrimAtPath(name):
            raise ValueError("name collision")
        box = part["shape"] == "box"
        convex = part["shape"] == "convex"
        c = (G.Mesh if convex else G.Cube if box else G.Cylinder).Define(stage, name)
        p = c.GetPrim()
        p.SetMetadata(
            "apiSchemas",
            Sdf.TokenListOp.Create(
                prependedItems=[
                    "PhysicsCollisionAPI",
                    "PhysxCollisionAPI",
                    "MaterialBindingAPI",
                    *(["PhysicsMeshCollisionAPI"] if convex else []),
                ]
            ),
        )
        c.AddTranslateOp().Set(Gf.Vec3d(*part["pos_m"]))
        if convex:
            c.CreatePointsAttr([Gf.Vec3f(*v) for v in part["vertices_m"]])
            c.CreateFaceVertexCountsAttr([3] * len(part["faces"]))
            c.CreateFaceVertexIndicesAttr(
                np.asarray(part["faces"], np.int32).flatten().tolist()
            )
            c.CreateSubdivisionSchemeAttr("none")
            UsdPhysics.MeshCollisionAPI(p).CreateApproximationAttr("convexHull")
        elif box:
            c.CreateSizeAttr(2.0)
            c.AddScaleOp().Set(Gf.Vec3f(*part["size_m"]))
        else:
            c.CreateAxisAttr("Z")
            c.CreateRadiusAttr(part["size_m"][0])
            c.CreateHeightAttr(2 * part["size_m"][1])
        c.CreateVisibilityAttr("invisible")
        p.CreateRelationship("material:binding", False).SetTargets(mat)
        for key, typ, val in attrs:
            p.CreateAttribute(key, typ, False).Set(val)


def measured_drift(previous, source, target, parts):
    """Allow one flat-foot retry for a target that actually moved while settling."""
    cfg = read(previous / "session.json")
    parent = read(Path(cfg["scene"]) / "revision.json")
    asset = read(source / "scene_spec.json")["instances"][target]["asset_id"]
    previous_parts = read(Path(cfg["scene"]) / "scene/physics_spec.json")["assets"][
        asset
    ]["colliders"]
    if (
        parent["source"] != str(source)
        or parent["target"] != target
        or not cfg.get("diagnostic_only")
        or previous_parts != parts
        or (previous / "turns").exists()
        or not (previous / "abort.json").is_file()
    ):
        raise ValueError("need a matching failed settling trial before any action")
    index = read(source / "scene/bodies.json").index(target)
    with (
        np.load(source / "scene/settle/raw.npz") as a,
        np.load(previous / "settle/states.npz") as b,
    ):
        if len(b["t"]) != 1501:
            raise ValueError("incomplete settling")
        delta = abs(b["xpos"][-1] - a["xpos"][-1]).max(axis=1)
    if (
        not np.isfinite(delta).all()
        or delta[index] <= 0.002
        or np.any(np.delete(delta, index)[20:] > 0.002)
    ):
        raise ValueError("drift not isolated to target")
    return float(delta[index] * 1000)


def repair(record, target, out, tolerance, previous=None, method="auto"):
    s = Path(record["source"]).resolve(strict=True)
    root = library_root()
    if s.parent != root / "scenes" or record["inputs"] != source_state(s):
        raise ValueError("invalid library source or stale inspection")
    if out.resolve().is_relative_to(
        Path(os.environ["REAL2SIM_ASSETS"]).resolve()
    ) or out.resolve().is_relative_to(root):
        raise ValueError("diagnostic output must be outside assets")
    obj = record["objects"][target]
    if obj["defects"] or not obj["eligible"] or obj["base"]["status"] != "near":
        raise ValueError("requires an intact, seated, eligible object")
    spec = read(s / "scene_spec.json")
    asset = spec["instances"][target]["asset_id"]
    if sum(v["asset_id"] == asset for v in spec["instances"].values()) != 1:
        raise ValueError("shared physics specification")
    path = "/Props/" + target
    base = s / "scene/ready.usdc"
    stage = usd.open_stage(base)
    skin = usd.mesh(stage, path)
    if usd.fingerprint(skin) != obj["geometry"]:
        raise ValueError("mesh changed")
    if method == "auto":
        from .auto import select

        parts, meta = select(stage, s, target, skin, tolerance)
    elif method == "radial":
        parts, meta = fit(rays.Rays(skin), tolerance)
        meta["method"] = "radial"
    else:
        raise ValueError("unknown repair method")
    if previous is not None:
        meta["previous_target_drift_mm"] = measured_drift(previous, s, target, parts)
        if parts[0]["shape"] == "convex":
            from .poly import stable_foot

            parts = stable_foot(parts)
        else:
            parts = flat_base(parts)
    meta["flat_base"] = previous is not None
    out.mkdir(parents=True)
    for fn in [
        "support.json",
        "scene_spec.json",
        "pick_inventory.json",
        "scene/assets.json",
        "scene/settle/raw.npz",
        "scene/initial.npz",
        "scene/bodies.json",
        "scene/calibration.json",
    ]:
        dest = out / fn
        dest.parent.mkdir(exist_ok=True, parents=True)
        copyfile(s / fn, dest)
    model = read(s / "scene/physics_spec.json")
    body = model["assets"][asset]
    body["colliders"] = parts
    body["sources"]["colliders"] = "geometry_fit_" + meta["method"]
    write(out / "scene/physics_spec.json", model)
    overlay = out / "scene/ready.usdc"
    revised = Usd.Stage.CreateNew(str(overlay))
    revised.GetRootLayer().subLayerPaths = [str(base)]
    G.SetStageMetersPerUnit(revised, 1.0)
    G.SetStageUpAxis(revised, "Z")
    replace(revised, path, parts)
    revised.GetRootLayer().Save()
    del revised
    actual = usd.primitives(usd.open_stage(overlay), path)

    for p, (kind, d, m) in zip(parts, actual, strict=True):
        if p["shape"] == "convex":
            if (
                kind != "convex"
                or not np.allclose(m, np.eye(4))
                or not np.array_equal(d[1], p["faces"])
                or not np.allclose(
                    d[0], 1000 * np.array(p["vertices_m"]), atol=0.0001, rtol=0
                )
            ):
                raise ValueError("exported hull differs from source")
            continue
        dims = np.array(p["size_m"]) * 1000
        if kind == "box":
            dims *= 2
        else:
            dims[1] *= 2
        if (
            kind != p["shape"]
            or not np.allclose(d, dims, atol=1e-4, rtol=0)
            or not np.allclose(m[:3, 3], np.array(p["pos_m"]) * 1000, atol=1e-4, rtol=0)
        ):
            raise ValueError("exported primitive transform mismatch")
    result = scene.run_scene(
        out, probe_assets=read(s / "scene/physics_spec.json")["assets"]
    )
    for k, v in result["objects"].items():
        original = record["objects"][k]
        if v["geometry"] != original["geometry"] or (
            k != target and v["collider"] != original["collider"]
        ):
            raise ValueError("unexpected change in scene")
    if source_state(s) != record["inputs"] or result["rig"] != record["rig"]:
        raise ValueError("source or gripper changed")
    current = result["objects"][target]
    write(out / "geometry.json", {"before": obj, "after": current})
    manifest = {
        "schema": 1,
        "id": record["id"],
        "source": str(s),
        "target": target,
        "diagnostic_only": True,
        "controls": "frozen pick inventory, reference settle only, re-settle before control",
        "source_files": record["inputs"],
        "material_and_inertial_priors_frozen": True,
        "fit": meta,
        "colliders": len(parts),
        "before": obj["endpoint"],
        "after": current["endpoint"],
    }
    write(out / "revision.json", manifest, exclusive=True)
    print(
        target,
        len(parts),
        obj["endpoint"]["worst_mm"],
        current["endpoint"]["worst_mm"],
        flush=True,
    )


if __name__ == "__main__":
    repair(
        read(Path(sys.argv[1])),
        sys.argv[2],
        Path(sys.argv[3]).resolve(),
        float(sys.argv[4]),
        Path(sys.argv[6]).resolve() if len(sys.argv) > 6 else None,
        sys.argv[5],
    )
