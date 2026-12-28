"""Prepare independent multi-object Pick builds, with explicit source coverage."""

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, write
from real2sim.pick_library import COLLECTION
from real2sim.pick_library import root as library_root

from .batch import catalog, cohort, source_state


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def prepare(audit, out):
    source = library_root()
    if out.resolve().is_relative_to(source) or (out / "library").exists():
        raise ValueError("fresh build outside frozen library required")
    ids = catalog(source, [COLLECTION], [])
    totals = cohort(ids)
    panels = 0
    for key, r in ids.items():
        file = audit / "records" / (key + ".json")
        rec = read(file)
        if any(rec[k] != v for k, v in r.items()) or rec["inputs"] != source_state(
            Path(r["source"])
        ):
            raise ValueError("audit source mismatch " + key)
        if not rec["panels"]:
            raise ValueError("missing support data " + key)
        panels += len(rec["panels"])
        r["record"] = str(file.resolve())
    lib = out / "library"
    shutil.copytree(source / "rig", lib / "rig", copy_function=shutil.copyfile)
    x5 = lib / "rig/x5.json"
    write(x5, json.loads(x5.read_text().replace(str(source), str(lib))))
    write(out / "input.json", ids, exclusive=True)
    print(totals["scenes"], totals["objects"], totals["targets"], panels, flush=True)


def priors(body, v):
    mass = body["mass_kg"]
    inertia = np.array(body["diagonal_inertia_kg_m2"])
    center = np.array(body["com_m"]) * 1000
    mat = body["material"]
    mu = mat["static_friction"], mat["dynamic_friction"]
    issues = []
    if not np.isfinite([mass, *center, *inertia, *mu, mat["restitution"]]).all():
        raise ValueError("non-finite material or mass properties")
    if mass <= 0 or inertia.min() <= 0 or 2 * inertia.max() > inertia.sum() + 1e-10:
        issues.append("mass or principal moments")
    if (center < v.min(0) - 1).any() or (center > v.max(0) + 1).any():
        issues.append("com outside object")
    if not 0 <= mu[1] <= mu[0] or not 0 <= mat["restitution"] <= 1:
        issues.append("material")
    return {
        "issues": issues,
        "mass_kg": mass,
        "material": mat,
        "sources": body["sources"],
        "com_m": body["com_m"],
        "inertia": inertia.tolist(),
    }


def clean_mesh(stage, path, action):
    """Restrict removal to invalid triangles and fully detached, far outlying detail."""
    from pxr import UsdGeom as G
    from pxr import Vt

    from . import usd
    from .common import transform

    root = stage.GetPrimAtPath(path)
    changes = []
    cache = G.XformCache()
    for p in list(usd.prims(stage, path)):
        if not p.IsA(G.Mesh):
            continue
        m = G.Mesh(p)
        pts = np.array(m.GetPointsAttr().Get())
        finite = np.isfinite(pts).all(1)
        if not finite.all():
            counts = np.asarray(m.GetFaceVertexCountsAttr().Get())
            if not np.all(counts == 3) or not finite.any():
                raise ValueError("unrepairable mesh")
            idx = np.asarray(m.GetFaceVertexIndicesAttr().Get()).reshape(-1, 3)
            keep = finite[idx].all(1)
            if not keep.any():
                raise ValueError("empty repaired mesh")
            pts[~finite] = pts[finite].mean(axis=0)
            m.GetPointsAttr().Set(Vt.Vec3fArray.FromNumpy(pts.astype("f")))
            m.GetExtentAttr().Set(G.PointBased.ComputeExtent(m.GetPointsAttr().Get()))
            for attr in p.GetAttributes():
                name = attr.GetName()
                if not (name.startswith("primvars:") or name == "normals"):
                    continue
                val = attr.Get()
                if not hasattr(val, "__len__") or isinstance(val, str):
                    continue
                if (
                    name.endswith(":indices") or not p.HasAttribute(name + ":indices")
                ) and len(val) in (len(idx), idx.size):
                    mask = keep if len(val) == len(idx) else keep.repeat(3)
                    attr.Set(type(val)([val[int(i)] for i in np.flatnonzero(mask)]))
            m.GetFaceVertexCountsAttr().Set(
                Vt.IntArray.FromNumpy(counts[keep].astype("i"))
            )
            m.GetFaceVertexIndicesAttr().Set(
                Vt.IntArray.FromNumpy(idx[keep].flatten().astype("i"))
            )
            changes.append(
                [str(p.GetPath()), "removed invalid triangles", int((~keep).sum())]
            )
        if action == "outlier" and len(pts):
            v = transform(1000.0 * pts, usd.matrix(cache, p, root))
            if (
                np.min(np.linalg.norm(v, axis=1)) > 500
                and np.ptp(v, axis=0).max() < 150
            ):
                p.SetActive(False)
                changes.append([str(p.GetPath()), "detached detail", len(pts)])
    return changes


