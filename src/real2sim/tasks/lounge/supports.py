"""Re-seat movable groups over actual support polygons with one fixed X5 mount."""

from pathlib import Path
import math
import numpy as np
from real2sim.schemas.scene import Scene, check
from real2sim.engine import read, write
from real2sim.assets.designs import panel, rect
from real2sim.assets.factory import inspect
from real2sim.scenes.placement import moved
from real2sim.robots import stand
from .layout import MOVABLE, footprint, Reach


def clearance(point, ring):
    p = np.asarray(point)
    a = np.asarray(ring) - p
    b = np.roll(a, -1, 0)
    d = b - a
    den = np.sum(d * d, axis=1)
    check((den > 1e-14).all(), "Zero-length edge")
    t = np.clip(-np.sum(a * d, axis=1) / den, 0, 1)
    dist = np.linalg.norm(a + d * t[:, None], axis=1).min()
    cross = (a[:, 1] > 0) != (b[:, 1] > 0)
    inside = np.sum(a[cross, 0] - a[cross, 1] * d[cross, 0] / d[cross, 1] > 0) % 2
    return float(dist if inside else -dist)


def fits(shape, ring):
    if len(ring) == 4 and len({x for x, y in ring}) == len({y for x, y in ring}) == 2:
        lo, hi = np.min(ring, axis=0), np.max(ring, axis=0)
        gap = np.minimum([shape.x, shape.y] - lo, hi - [shape.x, shape.y])
        return bool(
            np.all(gap > [shape.project(1, 0) + 0.01, shape.project(0, 1) + 0.01])
        )
    # A bounding circle is conservative for other panels.
    return clearance([shape.x, shape.y], ring) - math.hypot(shape.a, shape.b) > 0.01


def place(bundle, areas, requested):
    check(set(requested) == set(MOVABLE), "Missing prop group")
    groups = {}
    used = []
    for name in MOVABLE:
        shape = footprint(name, *requested[name])
        check(all(shape.clearance(other) > 0.012 for other in used), "Overlap " + name)
        used.append(shape)
        matches = [a for a in areas if fits(shape, a["polygon"])]
        check(len(matches) == 1, "No unique support under " + name)
        groups[name] = matches[0]
    delta = {
        k: [v[0], v[1], v[2] - bundle.spec["variation"]["poses"][k][2]]
        for k, v in requested.items()
    }
    result = moved(bundle, delta)
    for name, obj in result.instances.items():
        if name == "table":
            continue
        k = name
        while result.instances[k]["support"] != "table":
            k = result.instances[k]["support"]
        obj["position_m"][2] += groups[k]["z"] - 0.729
    result.spec["variation"] = {
        "poses": requested,
        "panels": {k: v["id"] for k, v in groups.items()},
    }
    return result


def collider(i, part):
    box = part["kind"] == "box"
    dims = part["size"]
    return dict(
        id="frame" + str(i),
        shape=part["kind"],
        pos_m=part["center"],
        quat_wxyz=[1, 0, 0, 0],
        size_m=[v / 2 for v in dims] if box else [dims[0], dims[1] / 2],
    )


def reach(folder, pos):
    cfg = read(folder / "scene/calibration.json")
    home = np.load(folder / "scene/initial.npz")["qpos"]
    names = read(folder / "scene/bodies.json")
    z = max(o["z"] for o in read(folder / "support.json")["panels"]) + 0.15
    spec = read(folder / "scene_spec.json")
    return Reach(cfg, home).check(
        pos[names.index(spec["target"])],
        pos[names.index(spec["container"])],
        clearance_z=z,
    )


def prepare(
    parent, folder, key, paths, poses, height=stand.NOMINAL, *, inventory=False
):
    scene = folder / "scene"
    scene.mkdir(parents=True)
    (scene / "settle").mkdir()
    (folder / "work").mkdir(exist_ok=True)
    body = Scene.load(parent)
    cal = read(parent / "scene/calibration.json")
    check(
        body.spec["task"] == "apple_transfer"
        and cal.get("profile") == "robodojo_dual_x5",
        "Expected native lounge",
    )
    names = read(parent / "scene/bodies.json")
    initial = dict(np.load(parent / "scene/initial.npz"))
    if key == "walnut":
        panels = [
            panel("original", rect(-0.75, 0.75, -0.38, 0.62), 0.729, 0.047, "walnut")
        ]
        packages = {}
        frames = []
        body.instances["table"]["position_m"][1] = 0.12
    else:
        packages = {key: str(paths[key])}
        parts = inspect(Path(packages[key]))
        panels = parts["recipe"]["panels"]
        check(
            min(y for o in panels for x, y in o["polygon"]) > -0.401,
            "Stand overlaps support",
        )
        body.assets["table"]["geometry"] = dict(panels=panels, packages=packages)
        body.instances["table"]["position_m"] = [0.0, 0.0, 0.0]
        shapes = [
            dict(
                shape="prism", **{k: o[k] for k in ["id", "polygon", "z", "thickness"]}
            )
            for o in panels
        ]
        frames = parts["parts"]
        body.physics["table"]["colliders"] = shapes + [
            collider(i, f) for i, f in enumerate(frames)
        ]
    rig = stand.design(height, panels, frames)
    cal = stand.configure(cal, initial, rig)
    result = place(body, panels, poses)
    result.spec["support_design"] = key
    result.spec["assumptions"] = [
        x for x in result.spec["assumptions"] if not x.startswith("Reading materials")
    ] + [
        "Loose decorative meshes removed. Background is visual only. The support is static."
    ]
    result.spec["instruction"] = "Move the apple from the fruit bowl to the empty bowl."
    result.spec["mode"] = "adapt"
    if inventory:
        result.spec.update(purpose="pick", task="pick")
        for role in ("target", "source_container", "container"):
            result.spec.pop(role, None)
    result.save(folder)
    for i, name in enumerate(names[20:], 20):
        inst = result.instances[name]
        initial["xpos"][0, i] = inst["position_m"]
        initial["xquat"][0, i] = inst["quat_wxyz"]
    np.savez(scene / "initial.npz", **initial)
    write(scene / "bodies.json", names)
    write(scene / "calibration.json", cal)
    write(
        folder / "support.json",
        dict(
            key=key,
            parent=str(parent),
            panels=panels,
            packages=packages,
            mount="independent",
            rig=rig,
            cameras=read(parent / "real/config.json")["cameras"],
        ),
    )
    if inventory:
        return
    report = reach(folder, initial["xpos"][0])
    write(folder / "prescreen.json", report)
    return report["side"]
