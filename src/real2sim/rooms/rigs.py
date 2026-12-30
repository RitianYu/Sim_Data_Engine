"""Derive fixed-base work orders from measured, reviewed room supports."""

import re

import numpy as np

from real2sim import engine
from real2sim.harness.fixtures import describe
from real2sim.inputs.arkit.geometry import verify_room
from real2sim.inputs.arkit.intent import _support_panels, _vector
from real2sim.inputs.posed import read_capture
from real2sim.robots.stand import design

from .products import labels, specs


def layout(
    center_m,
    outward,
    size_m,
    height_m,
    thickness_m,
    floor_m,
    items,
    remove=None,
    cabinet=False,
    offset_m=0.0,
    shift_m=0.0,
    open_sightline=False,
):
    center = _vector(center_m, 2)
    n = _vector(outward, 2)
    w, d = _vector(size_m, 2).tolist()
    h, t, floor, offset, yd = _vector(
        [height_m, thickness_m, floor_m, offset_m, shift_m], 5
    ).tolist()
    if np.linalg.norm(n) < 1e-6 or min(w, d) < 0.20 or not 0 < t < h:
        raise ValueError("Invalid station dimensions or direction")
    if (
        not isinstance(items, list)
        or len(items) != 3
        or len(set(items)) != 3
        or not set(items) <= specs.keys()
    ):
        raise ValueError("Choose three distinct products per station")
    if remove is None:
        remove = []
    if (
        not isinstance(remove, list)
        or any(not isinstance(k, str) or not k.strip() for k in remove)
        or type(open_sightline) is not bool
        or type(cabinet) is not bool
    ):
        raise ValueError("Invalid furniture or opening settings")
    fx, fy = -n / np.linalg.norm(n)
    R = np.array([[fy, -fx, 0], [fx, fy, 0], [0, 0, 1.0]])
    T = np.eye(4)
    T[:3, :3] = R
    T[:3, 3] = [offset, -0.32 + d / 2, -floor] - R @ np.array([*center, 0.0])
    panel = [offset - w / 2, offset + w / 2, -0.32, d - 0.32, h, t]
    z = (h - t) / 2
    walls = (
        [[offset, -0.32 + d / 2, z, w - 0.06, d - 0.07, h - t]]
        if cabinet
        else [
            [
                offset + x * (w / 2 - 0.07),
                -0.32 + d / 2 + y * (d / 2 - 0.07),
                z,
                0.05,
                0.05,
                h - t,
            ]
            for x in (-1, 1)
            for y in (-1, 1)
        ]
    )
    objects = {}
    for k, pose in zip(
        items,
        [
            [-0.234, -0.125 + yd, 0.12],
            [0.004, -0.062 + yd, -0.03],
            [0.234, -0.128 + yd, -0.18],
        ],
        strict=True,
    ):
        _, _, _, rgb, width, depth, height, mass = specs[k]
        radius = np.hypot(width, depth) / 2000
        if not (
            panel[0] + radius < pose[0] < panel[1] - radius
            and panel[2] + radius < pose[1] < panel[3] - radius
        ):
            raise ValueError("Payload outside support")
        objects[k] = {
            "kind": "cylinder" if width == depth else "box",
            "size_m": [width / 1000, depth / 1000, height / 1000],
            "pose": pose,
            "color": [
                round((int(rgb[i : i + 2], 16) / 255) ** 2.2, 4) for i in (0, 2, 4)
            ],
            "mass_kg": mass / 1000,
            "friction": 0.61,
            "panel": "counter",
            "skin": True,
        }
    stand = round(max(0.62, min(0.90, h - 0.03)), 5)
    fixture = {"panels": _support_panels(panel, objects), "walls": walls}
    design(stand, *describe(fixture))
    ticket = {
        "mode": "create",
        "through": "scene",
        "purpose": "pick",
        "surface": "fixture",
        "input_mode": "prompt",
        "world": "author.py",
        "prompt": "Independently authored room in metres with a fixed X5 and three graspable products. No scan geometry or input photographs.",
        "evidence_notes": "Support and payload collisions only. Full room visual layer. Static trial, no grasp certified.",
        "x5_finish": "stock",
        "stand_height_m": stand,
        "fixture": fixture,
        "objects": objects,
        "lighting": {
            "sun": 0.42,
            "fill": 0.72,
            "sky": 0.84,
            "panels": [
                {
                    "xyz": [0.36, -0.34, 2.24],
                    "xyz_deg": [0, 0, 0],
                    "size_m": [1.4, 0.85],
                    "rgb": [1, 0.969, 0.91],
                    "intensity": 2400,
                }
            ],
        },
    }
    cfg = {
        "T": T.tolist(),
        "panel": panel,
        "remove": [k.lower() for k in remove],
        "open_sightline": open_sightline,
        "foot_m": (np.linalg.inv(T) @ np.array([0, -0.46, 0, 1]))[:3].tolist(),
    }
    return ticket, cfg


