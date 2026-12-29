"""Reproducible object, installation and illumination samples for shelf and desk layouts."""

import copy
import math
import numpy as np
from real2sim.engine import read
from real2sim.schemas.scene import check, vector
from real2sim.harness.objects import item, choose_panel
from real2sim.scenes.placement import Shape
from real2sim.harness.fixtures import describe
from real2sim.robots.stand import design
from .variation import validate, contained

# Exposure and direction are independent of the robot and packing draws.
LIGHTS = [
    (1.12, 1.02, 1.08, [1, 0.98, 0.93], 3),
    (2.15, 1.34, 1.36, [1, 0.98, 0.93], 1.4),
    (0.39, 0.59, 0.63, [0.81, 0.89, 1], 6),
    (1.43, 0.86, 0.77, [1, 0.80, 0.59], 1.2),
    (0.62, 1.15, 1.26, [0.73, 0.91, 1], 7),
    (2.7, 0.64, 0.63, [1, 0.95, 0.81], 0.7),
    (0.48, 0.76, 0.69, [1, 0.82, 0.68], 8),
    (0.94, 1.36, 1.16, [1, 1, 0.95], 10),
    (1.8, 0.74, 0.88, [0.91, 0.97, 1], 2),
    (1.06, 1.13, 0.86, [1, 0.92, 0.82], 4),
]


