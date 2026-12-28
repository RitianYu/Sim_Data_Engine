"""Isolated limit and return test for single-DOF, fixed-base driven props in SI stages."""

import json, sys, traceback
from pathlib import Path
from kit import SLOT, start


def fixture():
    stage = Usd.Stage.CreateInMemory()
    G.SetStageUpAxis(stage, "Z")
    G.SetStageMetersPerUnit(stage, 1.0)
    scene = P.Scene.Define(stage, "/Physics")
    X.PhysxSceneAPI.Apply(scene.GetPrim()).CreateEnableGPUDynamicsAttr(False)
    for path, x, angular in (("/Door", 0.0, True), ("/Drawer", 1.0, False)):
        root = G.Xform.Define(stage, path)
        P.ArticulationRootAPI.Apply(root.GetPrim())
        base = G.Xform.Define(stage, path + "/base")
        base.AddTranslateOp().Set(Gf.Vec3d(x, 0.0, 0.5))
        P.RigidBodyAPI.Apply(base.GetPrim())
        P.MassAPI.Apply(base.GetPrim()).CreateMassAttr(2.0)
        anchor = P.FixedJoint.Define(stage, path + "/anchor")
        anchor.CreateBody1Rel().SetTargets([base.GetPath()])
        anchor.CreateLocalPos0Attr(Gf.Vec3f(x, 0.0, 0.5))
        link = G.Cube.Define(stage, path + "/panel")
        link.CreateSizeAttr(1.0)
        link.AddTranslateOp().Set(Gf.Vec3d(x + 0.15, 0.0, 0.5))
        link.AddScaleOp().Set(Gf.Vec3f(0.3, 0.025, 0.25))
        P.CollisionAPI.Apply(link.GetPrim())
        P.RigidBodyAPI.Apply(link.GetPrim())
        P.MassAPI.Apply(link.GetPrim()).CreateMassAttr(0.5)
        joint = (P.RevoluteJoint if angular else P.PrismaticJoint).Define(
            stage, path + "/motion"
        )
        joint.CreateBody0Rel().SetTargets([base.GetPath()])
        joint.CreateBody1Rel().SetTargets([link.GetPath()])
        joint.CreateLocalPos1Attr(Gf.Vec3f(-0.15, 0.0, 0.0))
        joint.CreateAxisAttr("Z" if angular else "X")
        joint.CreateLowerLimitAttr(0.0)
        joint.CreateUpperLimitAttr(60.0 if angular else 0.12)
        drive = P.DriveAPI.Apply(joint.GetPrim(), "angular" if angular else "linear")
        drive.CreateTypeAttr("force")
        drive.CreateStiffnessAttr(0.25 if angular else 400.0)
        drive.CreateDampingAttr(0.02 if angular else 30.0)
        drive.CreateMaxForceAttr(60.0)
        drive.CreateTargetPositionAttr(0.0)
    dest = SLOT / "fixture.usda"
    stage.GetRootLayer().Export(str(dest))
    return dest


def evaluate(stage, sim):
    if G.GetStageUpAxis(stage) != "Z" or G.GetStageMetersPerUnit(stage) != 1.0:
        raise ValueError("Expected a Z-up SI stage")
    specs = {}
    for prim in stage.Traverse():
        if not prim.HasAPI(P.ArticulationRootAPI):
            continue
        (joint,) = [
            p
            for p in Usd.PrimRange(prim)
            if p.IsA(P.PrismaticJoint) or p.IsA(P.RevoluteJoint)
        ]
        angular = joint.IsA(P.RevoluteJoint)
        limits = np.array(
            [
                joint.GetAttribute("physics:" + side + "Limit").Get()
                for side in ["lower", "upper"]
            ],
            float,
        )
        lo, hi = np.radians(limits) if angular else limits
        if not np.isfinite(limits).all() or hi - lo < 0.01:
            raise ValueError("Bad limits")
        specs[str(prim.GetPath())] = (float(lo), float(hi), "rad" if angular else "m")
    if not specs:
        raise ValueError("Expected driven props")
    ident = UsdUtils.StageCache.Get().Insert(stage).ToLongInt()
    if not sim.attach_stage(ident):
        raise ValueError("Bad stage")
    sim.simulate(0.00001, 0.0)
    sim.fetch_results()
    view = tensors.create_simulation_view("numpy", ident)
    view.set_subspace_roots("/")
    arms = {k: view.create_articulation_view(k) for k in specs}
    traces = {k: [] for k in specs}
    for i in range(1500):
        if i % 500 == 0:
            for k, (lo, hi, _) in specs.items():
                t = lo + (hi - lo) * [0.5, 1.1, -0.1][i // 500]
                arms[k].set_dof_position_targets(
                    np.array([[t]], "f"), np.array([0], "i")
                )
        sim.simulate(0.002, i * 0.002)
        sim.fetch_results()
        for k, a in arms.items():
            traces[k].append(float(a.get_dof_positions()[0, 0]))
        if i in (0, 499, 999, 1499):
            print("STEP", i + 1, {k: t[-1] for k, t in traces.items()}, flush=True)
    np.savez(SLOT / "joint_traces.npz", **{k.lstrip("/"): t for k, t in traces.items()})
    result = {}
    for k, (lo, hi, unit) in specs.items():
        v = np.array(traces[k])
        positions = v[499::500]
        tol = min(0.01 * (hi - lo), 0.004 if unit == "rad" else 0.001)
        if not (
            np.isfinite(v).all()
            and v.min() >= lo - tol
            and v.max() <= hi + tol
            and np.max(abs(positions - [(lo + hi) / 2, hi, lo])) <= tol
        ):
            raise ValueError(("Stuck or missed limits", k, positions, v.min(), v.max()))
        result[k] = dict(
            unit=unit,
            limits=[lo, hi],
            midpoint_max_return=positions.tolist(),
            tolerance=tol,
        )
    return result


app = start("PathTracing")
try:
    import numpy as np
    import omni.physx
    import omni.physics.tensors as tensors
    from pxr import Usd, UsdUtils, Gf, UsdPhysics as P, UsdGeom as G, PhysxSchema as X

    sim = omni.physx.get_physx_simulation_interface()
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else fixture()
    result = evaluate(Usd.Stage.Open(str(path)), sim)
    (SLOT / "complete.json").write_text(
        json.dumps(dict(source=str(path), results=result), indent=2)
    )
except BaseException:
    traceback.print_exc()
    raise
finally:
    omni.physx.get_physx_simulation_interface().detach_stage()
    app.close()
