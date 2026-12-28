"""Contact consistency at stored static endpoints, independent of task success."""

import hppfcl as f
import numpy as np

from real2sim.grasp.affordance import describe, jaw, local_regions
from real2sim.robots.x5 import TCP

from . import usd
from .common import grade, mm, pose


def tree(vt):
    points, triangles = vt
    p, ix = f.StdVec_Vec3s(), f.StdVec_Triangle()
    for u in points:
        p.append(u)
    for a, b, c in triangles:
        ix.append(f.Triangle(int(a), int(b), int(c)))
    obj = f.BVHModelOBBRSS()
    obj.beginModel(len(ix), len(p))
    obj.addSubModel(p, ix)
    obj.endModel()
    return obj


def gap(a, b, R, t):
    res = f.DistanceResult()
    d = f.distance(a, f.Transform3f(), b, f.Transform3f(R, t), f.DistanceRequest(), res)
    if not np.isfinite(d):
        raise ValueError("invalid surface distance")
    return max(0.0, float(d))


def clearance(distance, inner, outer):
    """First surface when a finger moves inward. Bracket from the outside."""
    if distance(outer) <= 1e-6:
        return None
    if distance(inner) > 1e-6:
        # A narrow feature can fit wholly inside an open triangle shell.
        for x in np.linspace(outer, inner, 25):
            if distance(x) <= 1e-6:
                inner = x
                break
        else:
            return None
    for _ in range(16):
        mid = (inner + outer) * 0.5
        if distance(mid) <= 1e-6:
            inner = mid
        else:
            outer = mid
    return outer


def deviation(distance):
    """Positive 3D gap, negative opening travel to clear interpenetration."""
    d = distance(0)
    if d > 1e-6:
        return mm(d)
    hit = clearance(distance, 0.0, 100.0)
    if hit is None:
        raise ValueError("cannot separate finger and mesh")
    return -mm(hit)


def shapes(parts):
    def shape(kind, d):
        if kind == "convex":
            return tree(d)
        return f.Box(d) if kind == "box" else f.Cylinder(*d)

    return [(shape(kind, d), m) for kind, d, m in parts]


def fingers(st, names, samples):
    """Derive each finger transform at zero joint displacement from measured poses."""
    out, audit = {}, {}
    for j, side in enumerate(("left", "right")):
        L = np.linalg.inv(pose(samples, names.index(side + "_link6")))
        pair = []
        for i, sign in enumerate((1, -1)):
            link = "link" + str(7 + i)
            path = f"/World/envs/env_0/robot{j}/" + link
            mesh = usd.mesh(st, path)
            guide = usd.mesh(st, path, guides=True)
            mat = L @ pose(samples, names.index(side + "_" + link))
            mat[1, 3] -= sign * samples["qpos"][-1, j * 8 + 6 + i] * 1000
            ids = [usd.fingerprint(x) for x in (mesh, guide)]
            audit[side + "_" + link] = {
                "visual": ids[0],
                "guide": ids[1],
                "same_source": ids[0] == ids[1],
                "jaw_origin_mm": mat[:3, 3].round(4).tolist(),
            }
            pair.append((tree(mesh), tree(guide), mat, sign, mesh))
        out[side] = pair
    return out, audit


def probes(arm_solutions, physics, asset, info, M):
    for side, row in arm_solutions.items():
        yield (
            side,
            row["region"],
            row.get("approach", "top"),
            row["yaw_world_rad"],
            (np.array(row["center_world_m"]) * 1000),
            np.array(row.get("outward_world", [0, 0, 1.0])),
            True,
        )
    # Also cover authored top regions without relying on a reachable endpoint.
    meta = describe(asset, info, physics)
    for reg in local_regions(meta, None):
        for deg in [0, 30, -30, 60, -60, 90] if reg["kind"] == "cylinder" else [0]:
            try:
                p, angle = jaw(reg, M[:3, :3], np.deg2rad(deg), 0)
            except ValueError:
                continue
            yield (
                "left",
                reg["id"],
                "top",
                angle,
                M[:3, 3] + p * 1000 + [0, 0, 2],
                np.array([0.0, 0.0, 1.0]),
                False,
            )
            if reg["kind"] != "cylinder" or abs(angle - np.deg2rad(deg)) > 1e-5:
                break


def contact(visual, proxies, pair, M, angle, point, up):
    axis = np.array([np.cos(angle), np.sin(angle), 0.0])
    up = up / np.linalg.norm(up)
    if abs(axis @ up) > 1e-5:
        raise ValueError("inconsistent jaw axis")
    # x is the link6 forward direction; y is the opening axis.
    L = np.eye(4)
    L[:3, :3] = np.stack([-up, axis, np.cross(-up, axis)], axis=1)
    L[:3, 3] = point + up * TCP * 1000
    pads, widths = [], []
    for skin, guide, local, sign, _ in pair:
        mat = np.linalg.inv(M) @ L @ local
        R, t = mat[:3, :3], mat[:3, 3]
        shift = M[:3, :3].T @ axis * sign

        def separation(q, guide=guide, R=R, t=t, shift=shift):
            return min(
                gap(
                    obj,
                    guide,
                    pose[:3, :3].T @ R,
                    pose[:3, :3].T @ (t + q * shift - pose[:3, 3]),
                )
                for obj, pose in proxies
            )

        hit = clearance(separation, 0.0, 44.0)
        if hit is None:
            return {"grade": "U", "reason": "no bracket at 0..44 mm"}
        widths.append(hit)
        pads.append(
            deviation(
                lambda z, skin=skin, R=R, t=t, hit=hit, shift=shift: gap(
                    visual, skin, R, t + (hit + z) * shift
                )
            )
        )
    err = max(map(abs, pads))
    return {
        "grade": grade(err),
        "error_mm": err,
        "pads_mm": pads,
        "width_mm": mm(sum(widths)),
        "offsets_mm": list(map(mm, widths)),
        "frame": (np.linalg.inv(M) @ L).tolist(),
        "tcp_mm": TCP * 1000,
    }


def inspect(visual, parts, rigs, M, arms, physics, asset, info):
    checks = []
    seen = set()
    proxies = shapes(parts)
    for side, reg, strategy, yaw, p, up, stored in probes(
        arms, physics, asset, info, M
    ):
        key = (side if stored else "geometry", reg, round(yaw % np.pi, 5), strategy)
        if key in seen:
            continue
        seen.add(key)
        result = contact(visual, proxies, rigs[side], M, yaw, p, up)
        checks.append(
            dict(
                source=side if stored else "geometry",
                region=reg,
                approach=strategy,
                yaw_deg=mm(np.rad2deg(yaw)),
                **result,
            )
        )
    return checks
