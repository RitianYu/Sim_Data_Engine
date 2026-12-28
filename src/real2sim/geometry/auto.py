"""Choose a geometric proxy before seeing a single rollout or wrist image."""

import numpy as np

from real2sim.motion.io import read

from . import gripper, poly, rays, usd
from .common import pose
from .fit import fit


def primitives(parts):
    out = []
    for p in parts:
        kind = p["shape"]
        mat = np.eye(4)
        mat[:3, 3] = 1000 * np.array(p["pos_m"])
        dims = np.array(p["size_m"]) * 1000
        if kind == "convex":
            dims = (
                np.asarray(p["vertices_m"]) * 1000,
                np.asarray(p["faces"], dtype=np.int32),
            )
        elif kind == "cylinder":
            dims[1] *= 2
        else:
            dims *= 2
        out.append((kind, dims, mat))
    return out


def candidates(skin, shell, opening, tolerance, failures):
    if not opening:
        try:
            stack, detail = fit(shell, tolerance)
            yield "radial", stack, detail
        except ValueError as e:
            failures["radial"] = str(e)
    for name, parts in poly.proposals(*skin, opening):
        yield name, parts, {}


def select(stage, s, target, skin, tolerance, *, support_only=False):
    shell = rays.Rays(skin)
    opening, cells, roof = poly.measure_opening(shell)
    arms = read(s / "pick_inventory.json")["objects"][target]["arms"]
    if not arms and not support_only:
        raise ValueError("no archived grasp")
    names = read(s / "scene/bodies.json")
    with np.load(s / "scene/settle/raw.npz") as z:
        samples = {k: z[k][-1:] for k in ("xpos", "xquat", "qpos")}
    rigs, _ = gripper.fingers(stage, names, samples)
    M = pose(samples, names.index(target))
    visual = gripper.tree(skin)
    options = []
    rejected = {}

    def adaptive():
        yield from candidates(skin, shell, opening, tolerance, rejected)
        if not any(
            all(v is not None and v <= 1 for v in row["contacts_mm"].values())
            and (not opening or row["occluded_fraction"] <= 0.05)
            for _, _, row in options
        ):
            for name, parts in poly.refinements(*skin, opening):
                yield name, parts, {}

    for name, parts, info in adaptive():
        try:
            if not parts or len(parts) > 48:
                raise ValueError("empty or excessive part count")
            for i, p in enumerate(parts):
                p["id"] = f"piece_{i:02d}"
            objects = primitives(parts)
            envelope = usd.proxy_surface(objects)
            proxy = rays.Rays(envelope)
            support_error = abs(float(proxy.lo[2] - shell.lo[2]))
            if support_error > 1:
                raise ValueError("discarded lowest component")
            metric = rays.envelope(shell, proxy)
            surface = metric["p95_mm"]
            miss = metric["silhouette_miss_fraction"]
            seen = proxy.vertical(cells, max(proxy.hi[2], shell.hi[2]) + 1)
            # Penalize filling an opening deduced from downward rays.
            blocked = float(
                np.mean(np.isfinite(seen) & (~np.isfinite(roof) | (seen > roof + 5)))
            )
            shapes = gripper.shapes(objects)
            contacts = {}
            for arm, r in arms.items():
                result = gripper.contact(
                    visual,
                    shapes,
                    rigs[arm],
                    M,
                    r["yaw_world_rad"],
                    np.asarray(r["center_world_m"]) * 1000,
                    np.asarray(r.get("outward_world", [0.0, 0.0, 1.0])),
                )
                contacts[arm] = result.get("error_mm")
            worst = max(
                (x if x is not None else 50 for x in contacts.values()), default=0
            )
            score = (
                worst
                + max(0, worst - 0.8) * 2
                + 0.07 * min(surface, 50)
                + 6 * miss
                + support_error
                + 0.012 * len(parts)
                + blocked * (30 if opening else 3)
            )
            options.append(
                (
                    score,
                    parts,
                    {
                        "method": name,
                        "parts": len(parts),
                        "score": round(score, 5),
                        "surface_p95_mm": surface,
                        "silhouette": miss,
                        "contacts_mm": contacts,
                        "occluded_fraction": round(blocked, 4),
                        "detail": info,
                    },
                )
            )
        except (RuntimeError, ValueError) as e:
            rejected[name] = str(e)
    if not options:
        raise ValueError("no valid proxy: " + str(rejected))
    options.sort(key=lambda row: row[0])
    _, parts, chosen = options[0]
    return parts, {
        "method": chosen["method"],
        "opening": opening,
        "alternatives": [c for _, _, c in options],
        "rejected": rejected,
    }
