"""USD realization of the X5 floor stand. World anchors and geometry move together."""

from pxr import Gf, Sdf, Usd
from pxr import UsdGeom as G
from pxr import UsdPhysics as P
from pxr import UsdShade as M


def paint(st, key, rgb, metal=0.12, rough=0.4):
    path = "/R2SMaterials/" + key
    m = M.Material.Define(st, path)
    shader = M.Shader.Define(st, path + "/PBR")
    shader.CreateIdAttr("UsdPreviewSurface")
    for k, t, v in (
        ("diffuseColor", Sdf.ValueTypeNames.Color3f, Gf.Vec3f(*rgb)),
        ("metallic", Sdf.ValueTypeNames.Float, metal),
        ("roughness", Sdf.ValueTypeNames.Float, rough),
    ):
        shader.CreateInput(k, t).Set(v)
    m.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
    return m


def shift(st, path, delta):
    xf = G.Xformable(st.GetPrimAtPath(path))
    mat = xf.GetLocalTransformation()
    mat.SetTranslateOnly(mat.ExtractTranslation() + Gf.Vec3d(*delta))
    xf.MakeMatrixXform().Set(mat)


def install(st, rig):
    dz = rig["height_m"] - 0.729
    root = "/World/envs/env_0/"
    for path in (
        "/Kitchen/x5_base",
        root + "robot0",
        root + "robot1",
        root + "Camera_0",
    ):
        shift(st, path, (0, 0, dz))
    for i in range(2):
        pin = st.GetPrimAtPath(root + f"robot{i}/base_link/FixedJoint")
        attr = pin.GetAttribute("physics:localPos0")
        xyz = attr.Get()
        attr.Set(Gf.Vec3f(xyz[0], xyz[1], rig["base_z_m"]))
    materials = {
        key: paint(st, key, color, metal)
        for key, color, metal in [
            ("graphite", (0.065, 0.085, 0.1), 0.55),
            ("steel", (0.44, 0.48, 0.52), 0.86),
            ("black", (0.016, 0.021, 0.024), 0.15),
            ("brass", (0.78, 0.32, 0.045), 0.55),
        ]
    }
    G.Xform.Define(st, "/Stand")
    for p in rig["parts"]:
        obj = G.Cube.Define(st, "/Stand/" + p["name"])
        obj.CreateSizeAttr(1.0)
        obj.AddTranslateOp().Set(Gf.Vec3d(*p["center"]))
        obj.AddScaleOp().Set(Gf.Vec3f(*p["size"]))
        prim = obj.GetPrim()
        M.MaterialBindingAPI.Apply(prim).Bind(materials[p["finish"]])
        P.CollisionAPI.Apply(prim)
    return inspect(st, rig)


def inspect(st, rig):
    cache = G.BBoxCache(Usd.TimeCode.Default(), [G.Tokens.default_, G.Tokens.render])

    def bounds(p):
        return cache.ComputeWorldBound(st.GetPrimAtPath(p)).ComputeAlignedRange()

    plate = bounds("/Stand/plate")
    base = bounds("/Kitchen/x5_base")
    if abs(plate.GetMax()[2] - base.GetMin()[2]) > 1e-5 or any(
        plate.GetMin()[j] > base.GetMin()[j] + 1e-6
        or plate.GetMax()[j] < base.GetMax()[j] - 1e-6
        for j in (0, 1)
    ):
        raise ValueError("X5 base outside mounting plate")
    items = list(st.GetPrimAtPath("/Stand").GetChildren())
    if len(items) != len(rig["parts"]) or not all(
        p.HasAPI(P.CollisionAPI) and not p.HasAPI(P.RigidBodyAPI) for p in items
    ):
        raise ValueError("Missing static stand")
    if abs(bounds("/Stand").GetMin()[2]) > 1e-6:
        raise ValueError("Stand not grounded")
    return dict(
        plate_z_m=plate.GetMax()[2],
        base_bottom_m=base.GetMin()[2],
        colliders=len(items),
    )