def adjust_support_details(stage, spec, edits):
    """Apply reviewed corrections to identified visual details in a candidate only."""
    from pxr import UsdGeom as G
    from pxr import Vt

    from . import usd
    from .common import transform

    cache = G.XformCache()
    changed = []
    for u in list(usd.prims(stage, "/Environment")):
        if not u.IsA(G.Mesh):
            continue
        path = str(u.GetPath())
        geo = G.Mesh(u)
        if "droplet_clearance" in edits and path.startswith("/Environment/env_drop_"):
            pts = transform(
                1000 * np.array(geo.GetPointsAttr().Get()), usd.matrix(cache, u)
            )
            if np.ptp(pts, axis=0).max() > 6:
                raise ValueError("not a droplet")
            for name, radius in edits["droplet_clearance"].items():
                center = np.asarray(spec[name]["position_m"])[:2] * 1000
                if np.linalg.norm(pts[:, :2] - center, axis=1).min() <= radius:
                    u.SetActive(False)
                    changed.append([path, "remove trapped water bead", name])
                    break
        if path in edits.get("rim", {}):
            z0, top, new_top = edits["rim"][path]
            T = usd.matrix(cache, u)
            pts = transform(1000 * np.array(geo.GetPointsAttr().Get()), T)
            if abs(pts[:, 2].max() - top) > 0.1:
                raise ValueError("stale rim")
            pts[:, 2] = np.minimum(
                pts[:, 2], z0 + (pts[:, 2] - z0) * (new_top - z0) / (top - z0)
            )
            local = transform(pts, np.linalg.inv(T)) * 0.001
            geo.GetPointsAttr().Set(Vt.Vec3fArray.FromNumpy(local.astype("f")))
            geo.GetExtentAttr().Set(
                G.PointBased.ComputeExtent(geo.GetPointsAttr().Get())
            )
            changed.append([path, "lower support lip", top - new_top])
    if not changed:
        raise ValueError("surface repair targets not found")
    return changed


