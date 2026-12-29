"""Open scene recipe for new environments. SI lengths are full dimensions."""

import math
from pathlib import Path

import numpy as np

from real2sim.assets import factory
from real2sim.engine import read, write
from real2sim.robots import stand
from real2sim.scenes.placement import Shape
from real2sim.scenes.primitives import body, shape
from real2sim.schemas.scene import FRAME, Scene, check, identifier, number, vector
from real2sim.tasks.lounge.supports import collider, fits


def item(v):
    check(
        set(v) >= {"kind", "size_m", "pose", "color", "mass_kg"}
        and set(v)
        <= {
            "kind",
            "size_m",
            "pose",
            "color",
            "mass_kg",
            "roughness",
            "metallic",
            "friction",
            "role",
            "skin",
            "panel",
        },
        "Unexpected object fields",
    )
    check(
        vector(v["pose"], 3)
        and vector(v["color"], 3)
        and vector(v["size_m"], 3, positive=True),
        "Bad pose, color or dimensions",
    )
    check(
        all(
            number(c) and 0 <= c <= 1
            for c in [*v["color"], v.get("roughness", 0.4), v.get("metallic", 0)]
        ),
        "Invalid linear PBR values",
    )
    check(
        v.get("role", "manipulable") in ("manipulable", "clutter"),
        "Unknown object role",
    )
    check(type(v.get("skin", False)) is bool, "Expected skin boolean")
    w, d, h = v["size_m"]
    m = v["mass_kg"]
    check(number(m) and m > 0, "Invalid mass")
    x, y, a = v["pose"]
    footprint = Shape(x, y, w / 2, d / 2, a)
    inertia = [
        m * (d * d + h * h) / 12,
        m * (w * w + h * h) / 12,
        m * (w * w + d * d) / 12,
    ]
    cavity = None
    com = [0, 0, 0]
    kind = v["kind"]
    if kind == "box":
        parts = [shape("solid", "box", [w / 2, d / 2, h / 2])]
    elif kind == "cylinder":
        check(w == d, "Cylinder width and depth must equal diameter")
        footprint = Shape(x, y, w / 2)
        parts = [shape("solid", "cylinder", [w / 2, h / 2])]
        inertia = [m * (3 * w * w / 4 + h * h) / 12] * 2 + [m * w * w / 8]
    elif kind == "tray":
        t = 0.006
        check(min(w, d) > 0.065 and h > 2 * t, "Tray too small")
        cavity = dict(radius_m=min(w, d) / 2 - t, floor_m=t, height_m=h)
        com = [0, 0, h * 0.35]
        parts = [shape("floor", "box", [w / 2, d / 2, t / 2], [0, 0, t / 2])]
        for side, sign in [("a", 1), ("b", -1)]:
            parts.extend(
                [
                    shape(
                        "rail_" + side,
                        "box",
                        [w / 2, t / 2, (h - t) / 2],
                        [0, sign * (d - t) / 2, (h + t) / 2],
                    ),
                    shape(
                        "wall_" + side,
                        "box",
                        [t / 2, d / 2 - t, (h - t) / 2],
                        [sign * (w - t) / 2, 0, (h + t) / 2],
                    ),
                ]
            )
    else:
        raise ValueError("No object adapter for " + kind)
    return (
        footprint,
        body(parts, m, inertia, com, mu=v.get("friction", 0.65), derived=not cavity),
        cavity,
    )


def choose_panel(v, footprint, panels, key):
    # A named deck disambiguates shelves with identical horizontal bounds.
    matches = [
        p
        for p in panels
        if p["id"] == v.get("panel", p["id"]) and fits(footprint, p["polygon"])
    ]
    check(
        len(matches) == 1,
        "Object outside panel or ambiguous shelf, specify panel: " + key,
    )
    area = matches[0]
    if "panel" in v:
        for other in panels:
            if other is area or other["z"] <= area["z"]:
                continue
            xy = np.array(other["polygon"])
            a, b = xy.min(axis=0), xy.max(axis=0)
            ceiling = Shape(*((a + b) / 2), *((b - a) / 2))
            if ceiling.clearance(footprint) <= 0:
                check(
                    area["z"] + v["size_m"][2] + 0.002
                    < other["z"] - other["thickness"],
                    "Insufficient shelf clearance: " + key,
                )
    return matches[0]


