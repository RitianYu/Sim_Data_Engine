"""Edit a lying bottle in a separate review branch while preserving primary results."""

from math import pi
from pathlib import Path
import shutil
import numpy as np
from scipy.spatial.transform import Rotation
from real2sim.tasks.lounge import layout
from real2sim.engine import read, write


def prepare(parent, root, keys, slots=None):
    src = Path((parent / "source").read_text().strip())
    dest = root / "inputs"
    (root / "source").write_text(str(dest))
    write(
        root / "protocol.json",
        dict(
            read(parent / "protocol.json"),
            keys=keys,
            original=str(parent),
            source=str(dest),
            modification=slots or "cola yaw -45 deg, same footprint center",
        ),
    )
    for k in keys:
        p = dest / k
        (p / "scene").mkdir(parents=True)
        (root / k).mkdir()
        shutil.copyfile(parent / k / "actions.json", root / k / "actions.json")
        for name in [
            "assets.json",
            "bodies.json",
            "calibration.json",
            "physics_spec.json",
            "alignment.json",
        ]:
            shutil.copyfile(src / k / "scene" / name, p / "scene" / name)
        spec = read(src / k / "scene_spec.json")
        poses = spec["variation"]["poses"]
        x, y, theta = poses["cola"]
        c = layout.footprint("cola", x, y, theta)
        a = theta + 0.34 - pi / 4
        poses["cola"] = [
            c.x - 0.114 * np.cos(a),
            c.y - 0.114 * np.sin(a),
            theta - pi / 4,
        ]
        if slots:
            poses["cola"] = slots[k]
        layout.validate(poses)
        obj = spec["instances"]["cola"]
        obj["position_m"][:2] = poses["cola"][:2]
        q = Rotation.from_quat(obj["quat_wxyz"], scalar_first=True)
        obj["quat_wxyz"] = (
            (Rotation.from_euler("z", poses["cola"][2] - theta) * q)
            .as_quat(scalar_first=True)
            .tolist()
        )
        write(p / "scene_spec.json", spec)
        data = dict(np.load(src / k / "scene/initial.npz"))
        j = read(p / "scene/bodies.json").index("cola")
        data["xpos"][0, j] = obj["position_m"]
        data["xquat"][0, j] = obj["quat_wxyz"]
        np.savez(p / "scene/initial.npz", **data)
