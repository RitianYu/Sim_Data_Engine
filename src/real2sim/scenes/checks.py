"""Contract checks before planning, independent of a particular renderer."""

import hashlib
import json
from xml.etree import ElementTree as ET

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.schemas.scene import Scene, check

VISUAL_FILES = ["request.json", "scene_spec.json"] + [
    "scene/" + x
    for x in (
        "assets.json",
        "physics_spec.json",
        "scene.xml",
        "calibration.json",
        "initial.npz",
        "bodies.json",
        "scene.blend",
        "materials.json",
        "buffers.npz",
        "wood.png",
        "alignment.json",
    )
]
SCENE_FILES = [
    "work/visual.json",
    "scene/ready.usdc",
    "scene/settle/raw.npz",
    "scene/settle/contacts.npz",
    "scene/settle/validation.json",
    "work/settle/complete.json",
    "work/settle/exit",
]
TRAJECTORY_FILES = [
    "work/visual.json",
    "plan/commands.npz",
    "plan/waypoints.json",
    "work/simulate/exit",
    "work/simulate/complete.json",
] + [
    "physics/" + x
    for x in (
        "physics.usdc",
        "raw.npz",
        "events.json",
        "contacts.npz",
        "validation.json",
        "calibration.json",
        "bodies.json",
        "trajectory_25hz.npz",
        "physics_500hz.npz",
    )
]


def digest(folder, files):
    hashes = {}
    for name in files:
        with (folder / name).open("rb") as f:
            hashes[name] = hashlib.file_digest(f, "sha256").hexdigest()
    return hashes


def visual_files(bundle):
    files = bundle.spec.get("bakes", {})
    check(
        all(
            name.endswith(".png") and name[:-4].isidentifier()
            for name in files.values()
        ),
        "Invalid bake file",
    )
    return VISUAL_FILES + ["scene/" + name for name in files.values()]


def checked_scene(folder, trajectory=False):
    bundle = Scene.load(folder)
    for stage, files in (
        ("visual", visual_files(bundle)),
        ("trajectory", TRAJECTORY_FILES),
    ):
        record = json.loads((folder / "work" / (stage + ".json")).read_text())
        check(record == digest(folder, files), f"Stale {stage} checkpoint")
        if not trajectory:
            break
    if bundle.spec["asset_source"] == "hybrid":
        from .library import verify

        verify(bundle)
    if trajectory:
        verify_ready(folder, bundle)
    return bundle


def scene_files(bundle):
    return (
        SCENE_FILES
        + (["scene/settle/probes.json"] if bundle.spec.get("cavities") else [])
        + (
            ["scene/settle/native.json"]
            if bundle.spec["asset_source"] == "hybrid"
            else []
        )
    )


def verify_ready(folder, bundle):
    from .settle import evaluate

    if bundle.spec.get("cavities") or bundle.spec["asset_source"] == "hybrid":
        from real2sim.tasks import plugin

        expected = alignment(
            folder, plugin(bundle.spec["task"], "recipe").BOUNDS_TOLERANCE_M
        )
        check(
            expected == json.loads((folder / "scene/alignment.json").read_text()),
            "Stale proxy alignment",
        )

    record = json.loads((folder / "work/scene.json").read_text())
    check(record == digest(folder, scene_files(bundle)), "Stale scene checkpoint")
    actual = evaluate(folder, bundle)
    check(
        actual["passed"]
        and actual == json.loads((folder / "scene/settle/validation.json").read_text()),
        "Invalid scene probe",
    )


def collider_bounds(colliders):
    lo, hi = [], []
    for g in colliders:
        size = np.array(g["size_m"])
        if g["shape"] == "capsule":
            seg = np.array(g["endpoints_m"]).reshape(2, 3)
            lo.append(seg.min(0) - size[0])
            hi.append(seg.max(0) + size[0])
            continue
        center = np.array(g["pos_m"])
        axes = Rotation.from_quat(np.roll(g["quat_wxyz"], -1)).as_matrix()
        if g["shape"] == "box":
            half = abs(axes) @ size
        elif g["shape"] == "cylinder":
            half = (
                np.linalg.norm(axes[:, :2], axis=1) * size[0]
                + abs(axes[:, 2]) * size[1]
            )
        else:
            half = size[0]
        lo.append(center - half)
        hi.append(center + half)
    return np.min(lo, axis=0), np.max(hi, axis=0)


def alignment(folder, tolerances_m):
    bundle = Scene.load(folder)
    scene = folder / "scene"
    groups = json.loads((scene / "materials.json").read_text())["groups"]
    names = json.loads((scene / "bodies.json").read_text())
    check(len(set(names)) == len(names), "Duplicate rigid body")
    world = ET.parse(scene / "scene.xml").find("worldbody")
    report = {}
    with (
        np.load(scene / "buffers.npz") as arrays,
        np.load(scene / "initial.npz") as initial,
    ):
        for name, obj in bundle.instances.items():
            p = bundle.body(name)
            if p["body"] == "static":
                box = world.find(f"geom[@name='{name}']")
                check(
                    box is not None
                    and np.allclose(
                        np.fromstring(box.get("size"), sep=" ") * 2,
                        bundle.geometry(name)["size_m"],
                        rtol=0,
                        atol=1e-8,
                    ),
                    "Wrong support geometry",
                )
                continue
            idx = names.index(name)
            check(
                np.allclose(
                    initial["xpos"][0, idx], obj["position_m"], rtol=0, atol=1e-7
                )
                and np.isclose(
                    abs(initial["xquat"][0, idx] @ obj["quat_wxyz"]),
                    1,
                    rtol=0,
                    atol=1e-7,
                ),
                f"{name}: initial pose mismatch",
            )
            parts = [arrays[k + "v"] for k, body, _ in groups if body == name]
            check(bool(parts), f"{name}: missing Blender mesh")
            mesh = np.concatenate(parts)
            visual = np.array([mesh.min(0), mesh.max(0)])
            bounds = np.array(collider_bounds(p["colliders"]))
            delta = float(abs(visual - bounds).max())
            asset = bundle.assets[obj["asset_id"]]
            limit = tolerances_m[asset["category"]]
            if asset["source"] == "simready":
                # The Blender mesh is a placement guide. Check the resolved USD again in Kit.
                usd, reg = asset["usd"], asset["registration"]
                lo, hi = np.asarray(usd["bounds_m"]) / usd["meters_per_unit"]
                axes = Rotation.from_quat(reg["rotation_xyzw"]).as_matrix()
                half = abs(axes) @ ((hi - lo) * reg["scale"] * 0.5)
                center = axes @ ((hi + lo) * reg["scale"] * 0.5) + reg["translate_m"]
                visual = np.array([center - half, center + half])
                delta = float(abs(visual - bounds).max())
            if isinstance(limit, dict):
                check(
                    abs(visual[:, :2] - bounds[:, :2]).max() < limit["lateral"],
                    "Misaligned object " + name,
                )
                limit = limit[asset["source"]]
            check(
                delta <= limit, f"{name}: visual/collision bounds differ by {delta} m"
            )
            report[name] = dict(
                asset_id=obj["asset_id"],
                visual_bounds_m=visual.tolist(),
                collision_bounds_m=bounds.tolist(),
                error_m=delta,
                limit_m=limit,
                collider_count=len(p["colliders"]),
            )
    return report