def inherited_bodies(req):
    """Layout edits preserve the released object physics, including fitted hulls."""
    if req["mode"] != "adapt":
        return {}
    base = Path(req["base"])
    check(
        factory.checksum(base / "release.json") == req["parent_receipt"],
        "Changed parent release",
    )
    objects = read(base / "request.json")["objects"]
    instances = read(base / "scene_spec.json")["instances"]
    bodies = read(base / "scene/physics_spec.json")["assets"]
    check(objects.keys() == req["objects"].keys(), "Changed parent inventory")
    result = {}
    for key, obj in req["objects"].items():
        check(
            obj == dict(objects[key], pose=obj["pose"]),
            "Only pose changes can inherit physics: " + key,
        )
        result[key] = bodies[instances[key]["asset_id"]]
    return result


def resting_pose(source, pose, original_yaw):
    """Displace the released rigid body and rotate about world Z at its resting height."""
    from scipy.spatial.transform import Rotation

    x, y, yaw = pose
    q = np.array(source["quat_wxyz"], dtype=float)
    check(q.shape == (4,) and np.isclose(np.linalg.norm(q), 1.0), "Bad resting rotation")
    turn = Rotation.from_euler("z", yaw - original_yaw)
    world = turn * Rotation.from_quat(np.roll(q, -1))
    return [x, y, source["position_m"][2]], np.roll(world.as_quat(), 1).tolist()