def rigs(capture, blend, stations, out, paper=None):
    info = read_capture(capture)
    spec = engine.read(stations)
    if set(spec) != {"A", "B"}:
        raise ValueError("Provide two separately measured stations A and B")
    return orders_for_sites(
        info["source"]["video_id"], blend, spec, out, paper, capture=capture
    )


def appearance(fields):
    """Optional USD-only adjustments to the authored look, never to physics or cameras."""
    if not isinstance(fields, dict):
        raise TypeError("Expected named surfaces")
    result = {}
    for name, setting in fields.items():
        if (
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(setting, dict)
            or not setting
            or set(setting) - {"uv", "diffuse_gain", "contrast"}
        ):
            raise ValueError("Invalid named surface overrides")
        for key, values in setting.items():
            size = 4 if key == "uv" else 3
            if (
                not isinstance(values, list)
                or len(values) != size
                or any(
                    type(x) not in (float, int) or not np.isfinite(x) for x in values
                )
            ):
                raise ValueError("Invalid UV or linear colour correction")
            if key == "uv":
                u, v, w, h = values
                if min(u, v) < 0 or min(w, h) <= 0 or u + w > 1 or v + h > 1:
                    raise ValueError("UV window outside texture")
            elif min(values) <= 0 or max(values) > 4:
                raise ValueError("Invalid diffuse scale")
        result[name] = setting
    return result


def orders_for_sites(room, blend, spec, out, paper=None, *, capture=None, master=None):
    if not spec or any(
        not re.fullmatch("[A-Za-z][A-Za-z0-9_]*", name) for name in spec
    ):
        raise ValueError("Name every measured site")
    orders = {}
    for side, settings in spec.items():
        fields = dict(settings)
        poses = fields.pop("inspection_poses", None)
        lights = fields.pop("lighting", None)
        materials = appearance(fields.pop("surfaces", {}))
        ticket, cfg = layout(**fields)
        if materials:
            cfg["surfaces"] = materials
        if poses is not None:
            ticket["inspection_poses"] = poses
        if lights is not None:
            ticket["lighting"] = lights
        if any(
            np.allclose(prev["foot_m"][:2], cfg["foot_m"][:2], atol=0.01)
            for _, prev in orders.values()
        ):
            raise ValueError("Provide distinct fixed X5 locations")
        orders[side] = (ticket, cfg)
    out.mkdir(parents=True)
    if capture is not None:
        verify_room(capture, blend, out / "geometry")
    labels(out, {k for t, _ in orders.values() for k in t["objects"]}, paper)
    engine.write(out / "stations.json", spec)
    script = (engine.BASE / "backends/blender/room_layer.py").read_text()
    for side, (ticket, cfg) in orders.items():
        folder = out / side
        folder.mkdir()
        if master:
            ticket["master"] = str(master)
            ticket["prompt"] = (
                engine.read(master / "visual.json")["prompt"] + " · X5 " + side
            )
        ticket["id"] = "r" + re.sub("[^a-zA-Z0-9_]", "_", room) + "_" + side.lower()
        cfg.update(project=str(out), source=str(blend), video_id=room)
        engine.write(folder / "intent.json", ticket)
        engine.write(folder / "layout.json", cfg)
        (folder / "author.py").write_text("room_layout = " + repr(cfg) + "\n" + script)
    return out
