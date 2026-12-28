"""Read the authored USD and its PhysX variant without modifying vendor layers."""

from pathlib import Path
import sys, json
from kit import start, SLOT

root = Path(sys.argv[-1])
app = start("PathTracing")
try:
    import numpy as np
    from pxr import Usd, UsdGeom as G, UsdShade

    records = {}
    for file in sorted(root.glob("*/simready_usd/sm_*.usd*")):
        stage = Usd.Stage.Open(str(file))
        stage.SetEditTarget(stage.GetSessionLayer())
        obj = stage.GetDefaultPrim()
        variants = obj.GetVariantSets()
        names = variants.GetNames()
        print(
            "SOURCE", file.name, names, variants.GetAllVariantSelections(), flush=True
        )
        dim = G.GetStageMetersPerUnit(stage)
        if G.GetStageUpAxis(stage) != "Z":
            raise ValueError("Expected Z-up")
        variant = variants.GetVariantSet("PhysX")
        print("OPTIONS", variant.GetVariantNames(), flush=True)
        if (
            "Enabled" not in variant.GetVariantNames()
            or not variant.SetVariantSelection("Enabled")
        ):
            raise ValueError("Missing PhysX variant")
        phys = {}
        for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
            vals = {
                a.GetName(): str(a.Get())
                for a in prim.GetAttributes()
                if a.HasAuthoredValueOpinion()
                and a.GetName()
                in (
                    "physics:approximation",
                    "physics:mass",
                    "physics:staticFriction",
                    "physics:dynamicFriction",
                    "physics:restitution",
                    "physics:density",
                    "physics:rigidBodyEnabled",
                    "physics:collisionEnabled",
                )
            }
            if vals:
                phys[str(prim.GetPath())] = vals
        print("PHYSICS", phys, flush=True)
        for k in names:
            v = variants.GetVariantSet(k)
            if "Disabled" in v.GetVariantNames():
                v.SetVariantSelection("Disabled")
            else:
                v.BlockVariantSelection()
        pts = []
        materials = []
        resources = set()
        for p in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
            if p.IsA(G.Mesh):
                m = G.Mesh(p)
                if m.ComputeVisibility() == "invisible":
                    continue
                mat, _ = UsdShade.MaterialBindingAPI(p).ComputeBoundMaterial()
                materials.append(str(mat.GetPath()) if mat else None)
                t = np.asarray(m.ComputeLocalToWorldTransform(Usd.TimeCode.Default()))
                pts.append(np.asarray(m.GetPointsAttr().Get()) @ t[:3, :3] + t[3, :3])
            for a in p.GetAttributes():
                if str(a.GetTypeName()) == "asset" and a.Get():
                    path = a.Get().resolvedPath
                    if not path:
                        raise ValueError("Missing dependency " + str(a.Get()))
                    else:
                        resources.add(str(Path(path).relative_to(root)))
        points = np.concatenate(pts) * dim
        lo = points.min(0)
        hi = points.max(0)
        pts = points - (lo + hi) / 2
        pts[:, 2] -= pts[:, 2].min()
        ring = np.linalg.norm(pts[:, :2], axis=1)
        profile = []
        for h in range(10):
            subset = ring[
                (pts[:, 2] >= h * 0.1 * (hi - lo)[2])
                & (pts[:, 2] <= (h + 1) * 0.1 * (hi - lo)[2])
            ]
            if len(subset):
                profile.append(
                    [h, round(float(subset.min()), 4), round(float(subset.max()), 4)]
                )
        name = file.parents[1].name
        if name in records:
            raise ValueError("Ambiguous root USD " + name)
        records[name] = dict(
            path=str(file.relative_to(root)),
            default_prim=str(obj.GetPath()),
            meters_per_unit=dim,
            axis="Z",
            bounds_m=[lo.tolist(), hi.tolist()],
            physics=phys,
            materials=materials,
            resources=sorted(resources),
            radial_sections_m=profile,
            variants=variants.GetAllVariantSelections(),
        )
        print(
            "SHAPE",
            name,
            dim,
            lo,
            hi,
            hi - lo,
            materials,
            len(resources),
            profile,
            flush=True,
        )
        np.save(SLOT / (name + ".npy"), pts)
    (SLOT / "complete.json").write_text(json.dumps(records, indent=2))
except BaseException:
    import traceback

    traceback.print_exc()
    raise
finally:
    app.close()
