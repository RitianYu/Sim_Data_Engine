"""Shared SI geometry for draft physical descriptions."""

import math


def shape(key, kind, size, pos=(0, 0, 0), quat=(1, 0, 0, 0)):
    return dict(
        id=key, shape=kind, size_m=list(size), pos_m=list(pos), quat_wxyz=list(quat)
    )


def body(colliders, mass=None, inertia=None, com=(0, 0, 0), mu=0.65, derived=False):
    sources = dict(material="estimated", colliders="designed")
    p = dict(
        body="static",
        colliders=colliders,
        sources=sources,
        material=dict(static_friction=mu, dynamic_friction=mu, restitution=0.0),
    )
    if mass is not None:
        p.update(
            body="dynamic",
            mass_kg=mass,
            diagonal_inertia_kg_m2=inertia,
            com_m=list(com),
        )
        sources.update(
            mass_kg="estimated",
            diagonal_inertia_kg_m2="derived" if derived else "estimated",
            com_m="estimated",
        )
    return p


def hollow_cup(radius, height, wall, floor, mass):
    if not 0 < wall < radius or not 0 < floor < height:
        raise ValueError("Invalid cup profile")
    parts = [
        shape("floor", "cylinder", [radius - wall / 2, floor / 2], [0, 0, floor / 2])
    ]
    for i in range(32):
        a = 2 * math.pi * i / 32
        r = radius - wall / 2
        parts.append(
            shape(
                f"side_{i}",
                "box",
                [
                    wall / 2,
                    radius * math.tan(math.pi / 32) + 0.0001,
                    (height - floor) / 2,
                ],
                [r * math.cos(a), r * math.sin(a), (height + floor) / 2],
                [math.cos(a / 2), 0, 0, math.sin(a / 2)],
            )
        )
    inertia = mass * (6 * r * r + height * height) / 12
    return body(
        parts,
        mass,
        [inertia, inertia, mass * r * r],
        (0, 0, height * 0.45),
        derived=True,
    )


def bowl_shapes(profile, floor_radius=0.053):
    parts = [shape("bowl_floor", "cylinder", [floor_radius, 0.0025], (0, 0, 0.0025))]
    for layer, ((r0, z0), (r1, z1)) in enumerate(zip(profile, profile[1:])):
        for i in range(32):
            a = 2 * math.pi * i / 32
            r = (r0 + r1) / 2 - 0.0005
            theta = math.atan2(r1 - r0, z1 - z0)
            ca, sa = math.cos(a / 2), math.sin(a / 2)
            ct, st = math.cos(theta / 2), math.sin(theta / 2)
            parts.append(
                shape(
                    f"wall{layer}_{i}",
                    "box",
                    (
                        0.0017,
                        r1 * math.tan(math.pi / 32) + 0.00015,
                        math.hypot(r1 - r0, z1 - z0) / 2 + 0.0004,
                    ),
                    (r * math.cos(a), r * math.sin(a), (z0 + z1) / 2),
                    (ca * ct, -sa * st, ca * st, sa * ct),
                )
            )
    return parts
