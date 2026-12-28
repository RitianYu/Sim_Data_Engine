"""Kitchen physics priors. Geometry parameters also drive the Blender model."""

from real2sim.scenes.primitives import shape, body, bowl_shapes

from .spec import banana


def physics_for(category, geom):
    if category == "table":
        return body([shape("table", "box", [x / 2 for x in geom["size_m"]])])
    if category == "tomato":
        r = geom["radius_m"]
        m = 0.124 if geom["variant"] == 0 else 0.144
        return body(
            [shape("skin", "sphere", [r])],
            m,
            [0.4 * m * r * r] * 3,
            mu=0.79,
            derived=True,
        )
    if category == "bowl":
        return body(
            bowl_shapes(geom["profile_m"]),
            0.238,
            [0.00095, 0.00095, 0.00148],
            (0, 0, 0.038),
        )
    if category == "mug":
        h = geom["height_m"] / 2
        return body(
            [
                shape("g0", "cylinder", (geom["radius_m"], h), (0, 0, h)),
                shape("g1", "box", (0.017, 0.009, 0.027), (0.058, 0, 0.054)),
            ],
            0.305,
            [0.00058, 0.00055, 0.00044],
            (0.006, 0, 0.048),
        )
    if category == "bottle":
        return body(
            [
                shape("g0", "cylinder", (geom["radius_m"], 0.085), (0, 0, 0.085)),
                shape("g1", "cylinder", (0.016, 0.02), (0, 0, 0.19)),
            ],
            0.31,
            [0.00092, 0.00092, 0.0002],
            (0, 0, 0.07),
        )
    if category == "bananas":
        parts = []
        for i in range(geom["count"]):
            for j in range(7):
                a, ra = banana(i, j / 7)
                b, rb = banana(i, (j + 1) / 7)
                parts.append(
                    dict(
                        id=f"g{len(parts)}",
                        shape="capsule",
                        size_m=[(ra + rb) / 2],
                        endpoints_m=[*a, *b],
                    )
                )
        return body(parts, 0.57, [0.0015, 0.0032, 0.0036], (0, 0, 0.047))
    raise ValueError(f"Unknown kitchen geometry {category}")
