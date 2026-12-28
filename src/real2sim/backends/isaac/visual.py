"""Build an OpenUSD asset layer from evaluated Blender geometry, including the calibrated cameras."""

import json

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdLux, UsdShade, Vt
from scipy.spatial.transform import Rotation

S = Sdf.ValueTypeNames


def matrix(t):
    return Gf.Matrix4d(*np.asarray(t, dtype="d").T.ravel().tolist())


def vec3(x):
    return Gf.Vec3f(*map(float, x))


def get_data(scene, trace):
    names = json.loads((scene / "bodies.json").read_text())
    cfg = json.loads((scene / "calibration.json").read_text())
    a = dict(np.load(trace))
    return names, cfg, a


def matrices(a, i):
    q = a["xquat"][i]
    R = Rotation.from_quat(np.roll(q, -1, axis=1)).as_matrix()
    M = np.tile(np.eye(4), (len(q), 1, 1))
    M[:, :3, :3] = R
    M[:, :3, 3] = a["xpos"][i]
    return M


def mat(stage, path, key, values, texture):
    m = UsdShade.Material.Define(stage, path)
    s = UsdShade.Shader.Define(stage, path + "/Surface")
    s.CreateIdAttr("UsdPreviewSurface")
    color, rough, metal, trans, ior = values
    if key.startswith("Tomato"):
        color = [0.77, 0.024, 0.009]
    if key == "Banana":
        color = [0.84, 0.53, 0.025]
    dc = s.CreateInput("diffuseColor", S.Color3f)
    dc.Set(vec3(color))
    s.CreateInput("roughness", S.Float).Set(rough)
    s.CreateInput("metallic", S.Float).Set(metal)
    s.CreateInput("ior", S.Float).Set(ior)
    if trans:
        s.CreateInput("opacity", S.Float).Set(
            0.17 if key == "Transparent PET" else 0.28
        )
    if (
        key.startswith("Natural oak")
        or key == "Smoked walnut tabletop"
        or texture.name != "wood.png"
    ):
        uv = UsdShade.Shader.Define(stage, path + "/UV")
        uv.CreateIdAttr("UsdPrimvarReader_float2")
        uv.CreateInput("varname", S.Token).Set("st")
        tex = UsdShade.Shader.Define(stage, path + "/Map")
        tex.CreateIdAttr("UsdUVTexture")
        tex.CreateInput("file", S.Asset).Set(Sdf.AssetPath(str(texture)))
        tex.CreateInput("sourceColorSpace", S.Token).Set("sRGB")
        tex.CreateInput("wrapS", S.Token).Set("repeat")
        tex.CreateInput("wrapT", S.Token).Set("repeat")
        tex.CreateInput("st", S.Float2).ConnectToSource(uv.ConnectableAPI(), "result")
        tex.CreateInput("bias", S.Float4).Set(
            Gf.Vec4f(-0.07, -0.07, -0.07, 0)
            if key.startswith("Natural oak")
            else Gf.Vec4f(0)
        )
        tex.CreateOutput("rgb", S.Float3)
        dc.ConnectToSource(tex.ConnectableAPI(), "rgb")
    m.CreateSurfaceOutput().ConnectToSource(s.ConnectableAPI(), "surface")
    return m


