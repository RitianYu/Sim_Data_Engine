"""Extract visible X5 geometry and fixed link offsets from the released USD.

Run in the simulator's USD runtime. No PhysicsScene, Kit viewport or time step.
"""

import json
import os
import sys
from pathlib import Path

import numpy as np
from pxr import Usd
from pxr import UsdGeom as G


def triangles(geom):
    counts = np.asarray(geom.GetFaceVertexCountsAttr().Get())
    indices = np.asarray(geom.GetFaceVertexIndicesAttr().Get())
    if (counts < 3).any() or counts.sum() != len(indices):
        raise ValueError("Malformed robot mesh")
    if np.all(counts == 3):
        faces = indices.reshape(-1, 3)
    else:
        faces = []
        pos = 0
        for n in counts:
            faces.extend(
                (indices[pos], indices[pos + j], indices[pos + j + 1])
                for j in range(1, n - 1)
            )
            pos += n
        faces = np.asarray(faces, dtype=np.int32)
    return faces[:, ::-1] if geom.GetOrientationAttr().Get() == "leftHanded" else faces


def parts(stage, names):
    # Fixed structures use world coordinates. Both wrist housings follow link6.
    for path in ("/Kitchen/x5_base", "/Stand"):
        anchor = stage.GetPrimAtPath(path)
        if not anchor:
            raise ValueError("Expected X5 independent stand: " + path)
        for prim in Usd.PrimRange(anchor):
            if prim.IsA(G.Cube) or (
                prim.IsA(G.Mesh) and prim.GetName().startswith("Visual")
            ):
                yield prim, None, names.index("world")
    for number, side in enumerate(("left", "right")):
        root = f"/World/envs/env_0/robot{number}"
        for link in [
            "base_link",
            *(f"link{i}" for i in range(1, 9)),
            "camera_base",
            "camera",
        ]:
            body = "link6" if link in ("camera_base", "camera") else link
            anchor = stage.GetPrimAtPath(f"{root}/{body}")
            visuals = stage.GetPrimAtPath(f"{root}/{link}/visuals")
            if not anchor or not visuals:
                raise ValueError("Missing X5 visuals for " + link)
            for prim in Usd.PrimRange(visuals):
                if prim.IsA(G.Mesh):
                    yield prim, anchor, names.index(f"{side}_{body}")


def main(scene, dest):
    stage = Usd.Stage.Open(str(scene / "ready.usdc"))
    names = json.loads((scene / "bodies.json").read_text())
    cache = G.XformCache()

    def world(p):
        return np.asarray(cache.GetLocalToWorldTransform(p)).T

    mapping = []
    buffers = {}
    for prim, anchor, index in parts(stage, names):
        if G.Imageable(prim).ComputeVisibility() == "invisible":
            continue
        path = str(prim.GetPath())
        local = world(prim)
        if anchor:
            local = np.linalg.inv(world(anchor)) @ local
        label = f"mesh{len(mapping)}"
        cube = prim.IsA(G.Cube)
        if cube:
            local[:3, :3] *= G.Cube(prim).GetSizeAttr().Get()
        else:
            mesh = G.Mesh(prim)
            buffers[label + "v"] = np.asarray(
                mesh.GetPointsAttr().Get(), dtype=np.float32
            )
            buffers[label + "f"] = triangles(mesh)
        mapping.append((path, label, index, local.tolist(), cube))
    linked = {names[row[2]] for row in mapping}
    if not all(
        side + "_" + link in linked
        for side in ("left", "right")
        for link in ["base_link", *(f"link{i}" for i in range(1, 9))]
    ):
        raise ValueError("Incomplete X5 geometry")
    for prefix in ("/Kitchen/x5_base/", "/Stand/"):
        if not any(row[0].startswith(prefix) for row in mapping):
            raise ValueError("Missing fixed rig " + prefix)
    np.savez(dest / "hardware.npz", **buffers)
    (dest / "hardware.json").write_text(json.dumps(mapping, allow_nan=False))
    (dest / "complete.json").write_text(
        json.dumps(dict(parts=len(mapping), usd=Usd.GetVersion()))
    )


if __name__ == "__main__":
    main(Path(sys.argv[2]) / "scene", Path(os.environ["SLOT"]))
