"""Audit a released scene at its measured settled state."""

import time
from itertools import combinations
from pathlib import Path

import numpy as np

from real2sim.motion.io import read

from . import gripper, rays, sections, usd
from .common import grade, mm, pose, transform


def assess(items):
    considered = [x["error_mm"] for x in items if "error_mm" in x]
    if not considered:
        return {
            "grade": "U",
            "count": len(items),
            "valid": 0,
            "best_mm": None,
            "worst_mm": None,
        }
    return {
        "grade": grade(max(considered)),
        "count": len(items),
        "valid": len(considered),
        "best_mm": min(considered),
        "worst_mm": max(considered),
    }


def overlap(bodies):
    checked = []
    for k, j in combinations(bodies, 2):
        a, p, x = bodies[k]
        b, q, y = bodies[j]
        ext = np.minimum(x.hi, y.hi) - np.maximum(x.lo, y.lo)
        if min(ext) < 0:
            continue
        mat = np.linalg.inv(p) @ q
        d = gripper.gap(a, b, mat[:3, :3], mat[:3, 3])
        checked.append({"pair": [k, j], "gap_mm": mm(d), "intersects": d <= 1e-6})
    return checked


def run_scene(directory, *, probe_assets=None, measured=None):
    start = time.time()
    s = Path(directory)
    d = s / "scene"
    names = read(d / "bodies.json")
    with np.load(measured if measured is not None else d / "settle/raw.npz") as z:
        samples = {k: z[k][-1:] for k in ("xpos", "xquat", "qpos")}
    spec = read(s / "scene_spec.json")
    inventory = read(s / "pick_inventory.json")
    phys = read(d / "physics_spec.json")["assets"]
    assets = read(d / "assets.json")["assets"]
    st = usd.open_stage(d / "ready.usdc")
    rigs, fingers = gripper.fingers(st, names, samples)
    defects = []
    env = rays.Rays(usd.mesh(st, "/Environment", world=True, defects=defects))
    supports = usd.primitives(st, "/Table", True)
    surface = rays.Rays(usd.proxy_surface(supports))
    boards = phys[spec["instances"]["table"]["asset_id"]]["colliders"]
    if len(boards) != len(supports):
        raise ValueError("support part count mismatch")
    panels = {}
    frame = {}
    for part, actual in zip(boards, supports, strict=True):
        if part["shape"] == "prism":
            z = actual[2][2, 3] + actual[1][2] / 2
            if abs(z - 1000 * part["z"]) > 0.05:
                raise ValueError("support order mismatch")
            panels[part["id"]] = rays.panel(actual, env, surface)
        else:
            frame[part["id"]] = actual
    data = {}
    bodies = {}
    for k, item in spec["instances"].items():
        asset = item["asset_id"]
        body = phys[asset]
        if body["body"] != "dynamic":
            continue
        obj = inventory["objects"][k]
        M = pose(samples, names.index(k))
        path = "/Props/" + k
        parts = usd.primitives(st, path)
        if len(parts) != len(body["colliders"]):
            raise ValueError("collider count mismatch")
        invalid = []
        skin = usd.mesh(st, path, defects=invalid)
        vt = usd.proxy_surface(parts)
        visual = gripper.tree(skin)
        world = rays.Rays((transform(skin[0], M), skin[1]))
        bodies[k] = visual, M, world
        # Derive nominal probe poses from the same source on both sides.
        # The measured shapes still come from the composed stage.
        reference = body if probe_assets is None else probe_assets[asset]
        checks = gripper.inspect(
            visual, parts, rigs, M, obj["arms"], reference, asset, assets[asset]
        )
        active = [x for x in checks if x["source"] != "geometry"]
        top = [x for x in checks if x["source"] == "geometry"]
        focus = max(
            (x for x in (active or top) if "error_mm" in x),
            key=lambda x: x["error_mm"],
            default=None,
        )
        selected = rigs["right" if focus and focus["source"] == "right" else "left"]
        section = sections.section(skin, vt, selected, focus)
        for x in checks:
            x.pop("frame", None)
            x.pop("tcp_mm", None)
        panel_id = obj["support"]
        base = rays.foundation(
            world, env, surface, panels[panel_id]["z_mm"], transform(skin[0], M)
        )
        excess = np.maximum(
            vt[0].min(0) - skin[0].min(0), skin[0].max(0) - vt[0].max(0)
        )
        if np.any(excess > np.maximum(100.0, np.ptp(vt[0], axis=0))):
            invalid.append(
                {
                    "path": path,
                    "excess_mm": excess.round(3).tolist(),
                    "reason": "outlying geometry",
                }
            )
            base["status"] = "unresolved"
        if invalid:
            base["status"] = "unresolved"
        data[k] = {
            "defects": invalid,
            "section": section,
            "asset": asset,
            "geometry": usd.fingerprint(skin),
            "collider": usd.fingerprint(vt),
            "eligible": k in inventory["eligible"],
            "panel": panel_id,
            "triangles": len(skin[1]),
            "shape": parts[0][0] if len(parts) == 1 else "compound",
            "screen_reason": obj.get("reason", ""),
            "regions": checks,
            "endpoint": assess(active),
            "nominal": assess(top),
            "surface": rays.envelope(rays.Rays(skin), rays.Rays(vt)),
            "base": base,
        }
    if set(data) != set(inventory["objects"]):
        raise ValueError("dynamic inventory mismatch")
    pairs = overlap(bodies)
    return {
        "defects": defects,
        "objects": data,
        "panels": panels,
        "support_parts": len(supports),
        "structure": rays.structure(frame, env, surface),
        "rig": fingers,
        "pairs": pairs,
        "seconds": round(time.time() - start, 3),
    }