def make(stage, scene, data, *, bindings=None):
    root = scene
    names, cfg, a = data
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    parent = UsdGeom.Xform.Define(stage, "/Kitchen")
    stage.SetDefaultPrim(parent.GetPrim())
    batch = json.loads((root / "materials.json").read_text())
    arrays = np.load(root / "buffers.npz")
    paths = dict(bindings or {})
    ops = []
    for name, M in zip(names, matrices(a, 0)):
        if name in paths:
            continue
        paths[name] = "/Kitchen/" + name
        op = UsdGeom.Xform.Define(stage, paths[name]).AddTransformOp()
        op.Set(matrix(M))
        ops.append(op)
    spec = json.loads((scene.parent / "scene_spec.json").read_text())
    bakes = spec.get("bakes", {})
    lighting = spec.get("lighting", {})
    looks = {
        name: mat(
            stage,
            f"/Kitchen/Looks/Mat{i}",
            name,
            v,
            scene / bakes.get(name, "wood.png"),
        )
        for i, (name, v) in enumerate(batch["mats"].items())
    }
    from real2sim.backends.isaac import native

    replacements = native.instances(scene)
    for name, item in replacements.items():
        native.attach(stage, paths[name], item)
    for k, name, material in batch["groups"]:
        if name in replacements or material == lighting.get("camera_backdrop"):
            continue
        scope = paths[name] + "/Visual" + k
        g = UsdGeom.Mesh.Define(stage, scope)
        v = arrays[k + "v"]
        idx = arrays[k + "i"]
        g.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(v))
        g.CreateFaceVertexCountsAttr(
            Vt.IntArray.FromNumpy(np.full(len(idx) // 3, 3, np.int32))
        )
        g.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(idx))
        g.CreateNormalsAttr(Vt.Vec3fArray.FromNumpy(arrays[k + "n"]))
        g.SetNormalsInterpolation("faceVarying")
        g.CreateSubdivisionSchemeAttr("none")
        g.CreateDoubleSidedAttr(True)
        g.CreateExtentAttr([vec3(v.min(0)), vec3(v.max(0))])
        if k + "uv" in arrays:
            st = arrays[k + "uv"]
            UsdGeom.PrimvarsAPI(g).CreatePrimvar(
                "st",
                S.TexCoord2fArray,
                "faceVarying" if material in bakes else "vertex",
            ).Set(Vt.Vec2fArray.FromNumpy(st))
        UsdShade.MaterialBindingAPI.Apply(g.GetPrim()).Bind(looks[material])
    for i, (name, kind, color, power, T, dims) in enumerate(batch["lights"]):
        path = f"/Kitchen/Light{i}"
        if kind == "SUN":
            light = UsdLux.DistantLight.Define(stage, path)
            light.CreateAngleAttr(np.rad2deg(dims[0]).item())
            intensity = power * 330 * lighting.get("sun", 1.0)
        else:
            light = UsdLux.RectLight.Define(stage, path)
            light.CreateWidthAttr(dims[0])
            light.CreateHeightAttr(dims[1])
            intensity = power * 31 * lighting.get("fill", 1.0) / (dims[0] * dims[1])
        light.CreateColorAttr(vec3(color))
        light.CreateIntensityAttr(float(intensity))
        light.AddTransformOp().Set(matrix(T))
    dome = UsdLux.DomeLight.Define(stage, "/Kitchen/Sky")
    dome.CreateIntensityAttr(80.0 * lighting.get("dome", 1.0))
    dome.CreateColorAttr(vec3([0.78, 0.86, 1.0]))
    cameras = {}
    w, h = cfg["size_wh"]
    for j, (key, body) in enumerate(
        zip(cfg["camera_order"], ["x5_base", "left_link6", "right_link6"])
    ):
        path = paths[body] + "/" + key
        cam = UsdGeom.Camera.Define(stage, path)
        loc = cfg["T_base_head_cv"] if j == 0 else cfg["T_link6_wrist_cv"][j - 1]
        cam.AddTransformOp().Set(matrix(np.array(loc) @ cfg["T_cv_gl"]))
        cam.CreateFocalLengthAttr(20.0)
        cam.CreateHorizontalApertureAttr(20.0 * w / cfg["K"][j][0][0])
        cam.CreateVerticalApertureAttr(20.0 * h / cfg["K"][j][1][1])
        cam.CreateClippingRangeAttr(Gf.Vec2f(0.003, 20))
        cam.CreateFStopAttr(0.0)
        cameras[key] = path
    return ops, cameras


def pose(stage, data, ops, cameras, i):
    names, cfg, a = data
    for op, M in zip(ops, matrices(a, i)):
        op.Set(matrix(M))
    errors = []
    for j, path in enumerate(cameras.values()):
        cam = UsdGeom.Camera.Get(stage, path)
        t = np.array(cam.ComputeLocalToWorldTransform(Usd.TimeCode.Default())).T
        ref = a["T_world_base"][i] @ a["T_base_camera"][i, j] @ cfg["T_cv_gl"]
        fx = (
            cam.GetFocalLengthAttr().Get()
            * cfg["size_wh"][0]
            / cam.GetHorizontalApertureAttr().Get()
        )
        fy = (
            cam.GetFocalLengthAttr().Get()
            * cfg["size_wh"][1]
            / cam.GetVerticalApertureAttr().Get()
        )
        assert max(abs(fx - cfg["K"][j][0][0]), abs(fy - cfg["K"][j][1][1])) < 0.001
        errors.append(np.max(abs(t - ref)))
    assert max(errors) < 1e-6, errors
    return float(max(errors))
