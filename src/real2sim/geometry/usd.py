"""Read composed USD meshes and actual primitives without touching the stage."""

import hashlib
from pathlib import Path

import numpy as np
import trimesh
from pxr import Usd
from pxr import UsdGeom as G
from pxr import UsdPhysics as Ph

from .common import transform


def open_stage(path):
    stage = Usd.Stage.Open(str(Path(path).resolve(strict=True)))
    if G.GetStageMetersPerUnit(stage) != 1 or G.GetStageUpAxis(stage) != "Z":
        raise ValueError("expected metre Z-up stage")
    return stage


def prims(st, path):
    root = st.GetPrimAtPath(path)
    if not root:
        raise ValueError("missing USD root " + path)
    return Usd.PrimRange(root, Usd.TraverseInstanceProxies())


def matrix(cache, u, base=None):
    x = (
        cache.ComputeRelativeTransform(u, base)[0]
        if base
        else cache.GetLocalToWorldTransform(u)
    )
    m = np.array(x).T
    m[:3, 3] *= 1000
    return m


def combine(parts):
    vv, tt, n = [], [], 0
    for v, t in parts:
        vv.append(v)
        tt.append(t + n)
        n += len(v)
    if not n:
        raise ValueError("no triangles")
    return np.concatenate(vv), np.concatenate(tt)


def mesh(st, path, *, guides=False, world=False, defects=None):
    cache = G.XformCache()
    root = None if world else st.GetPrimAtPath(path)
    parts = []
    for u in prims(st, path):
        if not u.IsA(G.Mesh):
            continue
        if guides:
            if "/collisions/" not in str(u.GetPath()):
                continue
        elif (
            G.Imageable(u).ComputeVisibility() == "invisible"
            or G.Imageable(u).ComputePurpose() in ("guide", "proxy")
            or u.HasAPI(Ph.CollisionAPI)
        ):
            continue
        m = G.Mesh(u)
        v = np.array(m.GetPointsAttr().Get(), dtype=np.float64)
        if len(v) == 0:
            continue
        v = transform(v * 1000, matrix(cache, u, root))
        counts = np.array(m.GetFaceVertexCountsAttr().Get(), dtype=np.int32)
        if not len(counts):
            continue
        if counts.max() != 3 or counts.min() != 3:
            raise ValueError("requires triangulated mesh: " + str(u.GetPath()))
        idx = np.array(m.GetFaceVertexIndicesAttr().Get(), dtype=np.int32).reshape(
            -1, 3
        )
        if idx.min() < 0 or idx.max() >= len(v):
            raise ValueError("invalid triangle reference " + str(u.GetPath()))
        finite = np.isfinite(v).all(axis=1)
        if not finite.all():
            if defects is None:
                raise ValueError("nonfinite mesh " + str(u.GetPath()))
            good = finite[idx].all(axis=1)
            defects.append(
                {
                    "path": str(u.GetPath()),
                    "bad_vertices": int((~finite).sum()),
                    "skipped_triangles": int((~good).sum()),
                }
            )
            if not good.any():
                continue
            idx = (np.cumsum(finite, dtype=np.int32) - 1)[idx[good]]
            v = v[finite]
        parts.append((v, idx))
    return combine(parts)


def primitives(st, path, world=False):
    cache = G.XformCache()
    root = None if world else st.GetPrimAtPath(path)
    parts = []
    for u in prims(st, path):
        if (
            not u.HasAPI(Ph.CollisionAPI)
            or not Ph.CollisionAPI(u).GetCollisionEnabledAttr().Get()
        ):
            continue
        M = matrix(cache, u, root)
        scale = np.linalg.norm(M[:3, :3], axis=0)
        M[:3, :3] /= scale
        if not np.allclose(M[:3, :3].T @ M[:3, :3], np.eye(3), atol=1e-6):
            raise ValueError("sheared collider")
        if (
            u.IsA(G.Mesh)
            and Ph.MeshCollisionAPI(u).GetApproximationAttr().Get() == "convexHull"
        ):
            m = G.Mesh(u)
            pts = np.array(m.GetPointsAttr().Get(), dtype=float) * scale * 1000
            if not np.all(np.asarray(m.GetFaceVertexCountsAttr().Get()) == 3):
                raise ValueError("need triangulated convex hull")
            ix = np.asarray(m.GetFaceVertexIndicesAttr().Get(), dtype=np.int32).reshape(
                -1, 3
            )
            dims = (pts, ix)
            kind = "convex"
        elif u.IsA(G.Cube):
            dims = 1000 * scale * G.Cube(u).GetSizeAttr().Get()
            kind = "box"
        elif u.IsA(G.Cylinder):
            c = G.Cylinder(u)
            if c.GetAxisAttr().Get() != "Z" or abs(scale[0] - scale[1]) > 1e-6:
                raise ValueError("unsupported cylinder")
            dims = (
                np.array(
                    [
                        scale[0] * c.GetRadiusAttr().Get(),
                        scale[2] * c.GetHeightAttr().Get(),
                    ]
                )
                * 1000
            )
            kind = "cylinder"
        else:
            raise ValueError("unsupported collider " + str(u.GetPath()))
        parts.append((kind, dims, M))
    if not parts:
        raise ValueError("no collider " + path)
    return parts


def proxy_surface(parts):
    batches = []
    for kind, dims, M in parts:
        if kind == "convex":
            batches.append((transform(dims[0], M), dims[1]))
            continue
        shape = (
            trimesh.creation.box(extents=dims)
            if kind == "box"
            else trimesh.creation.cylinder(*dims, sections=160)
        )
        batches.append(
            (transform(np.asarray(shape.vertices), M), np.asarray(shape.faces))
        )
    return combine(batches)


def fingerprint(vt):
    # Geometry identity within this export. Excludes paths, material names and texture.
    v, t = vt
    h = hashlib.sha256()
    for x in (np.rint(v * 1000).astype("<i4"), t.astype("<i4")):
        h.update(str(x.shape).encode())
        h.update(x.tobytes())
    return h.hexdigest()
