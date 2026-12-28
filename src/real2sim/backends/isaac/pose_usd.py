"""Restore native X5 poses, including wrist sensors, for inspection or replay."""

import numpy as np
from pxr import Usd, UsdGeom as G, UsdPhysics as P, PhysxSchema as X, Gf
from visual import matrices


def frame(T):
    return Gf.Matrix4d(T.T.tolist())


def assign(prim, T):
    if not prim or not prim.IsActive():
        raise ValueError("missing body " + str(prim))
    # A single transform prevents a second set of inherited xform ops from composing.
    op = G.Xformable(prim).MakeMatrixXform()
    op.Set(frame(T))


def rigid_joint(st, path):
    p = st.GetPrimAtPath(path)

    def M(i):
        T = np.eye(4)
        T[:3, :3] = np.array(
            Gf.Matrix3d(Gf.Quatd(p.GetAttribute("physics:localRot" + i).Get()))
        ).T
        T[:3, 3] = p.GetAttribute("physics:localPos" + i).Get()
        return T

    return M("0") @ np.linalg.inv(M("1"))


def author(st, a, cfg, names, t, save):
    body = matrices(a, t)
    if save:
        assert (
            st.GetPrimAtPath("/physicsScene")
            and not st.GetPrimAtPath("/Robot").IsActive()
        )
    for n, side in enumerate(["left", "right"]):
        base = f"/World/envs/env_0/robot{n}"
        arm = st.GetPrimAtPath(base)
        assert arm.HasAPI(P.ArticulationRootAPI)
        mount = body[names.index(side + "_base_link")]
        assign(arm, mount)
        links = {
            k: body[names.index(side + "_" + k)]
            for k in ["base_link"] + [f"link{i}" for i in range(1, 9)]
        }
        links["camera_base"] = links["link6"] @ rigid_joint(
            st, base + "/joints/hand_to_camera_mount"
        )
        links["camera"] = links["camera_base"] @ rigid_joint(
            st, base + "/joints/camera_joint"
        )
        for name, T in links.items():
            assign(st.GetPrimAtPath(base + "/" + name), np.linalg.inv(mount) @ T)
        if save:
            info = cfg["arms"][n]
            for j in range(8):
                p = st.GetPrimAtPath(base + "/joints/joint" + str(j + 1))
                token = "angular" if j < 6 else "linear"
                factor = np.pi / 180 if j < 6 else 1.0
                drive = P.DriveAPI.Apply(p, token)
                drive.CreateStiffnessAttr(info["stiffness"][j] * factor)
                drive.CreateDampingAttr(info["damping"][j] * factor)
                drive.CreateMaxForceAttr(info["effort"][j])
                drive.CreateTargetPositionAttr(float(a["ctrl"][t, 8 * n + j] / factor))
                joint = X.PhysxJointAPI.Apply(p)
                joint.CreateArmatureAttr(info["armature"][j])
                joint.CreateMaxJointVelocityAttr(info["velocity"][j] / factor)
                state = X.JointStateAPI.Apply(p, token)
                state.CreatePositionAttr(float(a["qpos"][t, 8 * n + j] / factor))
                state.CreateVelocityAttr(0.0)
    if not save:
        for i, name in enumerate(names[20:], 20):
            assign(st.GetPrimAtPath("/Props/" + name), body[i])


def view(st, path):
    return np.array(
        G.Xformable(st.GetPrimAtPath(path)).ComputeLocalToWorldTransform(
            Usd.TimeCode.Default()
        )
    ).T
