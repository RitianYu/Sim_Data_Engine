"""Local bottom-band fitting for unstable compound collision shapes (millimetres)."""

import numpy as np

from .poly import compact, split_points


def contact_band(parts, skin, depth=1.6):
    # Preserve the upper convex pieces, replace only the bottom slice by patches
    # sampled at the actual footprint. Do not fill e.g. the centre of a hollow ring.
    from .common import grid
    from .rays import Rays

    z = float(skin[0][:, 2].min())
    cutoff = z + depth
    normal = np.array([0.0, 0.0, 1.0])
    result = []
    for part in parts:
        if part["shape"] == "box" and part["id"] == "sole":
            continue
        if part["shape"] != "convex":
            raise ValueError("expected convex partition")
        v = np.array(part["vertices_m"]) * 1000
        if v[:, 2].min() >= cutoff:
            result.append(dict(part))
        elif v[:, 2].max() > cutoff + 0.3:
            upper = compact(
                split_points(
                    v[np.array(part["faces"])], normal, cutoff, v[:, 2].max() + 0.1
                )
            )
            if upper:
                result.append(upper)
    rays = Rays(skin)
    xy = grid(rays.lo[:2], rays.hi[:2], 91)
    heights = rays.vertical(xy, z - 1, 1)
    patch = []
    for lev in (0.55, 0.90, 1.0):
        pts = xy[heights <= z + lev]
        if len(pts) < 4:
            continue
        radius = min(2.25, max(0.75, min(np.ptp(pts, axis=0)) * 0.115))
        idx = np.argmin(np.linalg.norm(pts, axis=1))
        centers = []
        for _ in range(min(12, 48 - len(result))):
            centers.append(pts[idx])
            dist = np.linalg.norm(
                pts[:, None, :] - np.array(centers)[None, :, :], axis=2
            ).min(1)
            idx = dist.argmax()
            if dist[idx] < max(2 * radius, 2.0):
                break
        if len(centers) >= 3:
            patch = centers
            break
    if not patch or not result:
        raise ValueError("insufficient low contour")
    for point in patch:
        result.append(
            {
                "shape": "box",
                "size_m": [radius * 0.001, radius * 0.001, depth * 0.0005],
                "pos_m": [
                    float(point[0] * 0.001),
                    float(point[1] * 0.001),
                    (z + depth / 2) * 0.001,
                ],
                "quat_wxyz": [1, 0, 0, 0],
            }
        )
    for j, x in enumerate(result):
        x["id"] = f"band_{j:02d}"
    return result


def seat(stage, scene, record, obj, skin):
    """Resolve a measured initial height error in staging only, before simulation."""
    from pxr import Gf

    from real2sim.motion.io import read, write

    a = record["objects"][obj]
    plane = record["panels"][a["panel"]]["z_mm"] * 0.001
    base = plane - skin[0][:, 2].min() * 0.001
    names = read(scene / "scene/bodies.json")
    idx = names.index(obj)
    u = stage.GetPrimAtPath("/Props/" + obj).GetAttribute("xformOp:translate")
    xy = list(u.Get())[:2]
    delta = base + 0.0002 - u.Get()[2]
    if abs(delta) > 0.012:
        raise ValueError("requires a layout revision")
    if abs(delta) < 0.00025:
        return 0.0
    u.Set(Gf.Vec3d(*xy, base + 0.0002))
    file = scene / "scene_spec.json"
    x = read(file)
    x["instances"][obj]["position_m"][2] = base + 0.0002
    write(file, x)
    f = scene / "scene/initial.npz"
    with np.load(f) as z:
        ini = dict(z)
    ini["xpos"][0, idx, 2] = base + 0.0002
    np.savez_compressed(f, **ini)
    return float(delta * 1000)
