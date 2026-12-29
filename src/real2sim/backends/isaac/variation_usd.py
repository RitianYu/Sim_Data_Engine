"""Write a fixed sampled X5 installation and joint state into the composed USD."""

import json
import numpy as np
from pxr import Gf, UsdGeom as G, UsdLux
from pose_usd import author, assign


def apply(st, folder, meta):
    from real2sim.scenes.variation import rigid

    v = meta["variation"]
    scene = folder / "scene"
    cal = json.loads((scene / "calibration.json").read_text())
    names = json.loads((scene / "bodies.json").read_text())
    T = rigid(v["mount"])
    for path in ("/Stand", "/Kitchen/x5_base"):
        p = st.GetPrimAtPath(path)
        assign(p, T @ np.array(G.Xformable(p).GetLocalTransformation()).T)
    root = "/World/envs/env_0/"
    head = np.array(cal["T_world_base"]) @ cal["T_base_head_cv"] @ cal["T_cv_gl"]
    assign(st.GetPrimAtPath(root + "Camera_0"), head)
    with np.load(scene / "initial.npz") as a:
        author(st, a, {}, names, 0, False)
        for i in range(2):
            robot = root + "robot" + str(i)
            pin = st.GetPrimAtPath(robot + "/base_link/FixedJoint")
            j = 2 + i * 9
            pin.GetAttribute("physics:localPos0").Set(
                Gf.Vec3f(*map(float, a["xpos"][0, j]))
            )
            pin.GetAttribute("physics:localRot0").Set(
                Gf.Quatf(*map(float, a["xquat"][0, j]))
            )
            for k in range(8):
                joint = st.GetPrimAtPath(robot + "/joints/joint" + str(k + 1))
                axis = "angular" if k < 6 else "linear"
                value = float(a["qpos"][8 * i + k]) * (180 / np.pi if k < 6 else 1.0)
                for attr in (
                    "state:" + axis + ":physics:position",
                    "drive:" + axis + ":physics:targetPosition",
                ):
                    if not joint.GetAttribute(attr).Set(value):
                        raise ValueError("Could not write initial joint state")
    light = v["light"]
    changed = {}
    for p in st.Traverse():
        if p.IsA(UsdLux.DistantLight):
            kind = "sun"
            p.GetAttribute("inputs:angle").Set(float(light["angle"]))
            xf = G.Xformable(p)
            # USD orders parent-space rotations first. A final local Z roll
            # would leave the distant light's -Z emission axis unchanged.
            before = list(xf.GetOrderedXformOps())
            turn = xf.AddRotateZOp(opSuffix="variation")
            turn.Set(float(light["yaw"]))
            if not xf.SetXformOpOrder([turn, *before], xf.GetResetXformStack()):
                raise ValueError("Unable to rotate the sun in the support frame")
        elif p.IsA(UsdLux.RectLight):
            kind = "fill"
        elif p.IsA(UsdLux.DomeLight):
            kind = "sky"
        else:
            continue
        power = p.GetAttribute("inputs:intensity")
        color = p.GetAttribute("inputs:color")
        power.Set(float(power.Get()) * light[kind])
        color.Set(Gf.Vec3f(*map(float, np.array(color.Get()) * light["rgb"])))
        changed[str(p.GetPath())] = [power.Get(), list(color.Get())]
    return dict(light=light, lights=changed)
