"""Measured placement changes for pick-scene variants. World Z remains vertical."""

from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation
from real2sim.schemas.scene import check, vector, number
from real2sim.engine import read
from .inspection import snapshot


def contained(obj, disk):
    """Conservatively require all OBB corners to lie inside an authored support disk."""
    cx, cy, r = disk
    x, y, a = obj["pose"]
    w, h = obj["size_m"][:2]
    corners = np.array([[i * w / 2, j * h / 2] for i in (-1, 1) for j in (-1, 1)])
    corners = corners @ Rotation.from_euler("z", a).as_matrix()[:2, :2].T
    return bool(np.all(np.linalg.norm(corners + [x - cx, y - cy], axis=1) <= r - 0.002))


def validate(v, objects):
    fields = {
        "mount",
        "head_deg",
        "head_m",
        "joint_delta",
        "finger_m",
        "light",
        "relations",
    }
    check(
        isinstance(v, dict) and set(v) - {"disks"} == fields, "Invalid variation fields"
    )
    for key, limits in [
        ("mount", [0.12, 0.12, 12]),
        ("head_deg", [7, 7, 5]),
        ("head_m", [0.035] * 3),
        ("joint_delta", [0.4, 0.25, 0.25, 0.3, 0.25, 0.4] * 2),
        ("finger_m", [0.044, 0.044]),
    ]:
        check(
            vector(v[key], len(limits)) and np.all(np.abs(v[key]) <= limits),
            "Out of range: " + key,
        )
    check(min(v["finger_m"]) >= 0, "Negative jaw travel")
    disks = v.get("disks", {})
    check(
        isinstance(disks, dict)
        and all(
            panel in {o.get("panel") for o in objects.values()}
            and vector(d, 3)
            and d[2] > 0
            for panel, d in disks.items()
        ),
        "Invalid support disks",
    )
    for obj in objects.values():
        if obj.get("panel") in disks:
            check(contained(obj, disks[obj["panel"]]), "Outside curved support")
    light = v["light"]
    check(
        isinstance(light, dict)
        and set(light) == {"sun", "fill", "sky", "rgb", "angle", "yaw"}
        and all(
            number(light[k]) and 0.1 <= light[k] <= 3.5 for k in ("sun", "fill", "sky")
        )
        and vector(light["rgb"], 3)
        and all(0.45 <= x <= 1.15 for x in light["rgb"])
        and number(light["angle"])
        and 0.5 <= light["angle"] <= 12
        and number(light["yaw"])
        and abs(light["yaw"]) <= 60,
        "Invalid light",
    )
    rel = v["relations"]
    check(
        isinstance(rel, dict) and len(rel) <= len(objects) // 2, "Invalid support map"
    )
    for name, entry in rel.items():
        check(
            isinstance(entry, dict)
            and isinstance(entry.get("parent"), str)
            and set(entry) == {"kind", "parent"}
            and name in objects
            and entry["parent"] in objects
            and entry["parent"] not in rel
            and entry["kind"] in ("inside", "stack"),
            "Invalid support relation",
        )
        a, b = objects[name], objects[entry["parent"]]
        check(
            a["kind"] != "tray"
            and a.get("panel") == b.get("panel")
            and (
                b["kind"] == "tray" if entry["kind"] == "inside" else b["kind"] == "box"
            ),
            "Incompatible support",
        )
        d = Rotation.from_euler("z", -b["pose"][2]).as_matrix()[:2, :2] @ (
            np.array(a["pose"][:2]) - b["pose"][:2]
        )
        angle = a["pose"][2] - b["pose"][2]
        extent = (
            np.abs(Rotation.from_euler("z", angle).as_matrix()[:2, :2])
            @ np.array(a["size_m"][:2])
            / 2
        )
        if a["kind"] == "cylinder":
            extent = np.array(a["size_m"][:2]) / 2
        margin = 0.008 if b["kind"] == "tray" else 0.0005
        check(
            np.all(np.abs(d) + extent + margin <= np.array(b["size_m"][:2]) / 2),
            "Outside supporting footprint",
        )


def place(items, bodies, links, cavities, xyz, relations):
    from real2sim.grasp.affordance import bounds

    for child, relation in relations.items():
        parent = relation["parent"]
        base = links[parent]["position_m"][2]
        if relation["kind"] == "inside":
            rise = cavities[parent]["floor_m"]
        else:
            parts = bodies[parent]["colliders"]
            check(
                len(parts) == 1 and parts[0]["shape"] == "box", "Stack needs a flat box"
            )
            rise = float(bounds(parts, np.eye(3))[1][2])
        lower = float(bounds(bodies[child]["colliders"], np.eye(3))[0][2])
        pos = links[child]["position_m"]
        pos[2] = base + rise - lower + 0.0002
        links[child].update(support=parent, relation=relation["kind"])
        xyz[20 + list(items).index(child)] = pos


