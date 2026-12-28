"""Lower SI asset physics and world instances into the X5 adapter's scene.xml."""

from real2sim.robots.x5 import add


def populate(world, scene):
    scene.validate()
    for name, obj in scene.instances.items():
        p = scene.body(name)
        pos = obj["position_m"]
        q = obj["quat_wxyz"]
        if p["body"] == "dynamic":
            node = add(world, "body", name=name, pos=pos, quat=q)
            add(node, "freejoint")
            add(
                node,
                "inertial",
                mass=p["mass_kg"],
                diaginertia=p["diagonal_inertia_kg_m2"],
                pos=p["com_m"],
            )
        else:
            if name != "table" or len(p["colliders"]) != 1:
                raise ValueError("X5 adapter expects a single static table")
            node = world
        for g in p["colliders"]:
            kind = g["shape"]
            kwargs = dict(type=kind, name=g["id"], size=g["size_m"], **p["material"])
            if node is world:
                if (
                    kind != "box"
                    or g["id"] != "table"
                    or any(g["pos_m"])
                    or g["quat_wxyz"] != [1, 0, 0, 0]
                ):
                    raise ValueError("Table box must use the table frame")
                kwargs.update(pos=pos, quat=q)
            elif kind == "capsule":
                kwargs.update(fromto=g["endpoints_m"])
            else:
                kwargs.update(pos=g["pos_m"], quat=g["quat_wxyz"])
            add(node, "geom", **kwargs)
