"""Compose a Blender environment with independently simulated task objects."""

import json

from pxr import Gf, Usd
from pxr import PhysxSchema as X
from pxr import UsdGeom as G
from pxr import UsdPhysics as P
from pxr import UsdShade as M
from stand_usd import paint


def apply_lighting(st, meta):
    from pxr import UsdLux

    # A recipe replaces the historical fixture multipliers. Preserve legacy exports.
    config = meta.get("lighting")
    if config is None and "fixture" not in meta:
        return
    recipe = config or dict(sun=0.62, fill=0.8, sky=1, panels=[])
    for prim in st.GetPrimAtPath("/Kitchen").GetChildren():
        if prim.IsA(UsdLux.DistantLight):
            factor = recipe["sun"]
            prim.GetAttribute("inputs:angle").Set(2.8)
        elif prim.IsA(UsdLux.RectLight):
            factor = recipe["fill"]
        elif prim.IsA(UsdLux.DomeLight):
            factor = recipe["sky"]
        else:
            continue
        if factor != 1:
            power = prim.GetAttribute("inputs:intensity")
            power.Set(factor * power.Get())
    for i, panel in enumerate(recipe["panels"]):
        light = UsdLux.RectLight.Define(st, f"/SceneLighting/Panel_{i}")
        light.CreateWidthAttr(panel["size_m"][0])
        light.CreateHeightAttr(panel["size_m"][1])
        light.CreateColorAttr(Gf.Vec3f(*panel["rgb"]))
        light.CreateIntensityAttr(panel["intensity"])
        xf = G.Xformable(light.GetPrim())
        xf.AddTranslateOp().Set(Gf.Vec3d(*panel["xyz"]))
        xf.AddRotateXYZOp().Set(Gf.Vec3f(*panel["xyz_deg"]))


def create(st, folder, meta, spec):
    apply_lighting(st, meta)
    path = folder / meta["world"]
    world = Usd.Stage.Open(str(path))
    if (
        not world.GetDefaultPrim()
        or G.GetStageMetersPerUnit(world) != 1
        or G.GetStageUpAxis(world) != "Z"
    ):
        raise ValueError("Expected metre Z-up Blender environment")
    st.OverridePrim("/Kitchen/world").SetActive(False)
    env = G.Xform.Define(st, "/Environment").GetPrim()
    if not env.GetReferences().AddReference(str(path)):
        raise ValueError("Cannot mount environment")
    mesh_count = 0
    for p in Usd.PrimRange(env):
        if p.IsA(G.Mesh):
            mesh_count += 1
        if p.HasAPI(P.CollisionAPI) or p.HasAPI(P.RigidBodyAPI) or p.IsA(G.Camera):
            raise ValueError("Environment must be visual only")
        tex = p.GetAttribute("inputs:file")
        if tex and not tex.Get().resolvedPath:
            raise ValueError("Unresolved texture")
    if not mesh_count:
        raise ValueError("Empty environment")
    for p in list(st.GetPrimAtPath("/Props").GetChildren()):
        if p.GetName() in spec["instances"]:
            raise ValueError("Reserved parent prop name: " + p.GetName())
        p.SetActive(False)
    physics = json.loads((folder / "scene/physics_spec.json").read_text())["assets"]
    for key, v in meta["objects"].items():
        body = physics[key]
        base = "/Props/" + key
        root = G.Xform.Define(st, base)
        root.AddTranslateOp()
        root.AddOrientOp(precision=G.XformOp.PrecisionFloat)
        p = root.GetPrim()
        P.RigidBodyAPI.Apply(p)
        # Sleeping actors stop reporting persistent contacts during the hold.
        X.PhysxRigidBodyAPI.Apply(p).CreateSleepThresholdAttr(0.0)
        X.PhysxContactReportAPI.Apply(p).CreateThresholdAttr(0.0)
        mass = P.MassAPI.Apply(p)
        mass.CreateMassAttr(body["mass_kg"])
        mass.CreateCenterOfMassAttr(Gf.Vec3f(*body["com_m"]))
        mass.CreateDiagonalInertiaAttr(Gf.Vec3f(*body["diagonal_inertia_kg_m2"]))
        mat = paint(
            st,
            "item_" + key,
            v["color"],
            v.get("metallic", 0.0),
            v.get("roughness", 0.4),
        )
        surface = P.MaterialAPI.Apply(mat.GetPrim())
        surface.CreateStaticFrictionAttr(body["material"]["static_friction"])
        surface.CreateDynamicFrictionAttr(body["material"]["dynamic_friction"])
        surface.CreateRestitutionAttr(body["material"]["restitution"])
        if v.get("skin"):
            path = folder / "world" / ("skin_" + key + ".usdc")
            skin = G.Xform.Define(st, base + "/skin").GetPrim()
            if not skin.GetReferences().AddReference(str(path)):
                raise ValueError("Invalid skin " + key)
            children = list(Usd.PrimRange(skin))
            if not any(c.IsA(G.Mesh) for c in children) or any(
                c.HasAPI(P.CollisionAPI) or c.HasAPI(P.RigidBodyAPI) for c in children
            ):
                raise ValueError("Invalid visual geometry " + key)
            for child in children:
                texture = child.GetAttribute("inputs:file")
                if texture and not texture.Get().resolvedPath:
                    raise ValueError("Unresolved texture in " + key)
        for part in body["colliders"]:
            name = base + "/" + part["id"]
            dims = part["size_m"]
            if part["shape"] == "box":
                obj = G.Cube.Define(st, name)
                obj.CreateSizeAttr(2.0)
            elif part["shape"] == "convex":
                obj = G.Mesh.Define(st, name)
                obj.CreatePointsAttr([Gf.Vec3f(*v) for v in part["vertices_m"]])
                obj.CreateFaceVertexCountsAttr([3] * len(part["faces"]))
                obj.CreateFaceVertexIndicesAttr(
                    [i for face in part["faces"] for i in face]
                )
                obj.CreateSubdivisionSchemeAttr("none")
                P.MeshCollisionAPI.Apply(obj.GetPrim()).CreateApproximationAttr(
                    "convexHull"
                )
            elif part["shape"] == "cylinder":
                obj = G.Cylinder.Define(st, name)
                obj.CreateRadiusAttr(dims[0])
                obj.CreateHeightAttr(dims[1] * 2)
                obj.CreateAxisAttr("Z")
            else:
                raise ValueError("Unsupported object collider " + name)
            obj.AddTranslateOp().Set(Gf.Vec3d(*part["pos_m"]))
            if part["quat_wxyz"] != [1, 0, 0, 0]:
                obj.AddOrientOp().Set(Gf.Quatf(*part["quat_wxyz"]))
            if part["shape"] == "box":
                obj.AddScaleOp().Set(Gf.Vec3f(*dims))
            if v.get("skin"):
                obj.CreateVisibilityAttr("invisible")
            shape = obj.GetPrim()
            P.CollisionAPI.Apply(shape)
            c = X.PhysxCollisionAPI.Apply(shape)
            c.CreateContactOffsetAttr(0.0006)
            c.CreateRestOffsetAttr(0.0)
            M.MaterialBindingAPI.Apply(shape).Bind(mat)
    return dict(meshes=mesh_count, active_props=list(meta["objects"]))
