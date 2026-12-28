"""Support panels and physical furniture envelopes authored with a Blender room."""

from real2sim.assets.designs import panel, rect
from real2sim.schemas.scene import check, identifier, number, vector


def describe(fixture):
    check(set(fixture) <= {"panels", "walls", "drawer"}, "Unexpected fixture option")
    panels, frames = [], []
    for name, dims in fixture["panels"].items():
        check(identifier(name) and vector(dims, 6), "Invalid support panel")
        x0, x1, y0, y1, z, t = dims
        check(x0 < x1 and y0 < y1 and z > t > 0, "Panel bounds")
        panels.append(panel(name, rect(x0, x1, y0, y1), z, t, "authored"))
    check(panels, "Missing panel")
    for dims in fixture["walls"]:
        check(vector(dims, 6) and min(dims[3:]) > 0, "Invalid furniture collider")
        frames.append(dict(kind="box", center=dims[:3], size=dims[3:]))
    check(len({p["id"] for p in panels}) == len(panels), "Duplicate support id")
    if "drawer" in fixture:
        d = fixture["drawer"]
        check(
            set(d) == {"panel", "travel_m", "height_m"}
            and d["panel"] in fixture["panels"],
            "Invalid drawer description",
        )
        check(
            number(d["travel_m"])
            and 0.05 <= d["travel_m"] <= 0.6
            and number(d["height_m"])
            and 0.025 <= d["height_m"] <= 0.2,
            "Drawer limits",
        )
        x0, x1, y0, y1, z, t = fixture["panels"][d["panel"]]
        check(x1 - x0 > 0.125 and y1 - y0 > 0.06, "Invalid drawer interior")
        h = d["height_m"]
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        for side in (x0, x1):
            frames.append(
                dict(kind="box", center=[side, y, z + h / 2], size=[0.012, y1 - y0, h])
            )
        for side in (y0, y1):
            frames.append(
                dict(kind="box", center=[x, side, z + h / 2], size=[x1 - x0, 0.012, h])
            )
        frames.append(
            dict(
                kind="box", center=[x, y0 - 0.021, z + h / 2], size=[0.125, 0.03, 0.015]
            )
        )
    return panels, frames
