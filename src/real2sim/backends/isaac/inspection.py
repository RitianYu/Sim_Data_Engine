"""Inspection cameras, never part of the robot rig."""

from pxr import UsdGeom as G, Gf
import numpy as np
from visual import matrix


def design(stage, key, at, eye, focal):
    cam = G.Camera.Define(stage, "/Inspection/" + key)
    T = np.eye(4)
    z = np.subtract(eye, at).astype(float)
    z /= np.linalg.norm(z)
    x = np.cross([0.0, 1.0, 0.0] if abs(z[2]) > 0.99 else [0.0, 0.0, 1.0], z)
    x /= np.linalg.norm(x)
    T[:3, :3] = np.array([x, np.cross(z, x), z]).T
    T[:3, 3] = eye
    cam.AddTransformOp().Set(matrix(T))
    cam.CreateFocalLengthAttr(focal)
    cam.CreateHorizontalApertureAttr(36.0)
    cam.CreateVerticalApertureAttr(24.0)
    cam.CreateClippingRangeAttr(Gf.Vec2f(0.01, 50.0))
    cam.CreateFStopAttr(0.0)
    return str(cam.GetPath()), (1152, 768)
