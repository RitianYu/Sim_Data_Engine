"""Portable scene/asset contract. Only the standard library is required by Blender."""

import json
import math
import re
from dataclasses import dataclass

VERSION = 2
FRAME = {"length": "m", "mass": "kg", "time": "s", "up": "Z", "rotation": "wxyz"}
COLLIDERS = {"sphere": 1, "box": 3, "cylinder": 2, "capsule": 1}
SOURCES = {
    "estimated",
    "measured",
    "manufacturer",
    "calibrated",
    "asset_metadata",
    "derived",
    "randomized",
    "designed",
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def vector(v, n, *, positive=False):
    return (
        isinstance(v, (tuple, list))
        and len(v) == n
        and all(number(x) and (not positive or x > 0) for x in v)
    )


def rotation(q):
    return vector(q, 4) and abs(math.hypot(*q) - 1) < 1e-6


def identifier(s):
    return isinstance(s, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s)


def validate_body(key, p):
    kind = p["body"]
    check(kind in ("static", "dynamic"), f"{key}: invalid body")
    required = {"body", "material", "sources", "colliders"}
    sources = {"material", "colliders"}
    if kind == "dynamic":
        required.update(("mass_kg", "com_m", "diagonal_inertia_kg_m2"))
        sources.update(("mass_kg", "com_m", "diagonal_inertia_kg_m2"))
        check(number(p["mass_kg"]) and p["mass_kg"] > 0, f"{key}: invalid mass")
        check(vector(p["com_m"], 3), f"{key}: invalid center of mass")
        d = p["diagonal_inertia_kg_m2"]
        check(
            vector(d, 3, positive=True) and 2 * max(d) <= sum(d) + 1e-12,
            f"{key}: invalid inertia",
        )
    check(set(p) == required, f"{key}: invalid body fields")
    check(
        set(p["sources"]) == sources
        and all(
            value in SOURCES
            or (
                field == "colliders"
                and isinstance(value, str)
                and re.fullmatch(r"geometry_fit_[a-z0-9_]+(?:[+][a-z0-9_]+)*", value)
            )
            for field, value in p["sources"].items()
        ),
        f"{key}: missing physics provenance",
    )
    mat = p["material"]
    check(
        set(mat) == {"static_friction", "dynamic_friction", "restitution"}
        and all(number(x) and x >= 0 for x in mat.values())
        and mat["restitution"] <= 1,
        f"{key}: invalid material",
    )
    shapes = p["colliders"]
    check(isinstance(shapes, list) and shapes, f"{key}: missing colliders")
    ids = set()
    for g in shapes:
        name = g["id"]
        check(
            identifier(name) and name not in ids, f"{key}: duplicate/invalid collider"
        )
        ids.add(name)
        shape = g["shape"]
        if shape == "convex":
            vertices, faces = g["vertices_m"], g["faces"]
            check(
                set(g)
                == {
                    "id",
                    "shape",
                    "size_m",
                    "pos_m",
                    "quat_wxyz",
                    "vertices_m",
                    "faces",
                }
                and vector(g["size_m"], 3, positive=True)
                and vector(g["pos_m"], 3)
                and rotation(g["quat_wxyz"])
                and isinstance(vertices, list)
                and len(vertices) >= 4
                and all(vector(v, 3) for v in vertices)
                and isinstance(faces, list)
                and len(faces) >= 4
                and all(
                    isinstance(face, list)
                    and len(face) == 3
                    and all(type(i) is int and 0 <= i < len(vertices) for i in face)
                    and len(set(face)) == 3
                    for face in faces
                ),
                f"{key}: invalid convex mesh",
            )
            continue
        if shape == "prism":
            ring = g["polygon"]
            check(
                kind == "static"
                and len(ring) >= 3
                and all(vector(x, 2) for x in ring)
                and number(g["z"])
                and number(g["thickness"])
                and g["thickness"] > 0
                and set(g) == {"id", "shape", "z", "thickness", "polygon"},
                "Invalid static prism",
            )
            continue
        check(
            shape in COLLIDERS and vector(g["size_m"], COLLIDERS[shape], positive=True),
            f"{key}: invalid collider size",
        )
        common = {"id", "shape", "size_m"}
        if shape == "capsule":
            v = g["endpoints_m"]
            check(
                set(g) == common | {"endpoints_m"}
                and vector(v, 6)
                and math.dist(v[:3], v[3:]) > 0,
                f"{key}: invalid segment",
            )
        else:
            check(
                set(g) == common | {"pos_m", "quat_wxyz"}
                and vector(g["pos_m"], 3)
                and rotation(g["quat_wxyz"]),
                f"{key}: invalid collider pose",
            )


@dataclass
class Scene:
    spec: dict
    assets: dict
    physics: dict

    @property
    def instances(self):
        return self.spec["instances"]

    def geometry(self, name):
        return self.assets[self.instances[name]["asset_id"]]["geometry"]

    def body(self, name):
        return self.physics[self.instances[name]["asset_id"]]

    def validate(self):
        s = self.spec
        check(
            s["version"] == VERSION and s["units"] == FRAME,
            "Unsupported scene frame/version",
        )
        policies = {"prompt": "expert", "demonstration": "motion_guided"}
        check(
            s.get("input_mode") in policies
            and s.get("demonstration_policy") == policies[s["input_mode"]],
            "Input mode and motion policy disagree",
        )
        check(
            identifier(s["base_scene_id"]) and identifier(s["task"]),
            "Invalid scene or task ID",
        )
        check(
            self.instances
            and set(self.assets)
            == set(self.physics)
            == {i["asset_id"] for i in self.instances.values()},
            "Unresolved or unused asset",
        )
        for key, asset in self.assets.items():
            check(
                identifier(key)
                and asset["source"] in ("procedural", "simready")
                and identifier(asset["category"])
                and type(asset["revision"]) is int
                and asset["revision"] > 0
                and isinstance(asset["geometry"], dict),
                f"{key}: invalid asset identity",
            )
            if asset["source"] == "simready":
                reg = asset["registration"]
                check(
                    s["asset_source"] == "hybrid"
                    and identifier(asset["usd"]["id"])
                    and number(reg["scale"])
                    and reg["scale"] > 0
                    and vector(reg["translate_m"], 3)
                    and rotation(reg["rotation_xyzw"]),
                    "Invalid native registration",
                )
            validate_body(key, self.physics[key])
        for name, obj in self.instances.items():
            check(
                identifier(name)
                and vector(obj["position_m"], 3)
                and rotation(obj["quat_wxyz"]),
                f"{name}: invalid world pose",
            )
        for name in self.instances:
            seen = set()
            while name in self.instances:
                check(name not in seen, "Cyclic support")
                seen.add(name)
                name = self.instances[name].get("support", "floor")
            check(name == "floor", "Unknown support")
        if "purpose" in s:
            check(
                s["purpose"] == s["task"] == "pick"
                and not {"target", "container", "source_container"} & s.keys(),
                "A pick inventory cannot bind an episode target",
            )
            check(
                any(self.body(k)["body"] == "dynamic" for k in self.instances),
                "Empty pick inventory",
            )
        else:
            for role in ("target", "container"):
                check(s[role] in self.instances, f"Missing {role} instance")
            check(s["target"] != s["container"], "Target and container overlap")
        json.dumps([s, self.assets, self.physics], allow_nan=False)
        return self

    def save(self, folder):
        self.validate()
        for file, data in (
            ("scene_spec.json", self.spec),
            ("scene/assets.json", dict(version=VERSION, assets=self.assets)),
            ("scene/physics_spec.json", dict(version=VERSION, assets=self.physics)),
        ):
            (folder / file).write_text(
                json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
            )

    @classmethod
    def load(cls, folder):
        def read(file):
            data = json.loads((folder / file).read_text())
            check(data["version"] == VERSION, f"Unsupported {file} version")
            return data

        return cls(
            read("scene_spec.json"),
            read("scene/assets.json")["assets"],
            read("scene/physics_spec.json")["assets"],
        ).validate()
