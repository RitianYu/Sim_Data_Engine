"""Reference task for the original two-bowl transfer."""

import numpy as np

from real2sim.grasp.paths import bend, build, recipe


def propose(spec, panels, cal, names, xyz, q, variant=0):
    if (spec["task"], spec["target"], spec["source_container"], spec["container"]) != (
        "apple_transfer",
        "apple",
        "fruit_bowl",
        "empty_bowl",
    ):
        raise ValueError("unsupported cuRobo task roles")
    W = np.linalg.inv(cal["T_world_base"])

    def base(name):
        return (W @ np.r_[xyz[names.index(name)], 1])[:3]

    a = base("apple")
    b = base("empty_bowl")
    rim = b[2] + spec["cavities"]["empty_bowl"]["height_m"]
    top = max(rim + 0.051, a[2] + 0.14)
    target = b[:2] + [-0.010, 0.003]

    def route(home, move, add):
        params = recipe(variant)
        yaw = np.deg2rad(params["yaw_deg"])
        if variant:
            move(
                "inbound",
                bend(home[:2, 3], a[:2], params["inbound_m"]),
                max(a[2] + 0.10, params["overhead_m"]),
                yaw=(np.pi / 2 + yaw) / 2,
            )
        move("approach", a[:2], a[2] + 0.127, yaw=yaw)
        move("pick", a[:2], a[2] + 0.002, yaw=yaw)
        move("lift", a[:2], top + params["rise_m"] * 0.5, yaw=yaw)
        if variant:
            move(
                "transit",
                bend(a[:2], target, params["transit_m"]),
                top + params["rise_m"],
                -0.26,
                yaw / 2,
            )
        move("carry", target, top, -0.52)
        move("place", target, b[2] + 0.056, -0.52)
        move("withdraw", target, top + 0.006, -0.52)
        add("home", home)

    return build(cal, panels, q, route)
