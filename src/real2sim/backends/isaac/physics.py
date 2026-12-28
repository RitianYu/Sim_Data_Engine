"""Map the scene's explicit X5 chains, task collision shapes and drive targets to PhysX."""

import json
import time
import xml.etree.ElementTree as ET

import numpy as np
import omni.physics.tensors as tensors
import omni.physx
from pxr import (
    Gf,
    PhysicsSchemaTools,
    Usd,
    UsdShade,
    UsdUtils,
    Vt,
)
from pxr import PhysxSchema as X
from pxr import UsdGeom as G
from pxr import UsdPhysics as P
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation as R


def v(x):
    return Gf.Vec3f(*map(float, x))


def q(x):
    return Gf.Quatf(float(x[0]), v(x[1:]))


def wxyz(rot):
    return np.roll(rot.as_quat(), 1, axis=-1)


def read(node, k, default="0 0 0"):
    return np.fromstring(node.get(k, default), sep=" ")


def transform(o, p, r, scale=None):
    o.AddTranslateOp().Set(Gf.Vec3d(*map(float, p)))
    o.AddOrientOp().Set(q(r))
    if scale is not None:
        o.AddScaleOp().Set(v(scale))


def build(stage, scene, a, names):
    xml = ET.parse(scene / "scene.xml")
    G.SetStageUpAxis(stage, G.Tokens.z)
    G.SetStageMetersPerUnit(stage, 1.0)
    world = P.Scene.Define(stage, "/Physics")
    world.CreateGravityDirectionAttr(v((0, 0, -1)))
    world.CreateGravityMagnitudeAttr(9.81)
    x = X.PhysxSceneAPI.Apply(world.GetPrim())
    x.CreateEnableGPUDynamicsAttr(False)
    x.CreateBroadphaseTypeAttr("MBP")
    x.CreateSolverTypeAttr("TGS")
    x.CreateTimeStepsPerSecondAttr(500)
    mats = {}

    def material(g):
        # Robot pad coefficients are provided by the X5 rig. Props use SI spec fields.
        if "static_friction" in g.attrib:
            values = tuple(
                float(g.attrib[k])
                for k in ("static_friction", "dynamic_friction", "restitution")
            )
        else:
            mu = float(read(g, "friction", ".65")[0])
            values = (mu, mu, 0.0)
        if values not in mats:
            m = UsdShade.Material.Define(stage, f"/Materials/contact_{len(mats)}")
            b = P.MaterialAPI.Apply(m.GetPrim())
            b.CreateStaticFrictionAttr(values[0])
            b.CreateDynamicFrictionAttr(values[1])
            b.CreateRestitutionAttr(values[2])
            mats[values] = m
        return mats[values]

    meshes = {}

    def hull(name):
        if name not in meshes:
            stl = xml.find(f"asset/mesh[@name='{name}']").get("file")
            points = np.fromfile(
                stl, dtype=[("n", "3f"), ("v", "(3,3)f"), ("t", "u2")], offset=84
            )["v"].reshape(-1, 3)
            h = ConvexHull(np.unique(points, axis=0))
            ix, f = np.unique(h.simplices.ravel(), return_inverse=True)
            meshes[name] = (
                Vt.Vec3fArray.FromNumpy(h.points[ix].astype("f")),
                Vt.IntArray.FromNumpy(f.astype("i")),
            )
        return meshes[name]

    def shape(parent, g, i):
        if g.get("contype") == "0":
            return
        kind = g.get("type")
        path = parent + "/" + g.get("name", "g" + str(i))
        pos = read(g, "pos")
        rot = read(g, "quat", "1 0 0 0")
        size = read(g, "size")
        scale = None
        if kind == "mesh":
            obj = G.Mesh.Define(stage, path)
            points, ids = hull(g.get("mesh"))
            obj.CreatePointsAttr(points)
            obj.CreateFaceVertexCountsAttr([3] * (len(ids) // 3))
            obj.CreateFaceVertexIndicesAttr(ids)
            obj.CreateSubdivisionSchemeAttr("none")
            P.MeshCollisionAPI.Apply(obj.GetPrim()).CreateApproximationAttr(
                "convexHull"
            )
        elif kind == "box":
            obj = G.Cube.Define(stage, path)
            obj.CreateSizeAttr(2.0)
            scale = size
        elif kind == "sphere":
            obj = G.Sphere.Define(stage, path)
            obj.CreateRadiusAttr(float(size[0]))
        elif kind == "cylinder":
            obj = G.Cylinder.Define(stage, path)
            obj.CreateRadiusAttr(float(size[0]))
            obj.CreateHeightAttr(float(2 * size[1]))
        elif kind == "capsule":
            obj = G.Capsule.Define(stage, path)
            start, end = read(g, "fromto").reshape(2, 3)
            pos = (start + end) / 2
            length = np.linalg.norm(end - start)
            rot = wxyz(R.align_vectors([(end - start) / length], [[0, 0, 1]])[0])
            obj.CreateRadiusAttr(float(size[0]))
            obj.CreateHeightAttr(float(length))
        else:
            raise ValueError(g.attrib)
        transform(obj, pos, rot, scale)
        prim = obj.GetPrim()
        P.CollisionAPI.Apply(prim)
        c = X.PhysxCollisionAPI.Apply(prim)
        c.CreateContactOffsetAttr(0.0006)
        c.CreateRestOffsetAttr(0.0)
        UsdShade.MaterialBindingAPI.Apply(prim).Bind(
            material(g), materialPurpose="physics"
        )

    def body(parent, b, arm):
        name = b.get("name")
        path = parent + "/" + name
        idx = names.index(name)
        obj = G.Xform.Define(stage, path)
        transform(obj, a["xpos"][0, idx], a["xquat"][0, idx])
        prim = obj.GetPrim()
        P.RigidBodyAPI.Apply(prim)
        rb = X.PhysxRigidBodyAPI.Apply(prim)
        rb.CreateDisableGravityAttr(arm)
        rb.CreateSolverPositionIterationCountAttr(24)
        rb.CreateSolverVelocityIterationCountAttr(4)
        rb.CreateSleepThresholdAttr(0.0)
        X.PhysxContactReportAPI.Apply(prim).CreateThresholdAttr(0.0)
        inertia = b.find("inertial")
        m = P.MassAPI.Apply(prim)
        if inertia is None:
            assert name.endswith("base_link")
            m.CreateMassAttr(0.43995)
            m.CreateDiagonalInertiaAttr(v([0.001] * 3))
        else:
            m.CreateMassAttr(float(inertia.get("mass")))
            m.CreateCenterOfMassAttr(v(read(inertia, "pos")))
            if "fullinertia" in inertia.attrib:
                xx, yy, zz, xy, xz, yz = read(inertia, "fullinertia")
                d, U = np.linalg.eigh([[xx, xy, xz], [xy, yy, yz], [xz, yz, zz]])
                if np.linalg.det(U) < 0:
                    U[:, 0] *= -1
                m.CreatePrincipalAxesAttr(q(wxyz(R.from_matrix(U))))
            else:
                d = read(inertia, "diaginertia")
            m.CreateDiagonalInertiaAttr(v(d))
        for i, g in enumerate(b.findall("geom")):
            shape(path, g, i)
        return path

    shape("/Table", xml.find("worldbody/geom[@name='table']"), 0)
    for b in xml.findall("worldbody/body"):
        if b.find("freejoint") is not None:
            body("/Props", b, False)

    def link(parent, node, p0):
        p1 = body(parent, node, True)
        j = node.find("joint")
        if j is None:
            f = P.FixedJoint.Define(stage, parent + "/anchor")
            k = names.index(node.get("name"))
            f.CreateBody1Rel().SetTargets([p1])
            f.CreateLocalPos0Attr(v(a["xpos"][0, k]))
            f.CreateLocalRot0Attr(q(a["xquat"][0, k]))
        else:
            angular = j.get("type") == "hinge"
            api = P.RevoluteJoint if angular else P.PrismaticJoint
            f = api.Define(stage, parent + "/" + j.get("name"))
            f.CreateBody0Rel().SetTargets([p0])
            f.CreateBody1Rel().SetTargets([p1])
            f.CreateLocalPos0Attr(v(read(node, "pos")))
            axis = read(j, "axis")
            corr = q([0, 1, 0, 0] if min(axis) < 0 else [1, 0, 0, 0])
            f.CreateLocalRot0Attr(q(read(node, "quat", "1 0 0 0")) * corr)
            f.CreateLocalRot1Attr(corr)
            f.CreateAxisAttr("XYZ"[np.argmax(abs(axis))])
            factor = np.pi / 180 if angular else 1.0
            lo, hi = read(j, "range") / factor
            f.CreateLowerLimitAttr(float(lo))
            f.CreateUpperLimitAttr(float(hi))
            act = xml.find("actuator/*[@joint='%s']" % j.get("name"))
            d = P.DriveAPI.Apply(f.GetPrim(), "angular" if angular else "linear")
            d.CreateTypeAttr("force")
            d.CreateStiffnessAttr(float(act.get("kp")) * factor)
            d.CreateDampingAttr(
                (float(act.get("kv")) + float(j.get("damping"))) * factor
            )
            d.CreateMaxForceAttr(float(read(act, "forcerange")[1]))
            idx = list(xml.find("actuator")).index(act)
            d.CreateTargetPositionAttr(float(a["ctrl"][0, idx] / factor))
            X.JointStateAPI.Apply(
                f.GetPrim(), "angular" if angular else "linear"
            ).CreatePositionAttr(float(a["ctrl"][0, idx] / factor))
            X.PhysxJointAPI.Apply(f.GetPrim()).CreateArmatureAttr(
                float(j.get("armature"))
            )
        for child in node.findall("body"):
            link(parent, child, p1)

    for side in ("left", "right"):
        root = "/Robot/" + side
        prim = G.Xform.Define(stage, root).GetPrim()
        P.ArticulationRootAPI.Apply(prim)
        art = X.PhysxArticulationAPI.Apply(prim)
        art.CreateEnabledSelfCollisionsAttr(False)
        art.CreateSolverPositionIterationCountAttr(24)
        art.CreateSolverVelocityIterationCountAttr(4)
        link(root, xml.find(f".//body[@name='{side}_base_link']"), None)


def assemble(scene, a, names):
    import visual

    stage = Usd.Stage.CreateInMemory()
    build(stage, scene, a, names)
    bindings = {}
    for prim in stage.Traverse():
        if prim.HasAPI(P.RigidBodyAPI):
            bindings[prim.GetName()] = str(prim.GetPath())
        if prim.HasAPI(P.CollisionAPI):
            G.Imageable(prim).MakeInvisible()
    if set(bindings) != set(names) - {"world", "x5_base"}:
        raise ValueError("Unbound physics and visual bodies")
    config = json.loads((scene / "calibration.json").read_text())
    visual.make(stage, scene, (names, config, a), bindings=bindings)
    if (
        json.loads((scene.parent / "scene_spec.json").read_text())["asset_source"]
        == "hybrid"
    ):
        from real2sim.backends.isaac import native

        report = native.inspect(stage, scene, bindings)
        (scene / "settle/native.json").write_text(json.dumps(report, indent=2))
    # The root layer contains several top-level siblings. Open it as a stage.
    stage.ClearDefaultPrim()
    if not stage.GetRootLayer().Export(str(scene / "candidate.usdc")):
        raise RuntimeError("Scene export failed")


def run(scene, plan, dst, gate, *, composed_stage=None):
    static = gate is None
    a = dict(np.load(scene / "initial.npz"))
    if static:
        count = (
            json.loads((scene.parent / "scene_spec.json").read_text()).get(
                "settle_steps", 1500
            )
            + 1
        )
        a["t"] = np.arange(count) * 0.002
        a["ctrl"] = np.tile(a["qpos"], (count, 1))
    else:
        a.update(np.load(plan / "commands.npz"))
    names = json.loads((scene / "bodies.json").read_text())
    cmd = a["ctrl"]
    events = []
    if composed_stage is None:
        if static:
            assemble(scene, a, names)
        stage = Usd.Stage.Open(
            str(scene / ("candidate.usdc" if static else "ready.usdc"))
        )
    else:
        if not static:
            raise ValueError("An overlay is only valid for static acceptance")
        stage = composed_stage
    if not static and not stage.GetRootLayer().Export(str(dst / "physics.usdc")):
        raise RuntimeError("Physics stage snapshot failed")
    ident = UsdUtils.StageCache.Get().Insert(stage).ToLongInt()
    sim = omni.physx.get_physx_simulation_interface()
    if not sim.attach_stage(ident):
        raise RuntimeError("PhysX stage attachment failed")
    # Flush deferred collider cooking before constructing tensor views.
    sim.simulate(0.00001, 0.0)
    sim.fetch_results()
    view = tensors.create_simulation_view("numpy", ident)
    view.set_subspace_roots("/")
    arms = []
    index = np.array([0], dtype="i")
    for k, side in enumerate(("left", "right")):
        arm = view.create_articulation_view("/Robot/" + side)
        print(
            "TEST",
            side,
            arm.count,
            arm.shared_metatype.dof_names,
            arm.shared_metatype.link_names,
            flush=True,
        )
        assert list(arm.shared_metatype.dof_names) == [
            side + "_joint" + str(i) for i in range(1, 9)
        ]
        ids = [names.index(n) for n in arm.shared_metatype.link_names]
        targets = cmd[:, k * 8 : k * 8 + 8].astype("f", order="C")
        arm.set_dof_positions(targets[:1], index)
        arms.append((arm, ids, targets))
    props = view.create_rigid_body_view("/Props/*")
    ids = [names.index(p.split("/")[-1]) for p in props.prim_paths]
    print("TEST props", ids, flush=True)
    assert set(ids) == set(range(20, len(names)))
    t = a["t"]
    poses = np.zeros((len(cmd), len(names), 7))
    poses[:, :2, :3] = a["xpos"][0, :2]
    poses[:, :2, 3:] = np.roll(a["xquat"][0, :2], -1, axis=-1)
    dofs = np.zeros(cmd.shape)
    contacts = {}
    paths = {}

    def get_name(code):
        if code not in paths:
            paths[code] = str(PhysicsSchemaTools.intToSdfPath(code)).split("/")[-1]
        return paths[code]

    def callback(headers, data):
        for h in headers:
            if h.num_contact_data:
                key = "|".join(sorted((get_name(h.actor0), get_name(h.actor1))))
                if key not in contacts:
                    contacts[key] = np.zeros(len(cmd), dtype=int)
                contacts[key][i] += h.num_contact_data

    sub = sim.subscribe_contact_report_events(callback)
    start = time.perf_counter()
    for i in range(len(cmd)):
        if i:
            for arm, links, u in arms:
                arm.set_dof_position_targets(u[i : i + 1], index)
            sim.simulate(0.002, (i - 1) * 0.002)
            sim.fetch_results()
        poses[i, ids] = props.get_transforms()
        for k, (arm, links, u) in enumerate(arms):
            poses[i, links] = arm.get_link_transforms()[0]
            dofs[i, k * 8 : k * 8 + 8] = arm.get_dof_positions()[0]
        if i in (1, len(cmd) - 1) or i % 500 == 0:
            print("STEP", i, "time", t[i], "q0", dofs[i, 0], flush=True)
        event = None if static else gate(i, names, poses[i], poses[0], contacts)
        if event is not None:
            print("GATE", event, flush=True)
            events.append(event)
            (dst / "events.json").write_text(json.dumps(events, indent=2))
            if not event["allow"]:
                break
    valid = slice(0, i + 1)
    seconds = time.perf_counter() - start
    print(
        "TEST time",
        seconds,
        "pairs",
        {k: int((arr > 0).sum()) for k, arr in contacts.items()},
        flush=True,
    )
    np.savez(
        dst / "raw.npz",
        t=t[valid],
        ctrl=cmd[valid],
        qpos=dofs[valid],
        xpos=poses[valid, :, :3],
        xquat=np.roll(poses[valid, :, 3:], 1, axis=-1),
        seconds=seconds,
    )
    np.savez(dst / "contacts.npz", **{k: v[valid] for k, v in contacts.items()})
    del sub
    if static:
        spec = json.loads((scene.parent / "scene_spec.json").read_text())
        if spec.get("cavities"):
            import probes

            diag = dict(joints=probes.articulation(sim, arms, float(t[-1])))
            del props, arms, view
            diag["cavities"] = probes.cavities(sim, stage, spec["cavities"])
            (dst / "probes.json").write_text(json.dumps(diag, indent=2))
    if any(not e["allow"] for e in events):
        raise RuntimeError("Task feedback rejected the rollout")
