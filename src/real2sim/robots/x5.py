"""Fixed ARX X5 pair. SI units. Camera frames use OpenGL in the scene description."""

import math
import os
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation as Rot



def text(v):
    if isinstance(v, (tuple, list, np.ndarray)):
        return " ".join(map(str, v))
    return str(v)


def add(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {k: text(v) for k, v in attrs.items()})


def robot_assets():
    path = os.environ.get("R2S_X5_ASSETS")
    if not path or not Path(path).is_absolute():
        raise ValueError("Set R2S_X5_ASSETS in configs/environment.local.env")
    return Path(path)



SIDES = ("left", "right")
CAMERAS = ("cam_head", "cam_left_wrist", "cam_right_wrist")
BASE = (0.0, -0.45, 0.765)
WIDTH, HEIGHT, FPS = 640, 480, 25
FOCAL = [640 * 10 / 22.212, 640 * 13 / 20.955, 640 * 13 / 20.955]
TCP = 0.155
GRASP = 0.145


def quat(r):
    return np.roll(r.as_quat(), 1)


def vec(s):
    return np.fromstring(s, sep=" ")


def origin(j):
    o = j.find("origin")
    return vec(o.get("xyz")), Rot.from_euler("xyz", vec(o.get("rpy")))


def cam(body, i, p, r):
    add(
        body,
        "camera",
        name=CAMERAS[i],
        mode="fixed",
        pos=p,
        quat=quat(r),
        fovy=math.degrees(2 * math.atan(HEIGHT / (2 * FOCAL[i]))),
    )


def model():
    urdf = ET.parse(robot_assets() / "X5A.urdf")
    root = ET.Element("scene", robot="arx_x5", units="SI")
    asset = add(root, "asset")
    world = add(root, "worldbody")
    motors = add(root, "actuator")
    for link in ["base_link"] + [f"link{i}" for i in range(1, 9)]:
        add(
            asset,
            "mesh",
            name=link,
            file=str(robot_assets() / "meshes" / (link + ".STL")),
            inertia="shell",
        )
    base = add(
        world,
        "body",
        name="x5_base",
        pos=BASE,
        quat=quat(Rot.from_euler("z", np.pi / 2)),
    )
    add(
        base,
        "geom",
        type="box",
        name="rail",
        pos=(0, 0, -0.018),
        size=(0.048, 0.383, 0.018),
        rgba=".2 .22 .23 1",
    )
    add(
        base,
        "geom",
        type="box",
        name="mast",
        pos=(-0.054, 0, 0.247),
        size=(0.011, 0.014, 0.265),
        rgba=".16 .18 .2 1",
    )
    # Head mount at (0,-.41,1.308), +30 degrees about world X.
    cam(
        base,
        0,
        (0.04, 0, 0.543),
        Rot.from_euler("z", -np.pi / 2) * Rot.from_euler("x", np.pi / 6),
    )
    a, ar = origin(urdf.find("./joint[@name='hand_to_camera_mount']"))
    h, hr = origin(urdf.find("./joint[@name='camera_joint']"))
    eye = a + ar.apply(h)
    mount = ar * hr
    for s, side in enumerate(SIDES):
        prefix = side + "_"
        links = {
            "base_link": add(
                base,
                "body",
                name=prefix + "base_link",
                pos=(0, 0.30 if not s else -0.30, 0),
            )
        }
        for i in range(1, 9):
            name = f"link{i}"
            tag = prefix + name
            j = urdf.find(f"./joint[@name='joint{i}']")
            p, r = origin(j)
            link = add(
                links[j.find("parent").get("link")],
                "body",
                name=tag,
                pos=p,
                quat=quat(r),
                gravcomp=1,
            )
            links[name] = link
            inertia = urdf.find(f"./link[@name='{name}']/inertial")
            I = inertia.find("inertia")
            add(
                link,
                "inertial",
                pos=inertia.find("origin").get("xyz"),
                mass=inertia.find("mass").get("value"),
                fullinertia=[
                    I.get(k) for k in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")
                ],
            )
            finger = i >= 7
            lim = j.find("limit")
            bounds = (lim.get("lower"), lim.get("upper"))
            jn = prefix + j.get("name")
            add(
                link,
                "joint",
                name=jn,
                type="slide" if finger else "hinge",
                axis=j.find("axis").get("xyz"),
                range=bounds,
                armature=0.005 if finger else 0.01,
                damping=0.5 if finger else 1.0,
            )
            add(
                motors,
                "position",
                name=jn,
                joint=jn,
                ctrlrange=bounds,
                kp=2300 if finger else 4400,
                kv=22 if finger else 40,
                forcerange=(-100, 100),
            )
            kw = dict(group=3, rgba="0 0 0 0", solref=".004 1")
            if not finger:
                add(link, "geom", type="mesh", name=tag + "_hull", mesh=name, **kw)
            else:
                sign = 1 if i == 7 else -1
                add(
                    link,
                    "geom",
                    type="box",
                    name=prefix + "pad" + str(i - 7),
                    size=(0.0104, 0.002, 0.0081),
                    pos=(0.0605, -sign * 0.02249, -0.0005),
                    condim=6,
                    friction="1.25 .004 .001",
                    **kw,
                )
                add(
                    link,
                    "geom",
                    type="capsule",
                    name=tag + "_brace",
                    size=0.0055,
                    fromto=(0.004, -sign * 0.006, 0, 0.050, -sign * 0.015, 0),
                    **kw,
                )
            if i == 6:
                for label, x in [("tcp", TCP), ("grasp", GRASP)]:
                    add(
                        link,
                        "site",
                        name=prefix + label,
                        pos=(x, 0, 0),
                        size=0.001,
                        rgba="0 0 0 0",
                    )
                add(
                    link,
                    "geom",
                    name=prefix + "wrist_unit",
                    type="box",
                    pos=eye + mount.apply([-0.0135, 0, 0]),
                    size=(0.012, 0.043, 0.012),
                    quat=quat(mount),
                    rgba=".24 .26 .27 1",
                )
                cam(
                    link,
                    s + 1,
                    eye + mount.apply([0, 0, 0.001]),
                    mount * Rot.from_euler("XYZ", [0, -80, -90], degrees=True),
                )
    return root
