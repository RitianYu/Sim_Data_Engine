"""Compose the native X5 parent without inherited furniture or ghost colliders."""

from pathlib import Path
import json, numpy as np
from pxr import (
    Usd,
    UsdGeom as G,
    UsdPhysics as P,
    UsdShade as M,
    PhysxSchema as X,
    Gf,
    Vt,
)


def strip(st, replace):
    # Original lounge was batched by material. Restrict edits to full triangles in the furniture envelope.
    stats = {}
    for p in st.GetPrimAtPath("/Kitchen/world").GetChildren():
        if not p.IsA(G.Mesh):
            continue
        if not replace and p.GetName() == "Visual0":
            continue
        m = G.Mesh(p)
        pts = np.asarray(m.GetPointsAttr().Get())
        local = (
            (np.abs(pts[:, 0]) < 0.755)
            & (np.abs(pts[:, 1]) < 0.51)
            & (pts[:, 2] > 0.0 - 1e-5)
            & (pts[:, 2] < 0.92)
        )
        if not local.any() or pts[local, 2].max() < 0.001:
            continue
        if not replace:
            local &= pts[:, 2] > 0.721
        idx = np.asarray(m.GetFaceVertexIndicesAttr().Get()).reshape(-1, 3)
        mask = local[idx]
        if not np.all(mask.all(1) == mask.any(1)):
            raise ValueError("Mesh crosses removal volume " + str(p.GetPath()))
        keep = ~mask.all(1)
        if keep.all():
            continue
        stats[p.GetName()] = int((~keep).sum())
        if keep.any():
            normals = np.asarray(m.GetNormalsAttr().Get()).reshape(-1, 3, 3)
            m.GetNormalsAttr().Set(
                Vt.Vec3fArray.FromNumpy(
                    np.ascontiguousarray(normals[keep].reshape(-1, 3))
                )
            )
            m.GetFaceVertexCountsAttr().Set([3] * int(keep.sum()))
            m.GetFaceVertexIndicesAttr().Set(Vt.IntArray.FromNumpy(idx[keep].flatten()))
        else:
            p.SetActive(False)
    if replace and "Visual0" not in stats:
        raise ValueError("Expected lounge table")
    return stats


