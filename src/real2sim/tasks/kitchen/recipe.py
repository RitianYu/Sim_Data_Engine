"""The first scene provider. All fixed assumptions are written to the episode."""

import json
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

from real2sim.robots.kinematics import calibrate, chain, initial, solve
from real2sim.robots.x5 import model
from real2sim.scenes.compile import populate
from real2sim.schemas.scene import FRAME, VERSION, Scene

from .collisions import physics_for
from .expert import phases, plan, table_height
from .spec import PROFILE, ROOT, TABLE, XY, R

ENDPOINTS = ("visual", "scene", "trajectory", "dataset")
TASK = "tomato_in_bowl"
# Outer bounds only. Stems, handle and banana crown are visual details.
BOUNDS_TOLERANCE_M = {
    "tomato": 0.006,
    "bowl": 0.004,
    "mug": 0.012,
    "bottle": 0.004,
    "bananas": 0.030,
}


def resolve(request):
    prompt = request["prompt"].lower()
    layout = dict(XY)
    if not (request["images"] or request["videos"]):
        if not (
            any(s in prompt for s in ("番茄", "西红柿", "tomato"))
            and any(s in prompt for s in ("碗", "bowl"))
        ):
            raise ValueError("This template requires a tomato and a bowl")
        provider = "kitchen_template"
    else:
        if "scene_evidence" not in request:
            raise NotImplementedError(
                "No automatic visual reconstructor installed. Supply a calibrated scene_evidence file or use inspect."
            )
        obs = request["scene_evidence"]["values"]
        if obs.get("frame") != "world_xy_m" or set(obs.get("objects", {})) != {
            "tomato_A",
            "bowl",
        }:
            raise ValueError("Expected world_xy_m and exactly tomato_A and bowl")
        for key, xy in obs["objects"].items():
            xy = np.asarray(xy, dtype=float)
            if xy.shape != (2,) or not np.isfinite(xy).all():
                raise ValueError("Invalid world coordinates")
            if np.max(abs(xy - np.array(XY[key]))) > (
                0.02 if key == "tomato_A" else 0.001
            ):
                raise ValueError(f"{key} outside supported workspace of kitchen expert")
            layout[key] = xy.tolist()
        provider = "calibrated_annotation"
    assets, physics, instances = {}, {}, {}

    def instance(name, asset_id, category, geometry, position, level):
        assets[asset_id] = dict(
            category=category,
            revision=1,
            source="procedural",
            geometry=geometry,
            level=level,
        )
        physics[asset_id] = physics_for(category, geometry)
        instances[name] = dict(
            asset_id=asset_id, position_m=list(position), quat_wxyz=[1, 0, 0, 0]
        )

    x, y, z = TABLE
    instance(
        "table", "oak_table", "table", dict(size_m=[x, y, 0.04]), (0, 0, z - 0.02), "L1"
    )
    for i, (name, r) in enumerate(R.items()):
        instance(
            name,
            f"vine_{int(2000 * r)}mm",
            "tomato",
            dict(radius_m=r, variant=i),
            (*layout[name], z + (r + 0.0003)),
            "L2",
        )
    instance(
        "bowl",
        "steel_bowl",
        "bowl",
        dict(profile_m=[list(point) for point in PROFILE]),
        (*layout["bowl"], z + 0.0001),
        "L3",
    )
    instance(
        "mug",
        "ceramic_mug",
        "mug",
        dict(radius_m=0.044, height_m=0.102),
        (*layout["mug"], z + 0.0002),
        "L2",
    )
    instance(
        "bottle",
        "pet_water",
        "bottle",
        dict(radius_m=0.033),
        (*layout["bottle"], z + 0.0002),
        "L2",
    )
    instance(
        "bananas",
        "banana_bunch",
        "bananas",
        dict(count=4),
        (*layout["bananas"], z + 0.001),
        "L2",
    )
    spec = dict(
        version=VERSION,
        task=TASK,
        base_scene_id="kitchen_oak_001",
        units=dict(FRAME),
        provider=provider,
        mode=request["mode"],
        input_mode=request["input_mode"],
        asset_source=request["asset_source"],
        instances=instances,
        target="tomato_A",
        container="bowl",
        instruction=request["prompt"] or TASK,
        robot="fixed_x5_pair",
        assumptions=[
            "Rigid fruit",
            "Estimated mass, friction and inertia",
            "Solid mug collider",
            "Background is visual only",
        ],
        demonstration_policy="motion_guided"
        if request["input_mode"] == "demonstration"
        else "expert",
        motion_reference=request.get("motion_reference"),
        demonstrator=request.get("demonstrator"),
    )
    return Scene(spec, assets, physics).validate()


def prepare(bundle, scene):
    rig = model()
    populate(rig.find("worldbody"), bundle)
    Image.open(ROOT / "textures/oak_veneer_03.jpg").convert("RGB").resize(
        (1024, 1024)
    ).save(scene / "wood.png")
    ET.indent(rig)
    ET.ElementTree(rig).write(scene / "scene.xml", encoding="unicode")
    c = calibrate(rig)
    mounts = np.asarray(c["T_world_base"]) @ np.asarray(c["T_base_arm_mount"])
    home = []
    for mount, path in zip(mounts, phases(bundle), strict=True):
        _, x, y, z, g = path[0]
        q = solve(
            chain(),
            mount,
            np.array([0.0, 1.94, 1.18, -0.81, 0.0, 0.0]),
            np.array([x, y, table_height(bundle) + z]),
        )
        home.extend([*q, g, g])
    initial(rig, scene, np.asarray(home))


def commands(bundle, scene, dest):
    cfg = json.loads((scene / "calibration.json").read_text())
    t, u, waypoints = plan(cfg, bundle)
    bounds = np.array(
        [
            np.fromstring(j.get("range"), sep=" ")
            for j in ET.parse(scene / "scene.xml").findall(".//joint")
        ]
    )
    if not np.isfinite(u).all() or (u < bounds[:, 0]).any() or (u > bounds[:, 1]).any():
        raise ValueError("Command beyond joint limits")
    if not np.allclose(u[0], np.load(scene / "initial.npz")["qpos"]):
        raise ValueError("Initial joints mismatch")
    np.savez(dest / "commands.npz", t=t, ctrl=u)
    (dest / "waypoints.json").write_text(json.dumps(waypoints, indent=2))
