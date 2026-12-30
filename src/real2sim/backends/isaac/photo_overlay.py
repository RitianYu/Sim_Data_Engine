"""Compose camera-neutral appearance changes on the live inspection stage."""

import re

import numpy as np
from pxr import Gf, Usd, UsdGeom, UsdLux, UsdShade
from visual import matrix


def apply(stage, out, data):
    for key in data["extras"]:
        parent = "/Environment" if key == "environment" else "/Props/" + key
        if not stage.GetPrimAtPath(parent):
            raise ValueError("Unknown finish target " + parent)
        prim = stage.DefinePrim(parent + "/SurfaceDetails", "Xform")
        if not prim.GetReferences().AddReference(
            str(out / ("finish_" + key + ".usdc"))
        ):
            raise RuntimeError(key)
        if not any(p.IsA(UsdGeom.Mesh) for p in Usd.PrimRange(prim)):
            raise ValueError("Empty detail reference " + key)
        for p in Usd.PrimRange(prim):
            attr = p.GetAttribute("inputs:file")
            if attr and not attr.Get().resolvedPath:
                raise FileNotFoundError(str(attr.Get()))
    kinds = {
        re.sub("[^a-zA-Z0-9_]", "_", name): v for name, v in data["finishes"].items()
    }
    tuned = 0
    for p in stage.Traverse():
        if p.GetTypeName().endswith("Light"):
            attr = p.GetAttribute("inputs:intensity")
            attr.Set(0.54 * attr.Get())
        if not str(p.GetPath()).startswith(("/Props/", "/Environment/")):
            continue
        if not p.IsA(UsdShade.Shader):
            continue
        kind = kinds.get(p.GetParent().GetName())
        if not kind:
            continue
        rough = p.GetAttribute("inputs:roughness")
        if rough and not rough.HasAuthoredConnections() and rough.Get() is not None:
            goal = {
                "glass": 0.16,
                "wood": 0.46,
                "metal": 0.29,
                "paper": 0.59,
                "cloth": 0.83,
                "fruit": 0.34,
                "satin": 0.41,
            }[kind]
            rough.Set(0.59 * rough.Get() + 0.41 * goal)
            tuned += 1
    print("Tuned scalar finishes", tuned, flush=True)
    for i, (pos, at, energy, w, h, rgb) in enumerate(data["lamps"]):
        prefix = "/CaptureLighting/Light_" + str(i)
        if h:
            lamp = UsdLux.RectLight.Define(stage, prefix)
            lamp.CreateWidthAttr(w)
            lamp.CreateHeightAttr(h)
            intensity = 37.0 * energy / max(w * h, 0.35) ** 0.6
        else:
            lamp = UsdLux.DistantLight.Define(stage, prefix)
            lamp.CreateAngleAttr(float(np.degrees(w)))
            intensity = 465.0 * energy
        lamp.CreateColorAttr(Gf.Vec3f(*rgb))
        lamp.CreateIntensityAttr(intensity)
        z = np.subtract(pos, at)
        z /= np.linalg.norm(z)
        x = np.cross([0.0, 0.0, 1.0], z)
        x /= np.linalg.norm(x)
        t = np.eye(4)
        t[:3, :3] = np.array([x, np.cross(z, x), z]).T
        t[:3, 3] = pos
        lamp.AddTransformOp().Set(matrix(t))
    dome = UsdLux.DomeLight.Define(stage, "/CaptureLighting/Sky")
    dome.CreateColorAttr(Gf.Vec3f(*data["sky"]))
    dome.CreateIntensityAttr(560.0)