def build(root, key, dest):
    from pxr import Sdf

    from . import auto, fit, poly, repair, scene, usd

    lib = root / "library"
    meta = read(root / "input.json")[key]
    record = read(Path(meta["record"]))
    s = Path(meta["source"])
    if (
        record["inputs"] != source_state(s)
        or dest.exists()
        or not dest.resolve().is_relative_to(root.resolve())
    ):
        raise ValueError("stale or unsafe source/destination")
    dest.mkdir(parents=True)
    folder = dest / "scene"
    (folder / "settle").mkdir(parents=True)
    shutil.copytree(s / "world", dest / "world", copy_function=shutil.copyfile)
    for f in (
        "scene/initial.npz",
        "scene/settle/raw.npz",
        "scene/ready.usdc",
        "scene/bodies.json",
        "scene/calibration.json",
        "scene/assets.json",
        "scene_spec.json",
        "intent.json",
        "pick_inventory.json",
        "support.json",
    ):
        shutil.copyfile(s / f, dest / f)
    oldlib = s.parent.parent
    support = read(dest / "support.json")
    support["parent"] = str(lib / "rig/parent")
    write(dest / "support.json", support)
    spec = read(s / "scene_spec.json")["instances"]
    orig = read(s / "scene/physics_spec.json")["assets"]
    phys = read(s / "scene/physics_spec.json")
    ready = folder / "ready.usdc"
    layer = Sdf.Layer.FindOrOpen(str(ready))
    for item in layer.GetExternalReferences():
        # Published scenes use a relative X5 sublayer. Resolve it at the source
        # before rebasing it for a candidate with a different directory depth.
        ref = (s / "scene" / item).resolve()
        if ref.is_relative_to(oldlib / "rig"):
            layer.UpdateExternalReference(
                item, os.path.relpath(lib / ref.relative_to(oldlib), folder)
            )
    layer.Save()
    stage = usd.open_stage(ready)
    repairs = dest.parent / "origin.json"
    actions = read(repairs).get("correct", {}) if repairs.exists() else {}
    changes = clean_mesh(stage, "/Environment", "invalid") if record["defects"] else []
    if repairs.exists() and read(repairs).get("surface_edits"):
        changes += adjust_support_details(stage, spec, read(repairs)["surface_edits"])
    rows = {}
    for obj, a in record["objects"].items():
        path = "/Props/" + obj
        body = phys["assets"][a["asset"]]
        if a["defects"]:
            changes += clean_mesh(stage, path, "outlier")
        skin = usd.mesh(stage, path)
        fp = usd.fingerprint(skin)
        if not a["defects"] and fp != a["geometry"]:
            raise ValueError("unexpected skin change " + obj)
        info = priors(body, skin[0])
        problems = [
            t
            for t in ("endpoint", "nominal")
            if a[t]["count"]
            and (a[t]["grade"] not in ("A", "B") or a[t]["count"] != a[t]["valid"])
        ]
        if a["base"]["status"] != "near":
            problems.append("base")
        method = "retained"
        if obj in actions:
            from .footprint import seat

            info["reseat_mm"] = seat(stage, dest, record, obj, skin)
        if problems and a["shape"] != "compound":
            if sum(x["asset_id"] == a["asset"] for x in spec.values()) != 1:
                raise ValueError("shared descriptor")
            try:
                parts, choice = auto.select(
                    stage, dest, obj, skin, 0.42, support_only=True
                )
                method = choice["method"]
                if actions.get(obj) == "band":
                    from .footprint import contact_band

                    parts = contact_band(parts, skin)
                    method += "+band"
                elif parts[0]["shape"] == "convex":
                    try:
                        parts = poly.stable_foot(parts)
                        method += "+sole"
                    except ValueError:
                        pass
                elif parts[0]["shape"] == "cylinder" and parts[0]["size_m"][1] >= 0.003:
                    parts = fit.flat_base(parts)
                    method += "+sole"
            except ValueError as err:
                info["issues"].append(str(err)[:180])
            else:
                repair.replace(stage, path, parts)
                body["colliders"] = parts
                body["sources"]["colliders"] = "geometry_fit_" + method
                info["fit"] = choice["alternatives"][0]
        rows[obj] = dict(
            info,
            method=method,
            reason=problems,
            version=digest([fp, body]),
            candidate=a["eligible"],
        )
        print(key, obj, method, flush=True)
    stage.GetRootLayer().Save()
    write(folder / "physics_spec.json", phys)
    del stage, layer
    scan = scene.run_scene(dest, probe_assets=orig)
    if (
        scan["rig"] != record["rig"]
        or scan["defects"]
        or any(a["defects"] for a in scan["objects"].values())
    ):
        raise ValueError("damaged scene or changed rig")
    if source_state(s) != record["inputs"]:
        raise ValueError("input changed")
    write(dest / "inspection.json", scan)
    write(
        dest / "build.json",
        {"id": key, "source_id": s.name, "objects": rows, "visual_changes": changes},
        exclusive=True,
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