def parameters(rng, index, gap, relations):
    angle = float(rng.uniform(1.2, 6)) * rng.choice([-1.0, 1.0])
    dy = min(
        rng.uniform(-0.045, 0.035),
        gap - 0.016 - 0.43 * abs(math.sin(math.radians(angle))),
    )
    sun, fill, sky, color, angle_light = LIGHTS[index % len(LIGHTS)]
    delta = rng.uniform(-1, 1, (2, 6)) * [0.21, 0.089, 0.084, 0.105, 0.1, 0.25]
    # Shift the shoulder and counter-rotate the wrist to keep the tips in view.
    delta[:, 2] = delta[:, 1] + rng.uniform(-0.045, 0.045, 2)
    widths = [0.0002, 0.014, 0.03, 0.041, 0.043]
    return dict(
        mount=[
            round(float(rng.uniform(-0.072, 0.072)), 5),
            round(float(dy), 5),
            round(float(angle), 4),
        ],
        head_deg=rng.uniform([-3.6, -3.6, -2], [3.6, 3.6, 2]).round(4).tolist(),
        head_m=rng.uniform([0.002, -0.009, -0.010], [0.012, 0.009, 0.001])
        .round(5)
        .tolist(),
        joint_delta=delta.ravel().round(6).tolist(),
        finger_m=[widths[index % 5], widths[(index * 3 + 2 + index // 5) % 5]],
        light=dict(
            sun=sun,
            fill=fill,
            sky=sky,
            rgb=color,
            angle=angle_light,
            yaw=round(float(rng.uniform(-47, 47)), 2),
        ),
        relations=relations,
    )


def layout(objects, fixture, rng, index, rels, disks):
    panels, frames = describe(fixture)
    style = index % 5
    props = copy.deepcopy(objects)
    roots = [k for k in props if k not in rels]
    for attempt in range(70):
        rng.shuffle(roots)
        roots.sort(
            key=lambda k: -math.prod(props[k]["size_m"][:2]) * rng.uniform(0.65, 1.3)
        )
        used = []
        for key in roots:
            v = props[key]
            x0, x1, y0, y1, z, _ = fixture["panels"][v["panel"]]
            peers = [o["pose"] for o in objects.values() if o["panel"] == v["panel"]]
            x0 = max(x0, -0.465)
            x1 = min(x1, 0.465)
            y0 = max(y0, min(p[1] for p in peers) - 0.135)
            y1 = min(y1, max(p[1] for p in peers) + 0.132)
            w, d, h = v["size_m"]
            for trial in range(90):
                a = float(rng.uniform(-0.5, 0.5))
                if v["kind"] == "cylinder":
                    a = float(rng.uniform(-math.pi, math.pi))
                if v["kind"] == "box" and style in (2, 4):
                    a += rng.choice([0, math.pi / 2, -math.pi / 2])
                if style in (1, 3) and v["kind"] != "cylinder":
                    a = float(rng.uniform(-0.14, 0.14))
                v["pose"] = [0, 0, float(a)]
                f = item(v)[0]
                mx, my = f.project(1, 0) + 0.014, f.project(0, 1) + 0.014
                if x1 - x0 < 2 * mx or y1 - y0 < 2 * my:
                    continue
                u, t = rng.random(2)
                if trial < 45:
                    if style == 1:
                        t = 0.08 if rng.random() < 0.5 else 0.88
                    if style == 2:
                        u = min(
                            0.98, max(0.02, rng.normal(0.3 if index % 2 else 0.7, 0.20))
                        )
                    if style == 3:
                        t = np.clip(0.14 + 0.69 * u + rng.normal(0, 0.11), 0.02, 0.98)
                    if style == 4:
                        u = rng.choice([0.18, 0.82]) + rng.uniform(-0.16, 0.16)
                x = x0 + mx + u * (x1 - x0 - 2 * mx)
                y = y0 + my + t * (y1 - y0 - 2 * my)
                v["pose"] = np.round([x, y, a], 5).tolist()
                f = item(v)[0]
                if v["panel"] in disks and not contained(v, disks[v["panel"]]):
                    continue
                if any(
                    f.clearance(q) < 0.017 and z < high + 0.002 and z + h + 0.002 > low
                    for q, low, high in used
                ):
                    continue
                if any(
                    z + (0.001) > c[2] - s[2] / 2
                    and z < c[2] + s[2] / 2 - 0.001
                    and Shape(*c[:2], s[0] / 2, s[1] / 2).clearance(f) < 0.005
                    for c, s in [(wall[:3], wall[3:]) for wall in fixture["walls"]]
                ):
                    continue
                try:
                    choose_panel(v, f, panels, key)
                except ValueError:
                    continue
                used.append((f, z, z + h))
                break
            else:
                break
        else:
            for k, r in rels.items():
                parent = props[r["parent"]]
                x, y, a = parent["pose"]
                if r["kind"] == "inside":
                    x += rng.uniform(-0.012, 0.012)
                    y += rng.uniform(-0.01, 0.01)
                    a = float(rng.uniform(-2, 2))
                props[k]["pose"] = np.round([x, y, a], 5).tolist()
            return {k: v["pose"] for k, v in props.items()}
    raise ValueError("No feasible packing within layout budget")


def sample(parent, index, seed, relations=None, disks=None):
    rng = np.random.default_rng(seed)
    orig = read(parent / "request.json")
    check(
        orig.get("purpose") == "pick" and orig["surface"] == "fixture",
        "Expected signed Pick fixture",
    )
    panels, frames = describe(orig["fixture"])
    height = round(
        float(np.clip(orig["stand_height_m"] + rng.uniform(-0.045, 0.05), 0.62, 0.9)), 5
    )
    if height == orig["stand_height_m"]:
        height = round(0.62 + float(rng.uniform(0.004, 0.033)), 5)
    rig = design(height, panels, frames)
    if relations is None:
        relations = {}
    check(
        isinstance(relations, dict)
        and all(
            isinstance(r, dict)
            and set(r) == {"parent", "kind"}
            and isinstance(r["parent"], str)
            and r["parent"] in orig["objects"]
            and k in orig["objects"]
            and r["parent"] not in relations
            and r["kind"] in ("inside", "stack")
            for k, r in relations.items()
        ),
        "Expected named children and independent parents",
    )
    check(
        len(set(r["parent"] for r in relations.values())) == len(relations),
        "Sampler supports one item per parent",
    )
    v = parameters(rng, index, rig["gap_m"], relations)
    # Recess both wrists in front of tiered storage rather than inside an upper shelf.
    if max(x["z"] for x in panels) > height + 0.1:
        v["mount"][1] = round(float(rng.uniform(-0.08, -0.051)), 5)
        v["mount"][2] *= 0.6
        v["joint_delta"] = [x * 0.67 for x in v["joint_delta"]]
    design(height, panels, frames, v["mount"])
    if disks is not None:
        check(
            isinstance(disks, dict)
            and all(
                vector(d, 3) and d[2] > 0 and k in orig["fixture"]["panels"]
                for k, d in disks.items()
            ),
            "Expected disk map",
        )
        v["disks"] = disks
    poses = layout(orig["objects"], orig["fixture"], rng, index, relations, disks or {})
    validate(v, {k: dict(o, pose=poses[k]) for k, o in orig["objects"].items()})
    return dict(
        mode="adapt",
        through="scene",
        base="library:" + parent.name,
        id=f"{parent.name}_v{index:03}_{seed}",
        purpose="pick",
        surface="fixture",
        stand_height_m=height,
        x5_finish="stock",
        prompt="Vary the Pick layout, support relations, lighting, fixed X5 installation, initial joints, finger openings and head extrinsics. Stop at scene.",
        poses=poses,
        variation=v,
    )
