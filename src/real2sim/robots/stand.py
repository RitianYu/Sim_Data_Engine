"""Independent floor frame. Height denotes the top of the plate, in metres."""

from copy import deepcopy

from real2sim.schemas.scene import check, number

NOMINAL = 0.729


def design(height, panels, frames=(), mount=None):
    check(
        number(height) and 0.62 <= height <= 0.90,
        "Stand plate must be 0.62–0.90 m above the floor",
    )
    pieces = []

    def add(name, center, size, finish="graphite"):
        pieces.append(dict(name=name, center=center, size=size, finish=finish))

    add("plate", [0, -0.46, height - 0.016], [0.82, 0.118, 0.032])
    for side, x in (("left", -0.30), ("right", 0.30)):
        add(side + "_foot", [x, -0.632, 0.017], [0.155, 0.44, 0.034])
        add(side + "_sleeve", [x, -0.46, 0.275], [0.094, 0.094, 0.482])
        add(side + "_clamp", [x, -0.46, 0.516], [0.11, 0.11, 0.032], "black")
        add(
            side + "_slide",
            [x, -0.46, (height + 0.5) / 2],
            [0.072, 0.072, height - 0.564],
            "steel",
        )
        add(side + "_pin", [x, -0.523, 0.516], [0.032, 0.016, 0.024], "brass")
    add("brace", [0, -0.46, 0.176], [0.506, 0.052, 0.075])
    # Conservative disjoint half-spaces include every panel, leg and stand part.
    nearest = min(y for panel in panels for x, y in panel["polygon"])
    for f in frames:
        nearest = min(
            nearest,
            f["center"][1] - (f["size"][1] / 2 if f["kind"] == "box" else f["size"][0]),
        )
    gap = nearest - max(p["center"][1] + p["size"][1] / 2 for p in pieces)
    if mount is not None:
        from real2sim.scenes.variation import rigid
        T=rigid(mount)
        gap=nearest-max(T[1,:3]@p["center"] + T[1,3] + abs(T[1,:3])@p["size"]/2 for p in pieces)
        gap=float(gap)
    check(gap >= 0.01, "Furniture intersects stand keep-out")
    return dict(
        model="dual_column_v1",
        height_m=height,
        base_z_m=height + 0.036,
        gap_m=round(gap, 6),
        locked=True,
        parts=pieces,
    )


def calibration(original, rig):
    result = deepcopy(original)
    check(
        abs(result["T_world_base"][2][3] - 0.765) < 1e-6,
        "Expect native reference calibration",
    )
    result["T_world_base"][2][3] = rig["base_z_m"]
    return result


def configure(original, initial, rig):
    initial["xpos"][0, 1:20, 2] += rig["height_m"] - NOMINAL
    return calibration(original, rig)