def proxy(stage, g, i):
    shape = g["shape"]
    path = (
        f"/Table/Board{i}/table" if shape == "prism" else f"/Table/Frame{i}/structure"
    )
    if shape == "prism":
        xy = g["polygon"]
        n = len(xy)
        h = g["z"]
        t = g["thickness"]
        a = np.array(xy)
        if n == 4:
            obj = G.Cube.Define(stage, path)
            obj.CreateSizeAttr(2.0)
            obj.AddTranslateOp().Set(Gf.Vec3d(*a.mean(0), h - t / 2))
            obj.AddScaleOp().Set(Gf.Vec3f(*map(float, np.ptp(a, axis=0) / 2), t / 2))
        else:
            obj = G.Mesh.Define(stage, path)
            # Fan only from an interior point that sees every boundary edge.
            center = np.array([-0.25, -0.05]) if n == 6 else np.mean(a, 0)
            d = a - center
            e = np.roll(d, -1, 0)
            if np.min(d[:, 0] * e[:, 1] - d[:, 1] * e[:, 0]) <= 0:
                raise ValueError("Invalid fan center")
            pts = [(x, y, z) for z in (h, h - t) for x, y in xy] + [
                (*center, h),
                (*center, h - t),
            ]
            idx = []
            for j in range(n):
                k = (j + 1) % n
                idx.extend(
                    [2 * n, j, k, 2 * n + 1, k + n, j + n, j, j + n, k + n, j, k + n, k]
                )
            obj.CreatePointsAttr(pts)
            obj.CreateFaceVertexIndicesAttr(idx)
            obj.CreateFaceVertexCountsAttr([3] * (len(idx) // 3))
            obj.CreateSubdivisionSchemeAttr("none")
            P.MeshCollisionAPI.Apply(obj.GetPrim()).CreateApproximationAttr("none")
    else:
        v = g["size_m"]
        if shape == "box":
            obj = G.Cube.Define(stage, path)
            obj.CreateSizeAttr(2.0)
        else:
            obj = G.Cylinder.Define(stage, path)
            obj.CreateRadiusAttr(v[0])
            obj.CreateHeightAttr(v[1] * 2)
            obj.CreateAxisAttr("Z")
        obj.AddTranslateOp().Set(Gf.Vec3d(*g["pos_m"]))
        if shape == "box":
            obj.AddScaleOp().Set(Gf.Vec3f(*v))
    p = obj.GetPrim()
    P.CollisionAPI.Apply(p)
    api = X.PhysxCollisionAPI.Apply(p)
    api.CreateContactOffsetAttr(0.0006)
    api.CreateRestOffsetAttr(0.0)
    M.MaterialBindingAPI.Apply(p).Bind(
        M.Material.Get(stage, "/Materials/contact_0"), materialPurpose="physics"
    )
    obj.CreateVisibilityAttr("invisible")


def compose(folder, meta, spec):
    target = folder / "scene/candidate.usdc"
    st = Usd.Stage.CreateNew(str(target))
    G.SetStageMetersPerUnit(st, 1.0)
    G.SetStageUpAxis(st, "Z")
    st.GetRootLayer().subLayerPaths = [str(Path(meta["parent"]) / "scene/ready.usdc")]
    change = bool(meta["packages"]) or "fixture" in meta
    fresh = meta.get("world") is not None
    report = dict(stripped={} if fresh else strip(st, change))
    if "rig" in meta:
        import stand_usd

        report["stand"] = stand_usd.install(st, meta["rig"])
        if not change:
            stand_usd.shift(st, "/Kitchen/world", (0, 0.12, 0))
            t = st.GetPrimAtPath("/Table/table").GetAttribute("xformOp:translate")
            t.Set(Gf.Vec3d(0, 0.12, 0.7055))
    if meta.get("x5_finish") == "coated":
        import x5_finish

        report["x5_finish"] = x5_finish.apply(st, target.parent)
    if fresh:
        import studio_usd

        report["environment"] = studio_usd.create(st, folder, meta, spec)
    if change:
        st.OverridePrim("/Table/table").SetActive(False)
        for key, source in meta["packages"].items():
            path = Path(source) / "visual.usdc"
            asset = Usd.Stage.Open(str(path))
            if (
                not asset.GetDefaultPrim()
                or G.GetStageMetersPerUnit(asset) != 1
                or G.GetStageUpAxis(asset) != "Z"
            ):
                raise ValueError("Incompatible asset")
            for prim in asset.Traverse():
                tex = prim.GetAttribute("inputs:file")
                if tex and not tex.Get().resolvedPath:
                    raise ValueError("Broken texture")
            node = st.DefinePrim("/Furniture/" + key, "Xform")
            if not node.GetReferences().AddReference(str(path)):
                raise ValueError("Missing reference")
            if not any(p.IsA(G.Mesh) for p in Usd.PrimRange(node)):
                raise ValueError("Empty package")
        shapes = json.loads((folder / "scene/physics_spec.json").read_text())["assets"][
            "table"
        ]["colliders"]
        drawer = meta.get("fixture", {}).get("drawer")
        skip = set()
        if drawer:
            import sliding_tray

            skip = sliding_tray.install(st, shapes, drawer)
        for i, g in enumerate(shapes):
            if i not in skip:
                proxy(st, g, i)
        if st.GetPrimAtPath("/Table/table").IsActive():
            raise ValueError("Old table collider")
    for name, row in spec["instances"].items():
        if name == "table":
            continue
        p = st.GetPrimAtPath("/Props/" + name)
        p.GetAttribute("xformOp:translate").Set(Gf.Vec3d(*row["position_m"]))
        q = row["quat_wxyz"]
        p.GetAttribute("xformOp:orient").Set(Gf.Quatf(q[0], Gf.Vec3f(*q[1:])))
    if "variation" in meta:
        from variation_usd import apply
        report["variation"]=apply(st,folder,meta)
    report["cameras"] = sum(p.IsA(G.Camera) for p in st.Traverse())
    report["boards"] = sum(
        p.GetName() == "table" and p.HasAPI(P.CollisionAPI) for p in st.Traverse()
    )
    if report["cameras"] != 3 or report["boards"] != len(meta["panels"]) - int(
        bool(meta.get("fixture", {}).get("drawer"))
    ):
        raise ValueError(report)
    st.GetRootLayer().Save()
    return report
