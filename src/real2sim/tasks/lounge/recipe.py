"""Layout, design intent and SI proxy descriptions for the lounge design."""

from xml.etree import ElementTree as ET
import os
from pathlib import Path
import json
from math import cos, sin, pi
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation
from real2sim.robots.x5 import model
from real2sim.robots.kinematics import calibrate, chain, initial, solve
from real2sim.schemas.scene import FRAME, VERSION, Scene, check
from real2sim.scenes.compile import populate
from real2sim.scenes.primitives import body, bowl_shapes, shape, hollow_cup

ENDPOINTS = ("visual", "scene")
BOUNDS_TOLERANCE_M = dict(
    bowl=0.004,
    # Visual stems affect height but cannot justify lateral offsets.
    apple=dict(lateral=0.004, procedural=0.021, simready=0.009),
    pear=dict(lateral=0.004, procedural=0.032, simready=0.009),
    mug=0.015,
    bottle=0.012,
    holder=0.005,
    pencil=0.002,
    cloth=0.024,
)
Z = 0.729
PROFILE = [
    [0.067, 0.002],
    [0.078, 0.008],
    [0.087, 0.018],
    [0.094, 0.033],
    [0.098, 0.052],
    [0.098, 0.061],
]
SOURCE = (0.132, -0.110)
DEST = (-0.111, -0.146)