def rigid(mount):
    x, y, yaw = mount
    T = np.eye(4)
    T[:3, :3] = Rotation.from_euler("z", yaw, degrees=True).as_matrix()
    origin = np.array([0, -0.45, 0])
    T[:3, 3] = origin + [x, y, 0] - T[:3, :3] @ origin
    return T


def calibration(c, v):
    c["T_world_base"] = (rigid(v["mount"]) @ np.array(c["T_world_base"])).tolist()
    h = np.array(c["T_base_head_cv"])
    h[:3, 3] += v["head_m"]
    h[:3, :3] = (
        h[:3, :3] @ Rotation.from_euler("xyz", v["head_deg"], degrees=True).as_matrix()
    )
    c["T_base_head_cv"] = h.tolist()
    return c


def configure(initial, cal, names, v):
    calibration(cal, v)
    T = rigid(v["mount"])
    a = initial["xpos"][0, 1:20]
    a[:] = a @ T[:3, :3].T + T[:3, 3]
    b = initial["xquat"][0, 1:20]
    b[:] = np.roll(
        (
            Rotation.from_matrix(T[:3, :3])
            * Rotation.from_quat(np.roll(b, -1, axis=-1))
        ).as_quat(),
        1,
        axis=-1,
    )
    q = initial["qpos"].reshape(2, 8)
    state = snapshot(
        dict(
            t=np.array([0.0]),
            xpos=initial["xpos"],
            xquat=initial["xquat"],
            qpos=q.reshape(1, 16),
        ),
        cal,
        names,
        q[:, :6] + np.reshape(v["joint_delta"], (2, 6)),
    )
    q[:] = state["qpos"].reshape(2, 8)
    for i in range(2):
        j = 8 + 9 * i
        axis = Rotation.from_quat(np.roll(state["xquat"][0, j], -1)).as_matrix()[:, 1]
        for k, sign in enumerate((1, -1)):
            state["xpos"][0, j + 1 + k] += (
                sign * axis * (v["finger_m"][i] - q[i, 6 + k])
            )
            q[i, 6 + k] = v["finger_m"][i]
    if "ctrl" in initial:
        initial["ctrl"][:] = q.reshape(1, 16)
    for key in ("xpos", "xquat"):
        initial[key] = state[key]


def check_head(p):
    # Stock RoboDojo X5 head shroud IDs. The visible base plate is Visual89.
    labels = read(p / "preview/capture.json")["labels"]
    shroud = [
        int(i)
        for i, label in labels.items()
        if label in ("/Kitchen/x5_base/Visual90", "/Kitchen/x5_base/Visual91")
    ]
    with np.load(p / "preview/instances.npz") as f:
        obscured = float(np.isin(f["ids"], shroud).mean())
    check(obscured < 0.001, f"Head lens obscured by stock X5 housing ({obscured:.1%})")


def verify(p, info, raw, names):
    v = info["variation"]
    request = read(p / "request.json")
    check(
        request["variation"] == v and request["objects"] == info["objects"],
        "Stale variation",
    )
    validate(v, info["objects"])
    ref = read(p / "scene_spec.json")["instances"]
    actual = {
        k: dict(kind=o["relation"], parent=o["support"])
        for k, o in ref.items()
        if "relation" in o
    }
    check(v["relations"] == actual, "Changed support relationship")
    with (
        np.load(p / "scene/initial.npz") as initial,
        np.load(Path(info["parent"]) / "scene/initial.npz") as base,
    ):
        expected = base["qpos"].reshape(2, 8).copy()
        expected[:, :6] += np.reshape(v["joint_delta"], (2, 6))
        expected[:, 6:] = np.array(v["finger_m"])[:, None]
        check(
            np.allclose(initial["qpos"], expected.ravel(), atol=1e-7)
            and np.allclose(raw["qpos"][0], expected.ravel(), atol=1e-5),
            "Changed initial joints",
        )
        check(
            np.max(np.abs(raw["xpos"][0, 2:20] - initial["xpos"][0, 2:20])) < 0.00015,
            "Initial arm FK mismatch",
        )
    log = read(p / "work/audit/complete.json")["variation"]
    check(
        log["light"] == v["light"] and len(log["lights"]) >= 5,
        "Lighting was not applied",
    )
    return dict(
        joint_rad_m=raw["qpos"][0].tolist(), links=actual, lights=len(log["lights"])
    )
