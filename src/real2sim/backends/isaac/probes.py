"""Non-destructive PhysX diagnostics. Never used as training states."""

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom as G, UsdPhysics as P, UsdUtils
import omni.physics.tensors as tensors


def articulation(sim, arms, start, dt=0.002):
    result = {}
    ids = np.array([0], dtype="i")
    for i in range(500):
        for arm, _, targets in arms:
            cmd = targets[:1].copy()
            if i < 250:
                cmd[0, 0] += 0.024
            arm.set_dof_position_targets(cmd, ids)
        sim.simulate(dt, start + i * dt)
        sim.fetch_results()
        if i in (249, 499):
            for side, (arm, _, targets) in zip(("left", "right"), arms):
                err = arm.get_dof_positions()[0] - targets[0]
                result.setdefault(side, {})[
                    "travel_rad" if i == 249 else "return_error_rad"
                ] = float(err[0] if i == 249 else np.max(np.abs(err)))
    print("PROBE X5", result, flush=True)
    return result


def cavities(sim, src, descriptions, dt=0.002):
    # Copy actual cooked-shape definitions to an isolated test bench. Keep the production scene unchanged.
    sim.detach_stage()
    dst = Usd.Stage.CreateInMemory()
    G.SetStageMetersPerUnit(dst, 1.0)
    G.SetStageUpAxis(dst, G.Tokens.z)
    for path in ["/Physics", "/Materials"]:
        if not Sdf.CopySpec(
            src.GetPrimAtPath(path).GetPrimStack()[0].layer,
            path,
            dst.GetRootLayer(),
            path,
        ):
            raise ValueError("Failed to copy " + path)
    if dt != 0.002:
        from pxr import PhysxSchema

        phys = PhysxSchema.PhysxSceneAPI.Apply(dst.GetPrimAtPath("/Physics"))
        phys.CreateTimeStepsPerSecondAttr(round(1 / dt))
        phys.CreateBounceThresholdAttr(0.5)
        phys.CreateFrictionOffsetThresholdAttr(0.04)
        phys.CreateFrictionCorrelationDistanceAttr(0.025)
    radii = {}
    for col, (name, c) in enumerate(descriptions.items()):
        frame = G.Xform.Define(dst, "/Bench/" + name)
        frame.AddTranslateOp().Set(Gf.Vec3d(col * 0.5, 0, 0))
        children = src.GetPrimAtPath("/Props/" + name).GetChildren()
        shapes = [p for p in children if p.HasAPI(P.CollisionAPI)]
        if not shapes:
            raise ValueError(name + " has no collision shapes")
        for p in shapes:
            if not Sdf.CopySpec(
                p.GetPrimStack()[0].layer,
                p.GetPath(),
                dst.GetRootLayer(),
                frame.GetPath().AppendChild(p.GetName()),
            ):
                raise ValueError("Missing collision shape")
        radius = min(0.018, c["radius_m"] * 0.45)
        radii[name] = radius
        ball = G.Sphere.Define(dst, "/Balls/" + name)
        ball.CreateRadiusAttr(radius)
        ball.AddTranslateOp().Set(
            Gf.Vec3d(col * 0.5, 0, c["height_m"] + radius + 0.035)
        )
        P.CollisionAPI.Apply(ball.GetPrim())
        P.RigidBodyAPI.Apply(ball.GetPrim())
        P.MassAPI.Apply(ball.GetPrim()).CreateMassAttr(0.016)
    ident = UsdUtils.StageCache.Get().Insert(dst).ToLongInt()
    if not sim.attach_stage(ident):
        raise RuntimeError("Bench attach failed")
    sim.simulate(0.00001, 0.0)
    sim.fetch_results()
    view = tensors.create_simulation_view("numpy", ident)
    view.set_subspace_roots("/")
    balls = view.create_rigid_body_view("/Balls/*")
    names = [p.rsplit("/", 1)[1] for p in balls.prim_paths]
    if set(names) != set(descriptions):
        raise ValueError("Probe body mismatch")
    trace = []
    for i in range(round(0.9 / dt)):
        sim.simulate(dt, i * dt)
        sim.fetch_results()
        trace.append(balls.get_transforms()[:, :3].copy())
    result = {}
    for j, name in enumerate(names):
        xyz = np.array(trace)[:, j]
        result[name] = dict(
            radius_m=radii[name],
            bottom_m=float(xyz[-1, 2] - radii[name]),
            drop_m=float(xyz[0, 2] - xyz[-1, 2]),
            tail_range_m=float(np.ptp(xyz[-round(0.1 / dt) :, 2])),
            side_m=float(np.linalg.norm(xyz[-1, :2] - xyz[0, :2])),
        )
    print("PROBE cavities", result, flush=True)
    return result