def prepare(parent, p, req, path):
    scene = p / "scene"
    scene.mkdir()
    (scene / "settle").mkdir()
    key = req["surface"]
    if key == "fixture":
        from .fixtures import describe

        panels, frames = describe(req["fixture"])
        info = {"parts": frames}
    else:
        info = factory.inspect(path)
        panels = info["recipe"]["panels"]
    var=req.get("variation",{})
    relations=var.get("relations",{})
    rig = stand.design(req["stand_height_m"], panels, info["parts"],var.get("mount"))
    initial = dict(np.load(parent / "scene/initial.npz"))
    cal = stand.configure(read(parent / "scene/calibration.json"), initial, rig)
    names = read(parent / "scene/bodies.json")
    if var:
        from real2sim.scenes.variation import configure, place
        configure(initial, cal, names, var)
    objects = req["objects"]
    check(
        not set(objects).intersection(names + ["table"])
        and all(identifier(k) for k in objects),
        "Choose unique task object names outside the reference rig and lounge",
    )
    names = names[:20] + list(objects)
    xyz = initial["xpos"][0, :20].tolist()
    quat = initial["xquat"][0, :20].tolist()
    assets = dict(
        table=dict(
            source="procedural",
            category="support",
            revision=1,
            geometry=dict(panels=panels, package=str(path)),
        )
    )
    shapes = [
        dict(shape="prism", **{k: a[k] for k in ("id", "polygon", "z", "thickness")})
        for a in panels
    ]
    physics = dict(
        table=body(shapes + [collider(i, f) for i, f in enumerate(info["parts"])])
    )
    instances = dict(
        table=dict(asset_id="table", position_m=[0.0, 0.0, 0.0], quat_wxyz=[1, 0, 0, 0])
    )
    cavities = {}
    used = []
    inherited = inherited_bodies(req)
    rest = req.get("resting_objects", [])
    if rest:
        check(inherited and key == "fixture", "Resting poses require inherited fixtures")
        source = read(Path(req["base"]) / "scene_spec.json")["instances"]
        original = read(Path(req["base"]) / "request.json")["objects"]
    for k, v in objects.items():
        f, designed, c = item(v)
        physics[k] = inherited.get(k, designed)
        area = choose_panel(v, f, panels, k)
        check(
            all(
                f.clearance(o) > 0.012
                or area["z"] >= top + 0.002
                or bottom >= area["z"] + v["size_m"][2] + 0.002
                for other,o,bottom,top in used
                if relations.get(k,{}).get("parent")!=other
                and relations.get(other,{}).get("parent")!=k
            ),
            "Overlapping object: " + k,
        )
        used.append((k,f, area["z"], area["z"] + v["size_m"][2]))
        if c:
            cavities[k] = c
        x, y, yaw = v["pose"]
        xyz.append([x, y, area["z"] + (0 if c else v["size_m"][2] / 2) + 0.0002])
        quat.append([math.cos(yaw / 2), 0, 0, math.sin(yaw / 2)])
        if k in rest:
            check(source[k].get("support") == "table" and not c, "Need direct support")
            check(source[k].get("panel") == area["id"], "Changed resting panel")
            xyz[-1], quat[-1] = resting_pose(source[k], v["pose"], original[k]["pose"][2])
        instances[k] = dict(
            asset_id=k, support="table", position_m=xyz[-1], quat_wxyz=quat[-1]
        )
        if key == "fixture" and area["id"] == req["fixture"].get("drawer", {}).get(
            "panel"
        ):
            track = req["fixture"]["drawer"]
            for other in panels:
                if other is not area and other["z"] > area["z"]:
                    check(
                        area["z"] + max(v["size_m"][2], track["height_m"]) + 0.002
                        < other["z"] - other["thickness"],
                        "No drawer headroom for " + k,
                    )
        if req.get("purpose"):
            instances[k].update(role=v.get("role", "manipulable"), panel=area["id"])
        assets[k] = dict(
            source="procedural", category=v["kind"], revision=1, geometry=v
        )
    if var:
        place(objects, physics, instances, cavities, xyz, relations)
    roles = {"purpose": "pick"}
    if not req.get("purpose"):
        target, dest = req["target"], req["container"]
        check(
            target in objects and dest in objects and target != dest,
            "Unknown task roles",
        )
        if dest in cavities:
            check(
                max(objects[target]["size_m"][:2]) < 2 * cavities[dest]["radius_m"],
                "Payload does not fit tray",
            )
        roles = dict(target=target, container=dest)
    spec = dict(
        version=2,
        task=req["task"],
        base_scene_id=req["id"],
        mode=req["mode"],
        units=FRAME,
        provider="blender_environment",
        input_mode=req["input_mode"],
        demonstration_policy=req["motion_policy"],
        asset_source="procedural",
        instances=instances,
        **roles,
        cavities=cavities,
        instruction=req["prompt"],
        support_design=key,
        assumptions=[
            "Environment meshes visual only. Tray inertia and COM estimated. Mass and friction are design priors."
        ],
    )
    Scene(spec, assets, physics).save(p)
    np.savez(
        scene / "initial.npz",
        **dict(initial, xpos=np.array([xyz]), xquat=np.array([quat])),
    )
    write(scene / "bodies.json", names)
    write(scene / "calibration.json", cal)
    write(
        p / "support.json",
        dict(
            parent=str(parent),
            key=key,
            packages={key: str(path)} if path else {},
            **({"fixture": req["fixture"]} if key == "fixture" else {}),
            panels=panels,
            **({"variation":var} if var else {}),
            objects=objects,
            **({"lighting": req["lighting"]} if "lighting" in req else {}),
            **{
                key: req[key] for key in ("inspection_poses", "x5_finish") if key in req
            },
            world="world/environment.usdc",
            mount="independent",
            rig=rig,
            required_pixels={} if req.get("purpose") else {target: 100, dest: 240},
            cameras=read(parent / "real/config.json")["cameras"],
        ),
    )