def resolve(request):
    if request["input_mode"] != "prompt" or request["videos"]:
        raise NotImplementedError(
            "The authored lounge accepts text and a registered photo/edit pair"
        )
    style = None
    if request["images"]:
        from .reference import read_style

        style = read_style(request)
    prompt = request["prompt"].lower()
    check(
        all(
            a in prompt or b in prompt
            for a, b in [
                ("苹果", "apple"),
                ("梨", "pear"),
                ("碗", "bowl"),
                ("客厅", "living room"),
            ]
        ),
        "This design is specific to the living-room apple transfer",
    )
    assets, physics, instances = {}, {}, {}

    def put(
        name, category, geo, draft, pos, rotation=None, asset_id=None, support="table"
    ):
        key = asset_id or name
        assets[key] = dict(
            category=category,
            revision=1,
            source="procedural",
            geometry=geo,
            level="L1" if name == "table" else "L2",
        )
        physics[key] = draft
        q = (
            [1, 0, 0, 0]
            if rotation is None
            else rotation.as_quat(scalar_first=True).tolist()
        )
        instances[name] = dict(
            asset_id=key, position_m=list(map(float, pos)), quat_wxyz=q, support=support
        )

    def disk(r, h, m):
        return body(
            [shape("wall_envelope", "cylinder", [r, h / 2], [0, 0, h / 2])],
            m,
            [m * (3 * r * r + h * h) / 12] * 2 + [m * r * r / 2],
            (0, 0, h / 2),
        )

    def pencil(length):
        item = disk(0.004, length, 0.008)
        # Three inscribed rectangular prisms cover a hexagonal shaft.
        item["colliders"] = [
            shape(
                "shaft" + str(i),
                "box",
                [0.002, 0.004 * cos(pi / 6), length / 2],
                [0, 0, length / 2],
                [cos(i * pi / 6), 0, 0, sin(i * pi / 6)],
            )
            for i in range(3)
        ]
        return item

    put(
        "table",
        "table",
        dict(size_m=[1.5, 1, 0.047]),
        body([shape("table", "box", [0.75, 0.5, 0.0235])]),
        (0, 0, Z - 0.0235),
        support="floor",
    )
    for name, xy in (("fruit_bowl", SOURCE), ("empty_bowl", DEST)):
        put(
            name,
            "bowl",
            dict(profile_m=PROFILE, diameter_m=0.2),
            body(
                bowl_shapes(PROFILE, 0.067),
                0.204,
                [0.00072, 0.00072, 0.00105],
                (0, 0, 0.027),
            ),
            (*xy, Z),
            asset_id="spun_steel_200",
        )
    put(
        "apple",
        "apple",
        dict(radius_m=0.036),
        body(
            [
                shape("skin", "sphere", [0.0336]),
                shape("foot", "cylinder", [0.012, 0.001], [0, 0, -0.0326]),
            ],
            0.145,
            [0.000078] * 3,
        ),
        (SOURCE[0] + 0.036, SOURCE[1] - 0.017, Z + 0.03855),
        support="fruit_bowl",
    )
    put(
        "pear",
        "pear",
        dict(radius_m=0.035),
        body(
            [
                shape("belly", "sphere", [0.034]),
                shape("foot", "cylinder", [0.011, 0.001], [0, 0, -0.031]),
                shape("neck", "sphere", [0.020], [0, 0, 0.042]),
            ],
            0.16,
            [0.000145, 0.000145, 0.000092],
            (0, 0, 0.012),
        ),
        (SOURCE[0] - 0.036, SOURCE[1] + 0.014, Z + 0.03968),
        Rotation.from_euler("xy", [-0.11, -0.19]),
        support="fruit_bowl",
    )
    cup = hollow_cup(0.044, 0.098, 0.004, 0.009, 0.34)
    cup["colliders"].append(
        shape("handle", "box", [0.018, 0.007, 0.032], [0.060, 0, 0.050])
    )
    put(
        "blue_mug",
        "mug",
        dict(radius_m=0.044, height_m=0.098),
        cup,
        (-0.396, -0.057, Z),
        Rotation.from_euler("z", 3.7),
    )
    put(
        "cola",
        "bottle",
        dict(radius_m=0.034, length_m=0.227),
        disk(0.034, 0.227, 0.5),
        (0.342, -0.005, Z + 0.034),
        Rotation.from_euler("ZYX", [0.34, pi / 2, 0]),
    )
    put(
        "pencil_cup",
        "holder",
        dict(radius_m=0.043, height_m=0.105),
        hollow_cup(0.043, 0.105, 0.006, 0.005, 0.20),
        (-0.070, 0.324, Z),
    )
    for i, (angle, length, color) in enumerate(
        ((3.39, 0.196, "E3AC38"), (1.45, 0.177, "35584C"), (-0.48, 0.188, "CD573B"))
    ):
        axis = np.array([cos(angle), sin(angle)])
        pos = np.array([-0.070, 0.324]) + 0.007 * axis
        put(
            f"pencil_{i + 1}",
            "pencil",
            dict(length_m=length, color=color),
            pencil(length),
            (*pos, Z + 0.006),
            Rotation.from_euler("ZY", [angle, 0.257]),
            support="pencil_cup",
        )
    put(
        "rag",
        "cloth",
        dict(size_m=[0.248, 0.176]),
        body(
            [shape("envelope", "box", [0.124, 0.088, 0.010], [0, 0, 0.010])],
            0.055,
            [0.00015, 0.00029, 0.00042],
            (0, 0, 0.01),
        ),
        (0.516, -0.208, Z - 0.0005),
        Rotation.from_euler("z", -0.28),
    )
    spec = dict(
        version=VERSION,
        task=request["task"],
        base_scene_id="lounge_walnut_001",
        units=dict(FRAME),
        provider="authored_blender",
        mode=request["mode"],
        input_mode="prompt",
        asset_source="procedural",
        target="apple",
        source_container="fruit_bowl",
        container="empty_bowl",
        instances=instances,
        instruction=request["prompt"],
        robot="fixed_x5_pair",
        demonstration_policy="expert",
        assumptions=[
            "Static scene only after PhysX acceptance. No task trajectory.",
            "Capped cola bottle on its side.",
            "Designed rigid proxies. Cloth is a rigid envelope. The cup handle uses an envelope.",
            "Reading materials, remote, glasses, stationery, furniture and other decor are visual only.",
        ],
    )
    spec["settle_steps"] = 3000
    spec["cavities"] = {
        name: dict(radius_m=r, height_m=h, floor_m=f)
        for name, r, h, f in [
            ("fruit_bowl", 0.096, 0.0646, 0.005),
            ("empty_bowl", 0.096, 0.0646, 0.005),
            ("blue_mug", 0.039, 0.098, 0.009),
            ("pencil_cup", 0.037, 0.105, 0.005),
        ]
    }
    if style:
        spec.update(
            style_reference=style,
            bakes={
                "Gala apple": "apple.png",
                "Conference pear": "pear.png",
                "Painted canvas": "painting.png",
            },
            lighting={
                "fill": 8.0,
                "sun": 1.65,
                "dome": 3.3,
                "camera_backdrop": "Sky out of focus",
            },
            provider="authored_reference_blender",
            base_scene_id="lounge_sunroom_001",
        )
    if request.get("asset_source") == "hybrid":
        from .replacements import replace

        replace(request, spec, assets, physics)
    return Scene(spec, assets, physics).validate()


