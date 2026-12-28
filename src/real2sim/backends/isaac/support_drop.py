"""Reopen published USD in a fresh simulator. Isolate support geometry for drop tests."""

from pathlib import Path
import json, sys, os, traceback
from kit import start, SLOT

root = Path(sys.argv[2])
app = start("PathTracing")


def test(k):
    folder = root / k
    src = folder / "scene/ready.usdc"
    base = Usd.Stage.Open(str(src))
    assert sum(p.IsA(G.Camera) for p in base.Traverse()) == 3
    assert sum(p.HasAPI(P.ArticulationRootAPI) for p in base.Traverse()) == 2
    bounds = G.BBoxCache(Usd.TimeCode.Default(), [G.Tokens.default_, G.Tokens.render])
    desc = json.loads((folder / "support.json").read_text())
    panels = desc["panels"]
    points = {}
    levels = {}
    for side, panel in enumerate(panels):
        path = (
            "/Kitchen/world/Visual0"
            if k == "walnut"
            else "/Furniture/" + k + "/" + panel["id"]
        )
        prim = base.GetPrimAtPath(path)
        if not prim:
            raise RuntimeError(path)
        box = bounds.ComputeWorldBound(prim).ComputeAlignedRange()
        z = box.GetMax()[2]
        assert abs(z - panel["z"]) < 0.0001, (k, z, panel)
        levels[panel["id"]] = z
    spec = json.loads((folder / "scene_spec.json").read_text())
    for name in ("fruit_bowl", "empty_bowl", "pencil_cup", "blue_mug"):
        obj = spec["instances"][name]
        x, y, _ = obj["position_m"]
        points[name] = [x, y, levels[spec["variation"]["panels"][name]]]
    points["outside"] = [
        *{
            "walnut": [0.81, 0.17],
            "glass_round": [0.61, -0.23],
            "marble_oval": [0.66, -0.29],
            "corner_desk": [0.42, 0.37],
            "live_edge": [-0.72, -0.36],
            "split_level": [0.725, 0.21],
        }[k],
        None,
    ]
    stage = Usd.Stage.CreateInMemory()
    G.SetStageUpAxis(stage, "Z")
    G.SetStageMetersPerUnit(stage, 1.0)
    stage.GetRootLayer().subLayerPaths = [str(src)]
    for prim in ["/World", "/Props"]:
        stage.OverridePrim(prim).SetActive(False)
    for name, (x, y, z) in points.items():
        obj = G.Sphere.Define(stage, "/Balls/" + name)
        obj.CreateRadiusAttr(0.012)
        obj.AddTranslateOp().Set(Gf.Vec3d(x, y, 0.884))
        P.CollisionAPI.Apply(obj.GetPrim())
        P.RigidBodyAPI.Apply(obj.GetPrim())
        P.MassAPI.Apply(obj.GetPrim()).CreateMassAttr(0.016)
    cache = UsdUtils.StageCache.Get()
    ident = cache.Insert(stage)
    assert sim.attach_stage(ident.ToLongInt())
    sim.simulate(0.00001, 0.0)
    sim.fetch_results()
    view = tensors.create_simulation_view("numpy", ident.ToLongInt())
    view.set_subspace_roots("/")
    balls = view.create_rigid_body_view("/Balls/*")
    paths = [p.split("/")[-1] for p in balls.prim_paths]
    assert sorted(paths) == sorted(points)
    data = []
    for i in range(160):
        sim.simulate(0.004, i * 0.004)
        sim.fetch_results()
        data.append(balls.get_transforms()[:, 2].copy())
        if i == 0:
            print("STEP", k, 1, data[-1], flush=True)
    del balls, view
    sim.detach_stage()
    cache.Erase(ident)
    np.savez_compressed(
        SLOT / (k + ".npz"), heights=np.array(data), names=np.array(paths)
    )
    result = {}
    for j, n in enumerate(paths):
        z = points[n][2]
        bottom = float(data[-1][j] - 0.012)
        if z is None:
            assert bottom < 0.35, (n, bottom)
        else:
            assert (
                abs(bottom - z) < 0.001 and np.ptp(np.asarray(data)[-25:, j]) < 0.001
            ), (n, bottom, z)
        result[n] = dict(expected=z, observed=bottom)
    return result


