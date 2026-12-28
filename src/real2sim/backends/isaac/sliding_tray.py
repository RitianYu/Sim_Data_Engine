"""A pull-out support on a linear rail, initially fully open. No robot action."""

import numpy as np
from pxr import Gf, UsdGeom as G, UsdPhysics as P, UsdShade as M, PhysxSchema as X
from stand_usd import paint

BODY = "/Slide/table"
RAIL = "/Slide/rail"


def install(stage, shapes, drawer):
    index = next(i for i, p in enumerate(shapes) if p["id"] == drawer["panel"])
    panel = shapes[index]
    ring = np.asarray(panel["polygon"])
    center = np.r_[ring.mean(0), panel["z"] - panel["thickness"] / 2]
    half = np.r_[np.ptp(ring, axis=0), panel["thickness"]] / 2
    assembly = G.Xform.Define(stage, BODY)
    assembly.AddTranslateOp().Set(Gf.Vec3d(*center))
    body = assembly.GetPrim()
    P.RigidBodyAPI.Apply(body)
    X.PhysxRigidBodyAPI.Apply(body).CreateSleepThresholdAttr(0.0)
    X.PhysxContactReportAPI.Apply(body).CreateThresholdAttr(0.0)
    P.MassAPI.Apply(body).CreateMassAttr(2.1)
    oak = paint(stage, "drawer_maple", (0.57, 0.335, 0.158), 0, 0.42)
    walnut = paint(stage, "drawer_walnut", (0.20, 0.089, 0.041), 0, 0.43)
    metal = paint(stage, "drawer_metal", (0.62, 0.42, 0.18), 0.83, 0.25)
    for mat in (oak, walnut, metal):
        surface = P.MaterialAPI.Apply(mat.GetPrim())
        surface.CreateStaticFrictionAttr(0.65)
        surface.CreateDynamicFrictionAttr(0.55)
        surface.CreateRestitutionAttr(0.0)

    def part(name, pos, dims, material):
        block = G.Cube.Define(stage, BODY + "/" + name)
        block.CreateSizeAttr(2.0)
        block.AddTranslateOp().Set(Gf.Vec3d(*pos))
        block.AddScaleOp().Set(Gf.Vec3f(*dims))
        prim = block.GetPrim()
        P.CollisionAPI.Apply(prim)
        X.PhysxCollisionAPI.Apply(prim).CreateContactOffsetAttr(0.0006)
        M.MaterialBindingAPI.Apply(prim).Bind(material)

    part("deck", (0, 0, 0), half, oak)
    # The fixture builder appends the four walls and handle after the fixed frame.
    for g, name, mat in zip(
        shapes[-5:],
        ("left", "right", "front", "back", "handle"),
        (oak, oak, walnut, oak, metal),
        strict=True,
    ):
        part(name, np.array(g["pos_m"]) - center, g["size_m"], mat)
    joint = P.PrismaticJoint.Define(stage, RAIL)
    joint.CreateBody1Rel().SetTargets([body.GetPath()])
    joint.CreateAxisAttr("Y")
    joint.CreateLocalPos0Attr(Gf.Vec3f(*center))
    joint.CreateLocalPos1Attr(Gf.Vec3f(0))
    joint.CreateLowerLimitAttr(0.0)
    joint.CreateUpperLimitAttr(drawer["travel_m"])
    drive = P.DriveAPI.Apply(joint.GetPrim(), "linear")
    drive.CreateTypeAttr("force")
    drive.CreateStiffnessAttr(1500.0)
    drive.CreateDampingAttr(130.0)
    drive.CreateMaxForceAttr(80.0)
    drive.CreateTargetPositionAttr(0.0)
    return {index, *range(len(shapes) - 5, len(shapes))}


def probe(stage, sim, view, drawer, props, instances):
    """Exercise the authored joint after the stationary evidence has been sealed."""
    actor = view.create_rigid_body_view(BODY)
    if actor.count != 1:
        raise ValueError("Missing sliding support")
    initial = actor.get_transforms()[0, :3].copy()
    target = P.DriveAPI.Get(stage.GetPrimAtPath(RAIL), "linear").GetTargetPositionAttr()
    extent = drawer["travel_m"]
    samples = []
    keys = [p.split("/")[-1] for p in props.prim_paths]
    load = [
        i for i, k in enumerate(keys) if instances[k].get("panel") == drawer["panel"]
    ]
    loaded = props.get_transforms()[load, :3].copy()
    drift = np.zeros(len(load))
    for start, end in ((0, extent), (extent, 0)):
        for i in range(1, 451):
            alpha = 0.5 - 0.5 * np.cos(np.pi * min(i / 320, 1.0))
            target.Set(float((1 - alpha) * start + alpha * end))
            sim.simulate(0.004, 7.0 + len(samples) * 0.004)
            sim.fetch_results()
            delta = actor.get_transforms()[0, :3] - initial
            samples.append(delta.tolist())
            err = props.get_transforms()[load, :3] - loaded - delta
            drift = np.maximum(drift, np.linalg.norm(err, axis=1))
    trace = np.asarray(samples)
    report = dict(
        travel_m=extent,
        closed_m=float(trace[449, 1]),
        reopened_m=float(trace[-1, 1]),
        lateral_m=float(np.abs(trace[:, [0, 2]]).max()),
        payload_drift_m={keys[i]: float(d) for i, d in zip(load, drift, strict=True)},
        samples_m=samples,
    )
    print("SLIDE", report["closed_m"], report["reopened_m"], flush=True)
    return report