def prepare(bundle, scene):
    rig = model()
    populate(rig.find("worldbody"), bundle)
    ET.indent(rig)
    ET.ElementTree(rig).write(scene / "scene.xml", encoding="unicode")
    cfg = calibrate(rig)
    mounts = np.array(cfg["T_world_base"]) @ np.asarray(cfg["T_base_arm_mount"])
    home = []
    for mount, x in zip(mounts, [-0.234, 0.232], strict=True):
        q = solve(
            chain(),
            mount,
            np.array([0.0, 1.94, 1.18, -0.81, 0.0, 0.0]),
            np.array([x, -0.071, 0.93]),
        )
        home.extend([*q, 0.038, 0.038])
    limits = np.array(
        [np.fromstring(j.get("range"), sep=" ") for j in rig.findall(".//joint")]
    )
    check(
        np.all((home >= limits[:, 0]) & (home <= limits[:, 1])),
        "Invalid static arm pose",
    )
    initial(rig, scene, np.array(home))
    # Store a diffuse reference alongside the full shader embedded in the .blend.
    with Image.open(Path(os.environ["REAL2SIM_ASSETS"]) / "textures/oak_veneer_03.jpg") as base:
        tex = np.asarray(base.convert("RGB").resize((2048, 2048)), float)
        tone = np.clip((tex.mean(axis=2, keepdims=True) - 204) * 1.64 + 62, 18, 144)
        Image.fromarray((tone * [1.03, 0.647, 0.446]).astype("uint8")).save(
            scene / "wood.png"
        )


def inspect_visual(folder, bundle):
    scene = folder / "scene"
    groups = json.loads((scene / "materials.json").read_text())["groups"]
    inst = bundle.instances
    supports = {}
    photos = json.loads((folder / "preview/settings.json").read_text())["images"]
    check(
        {"review_detail", "review_oblique", "review_layout"} <= photos.keys(),
        "Missing lounge views",
    )
    for view in ("cam_head", "review_detail"):
        counts = photos[view]["visibility"]["first_hits"]
        for item in ("apple", "pear", "empty_bowl", "fruit_bowl"):
            check(counts.get(item, 0) >= 8, f"{view} misses {item}")
    with np.load(scene / "buffers.npz") as d:

        def vertices(name):
            return np.concatenate(
                [d[k + "v"] for k, body, mat in groups if body == name]
            )

        table = np.concatenate(
            [
                d[k + "v"]
                for k, body, mat in groups
                if body == "world" and mat == "Smoked walnut tabletop"
            ]
        )
        dims = table.max(0) - table.min(0)
        check(
            np.allclose(dims, bundle.geometry("table")["size_m"], atol=1e-5),
            "Table geometry mismatch",
        )
        diameters = {}
        for name in ["fruit_bowl", "empty_bowl"]:
            size = np.ptp(vertices(name), axis=0)
            check(np.allclose(size[:2], 0.2, atol=1e-5), "Bad bowl diameter")
            diameters[name] = round(float(size[0]), 5)
        for name, item in inst.items():
            if item["support"] != "table":
                continue
            rotation = Rotation.from_quat(item["quat_wxyz"], scalar_first=True)
            world = rotation.apply(vertices(name)) + item["position_m"]
            gap = float(world[:, 2].min() - table[:, 2].max())
            check(
                -0.0003 <= gap <= 0.0015,
                f"{name} crosses or floats over the table: {gap:.5f}m",
            )
            check((abs(world[:, :2]) <= [0.75, 0.50]).all(), f"{name} outside tabletop")
            supports[name] = round(1000 * gap, 3)
        origin = np.asarray(inst["fruit_bowl"]["position_m"])
        for name in ("apple", "pear"):
            obj = inst[name]
            check(
                obj["support"] == "fruit_bowl"
                and np.linalg.norm(origin[:2] - obj["position_m"][:2])
                + bundle.geometry(name)["radius_m"]
                < 0.096,
                "Fruit outside bowl",
            )
        pens = [k for k, i in inst.items() if i["support"] == "pencil_cup"]
        check(len(pens) == 3, "Expected three pencils")
        check(
            not any(i["support"] == "empty_bowl" for i in inst.values()),
            "Non-empty destination",
        )
        axis = Rotation.from_quat(
            inst["cola"]["quat_wxyz"], scalar_first=True
        ).as_matrix()[:, 2]
        check(abs(axis[2]) < 1e-5, "Bottle must lie on its side")
    return dict(
        table_gap_mm=supports,
        table_m=np.round(dims.astype(float), 5).tolist(),
        diameters_m=diameters,
        pencils=pens,
        cola_axis=axis.tolist(),
        physics_verified=False,
    )