def slide(k, override):
    # Paired controls change the board coefficient only in an anonymous layer.
    folder = root / k
    st = Usd.Stage.CreateInMemory()
    G.SetStageUpAxis(st, "Z")
    G.SetStageMetersPerUnit(st, 1.0)
    st.GetRootLayer().subLayerPaths = [str(folder / "scene/ready.usdc")]
    for path in ["/World", "/Props"]:
        st.OverridePrim(path).SetActive(False)
    src = st.GetPrimAtPath("/Materials/contact_0")
    for token in ["physics:staticFriction", "physics:dynamicFriction"]:
        attr = src.GetAttribute(token)
        if abs(attr.Get() - 0.65) > 0.0001:
            raise ValueError(token)
        if override is not None:
            attr.Set(override)
    mat = M.Material.Define(st, "/BlockFriction")
    ma = P.MaterialAPI.Apply(mat.GetPrim())
    ma.CreateStaticFrictionAttr(0.35)
    ma.CreateDynamicFrictionAttr(0.35)
    ma.CreateRestitutionAttr(0.0)
    surface = json.loads((folder / "support.json").read_text())["panels"][0]
    z = surface["z"]
    block = G.Cube.Define(st, "/Probe/cube")
    block.CreateSizeAttr(1.0)
    block.AddTranslateOp().Set(Gf.Vec3d(-0.22, -0.068, z + 0.0151))
    block.AddScaleOp().Set(Gf.Vec3f(0.072, 0.056, 0.03))
    obj = block.GetPrim()
    M.MaterialBindingAPI.Apply(obj).Bind(mat, materialPurpose="physics")
    P.CollisionAPI.Apply(obj)
    X.PhysxCollisionAPI.Apply(obj).CreateContactOffsetAttr(0.0006)
    rb = P.RigidBodyAPI.Apply(obj)
    rb.CreateVelocityAttr(Gf.Vec3f(0.65, 0.0, 0.0))
    P.MassAPI.Apply(obj).CreateMassAttr(0.15)
    cache = UsdUtils.StageCache.Get()
    ident = cache.Insert(st)
    assert sim.attach_stage(ident.ToLongInt())
    sim.simulate(0.00001, 0.0)
    sim.fetch_results()
    view = tensors.create_simulation_view("numpy", ident.ToLongInt())
    view.set_subspace_roots("/")
    cube = view.create_rigid_body_view("/Probe/*")
    x = []
    for i in range(120):
        sim.simulate(0.004, i * 0.004)
        sim.fetch_results()
        x.append(cube.get_transforms()[0, :3].copy())
    del cube, view
    sim.detach_stage()
    cache.Erase(ident)
    np.save(SLOT / (k + "-slide-" + str(override) + ".npy"), np.asarray(x))
    if abs(x[-1][2] - z - 0.015) > 0.001:
        raise ValueError("Dropped cube")
    return float((x[-1][0] + 0.22) * 1000)


try:
    from pxr import (
        Usd,
        UsdUtils,
        UsdGeom as G,
        UsdPhysics as P,
        Gf,
        UsdShade as M,
        PhysxSchema as X,
    )
    import omni.physx, omni.physics.tensors as tensors, numpy as np

    sim = omni.physx.get_physx_simulation_interface()
    report = {}
    for k in json.loads((root / "collection.json").read_text())["accepted"]:
        report[k] = test(k)
        print("CHECKED", k, report[k], flush=True)
        report[k]["slide_mm"] = {str(v): slide(k, v) for v in (None, 0.1, 1.0)}
        print("SLIDE", k, report[k]["slide_mm"], flush=True)
    (SLOT / "complete.json").write_text(json.dumps(report, indent=2))
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
os._exit(0)
