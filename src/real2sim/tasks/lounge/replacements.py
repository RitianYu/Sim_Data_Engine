"""Asset-specific metric registration. Preserve the design geometry for Blender."""

from math import pi
import numpy as np
from scipy.spatial.transform import Rotation
from real2sim.schemas.scene import check
from real2sim.scenes.library import lookup
from real2sim.scenes.primitives import bowl_shapes, shape


def replace(request, spec, assets, physics):
    spec["asset_source"] = "hybrid"
    for key, name in request["usd_assets"].items():
        check(key in assets, "Unknown target " + key)
        item = assets[key]
        category = item["category"]
        rec = lookup(name, category)
        low, high = np.asarray(rec["bounds_m"])
        size = high - low
        p = physics[key]
        params = {
            k.split(":")[1]: float(v)
            for row in rec["physics"].values()
            for k, v in row.items()
            if k != "physics:approximation"
        }
        rot = Rotation.identity()
        origin = (low + high) * 0.5
        origin[2] = low[2]
        bottom = 0.0
        if category == "bowl":
            scale = 0.2 / max(size[:2])
            h = float(size[2] * scale)
            profile = [
                [0.050, 0.0018],
                [0.061, 0.009],
                [0.073, 0.023],
                [0.082, 0.040],
                [0.087, 0.062],
                [0.090, 0.084],
                [0.099, h - 0.001],
            ]
            parts = bowl_shapes(profile, 0.051)
            parts[0] = shape("bowl_floor", "cylinder", [0.051, 0.001], [0, 0, 0.001])
            p["colliders"] = parts
            for n, inst in spec["instances"].items():
                if inst["asset_id"] == key:
                    spec["cavities"][n] = dict(
                        height_m=h, radius_m=0.088, floor_m=0.002
                    )
            # Solid-mesh mass overstates the lightweight mixing bowl. SI thin shell with rolled lip.
            mass = 2 * pi * 0.09 * 0.108 * 0.0005 * params["density"]
            p["com_m"] = [0, 0, 0.041]
            p["diagonal_inertia_kg_m2"] = [mass * 0.0036, mass * 0.0036, mass * 0.0055]
            reason = "Thin stainless shell, effective area 2*pi*0.09*0.108 m2 and assumed 0.5 mm gauge. Designed open wall profile."
        elif category == "pear":
            rot = Rotation.from_euler("x", -pi / 2)
            scale = 1.0
            # The source rests on its side. After rotation, source Z becomes horizontal.
            origin[1] = high[1]
            origin[2] = (low[2] + high[2]) * 0.5
            bottom = -0.034
            p["colliders"] = [
                shape("belly", "sphere", [0.0305], [0, 0, -0.003]),
                shape("foot", "cylinder", [0.012, 0.001], [0, 0, -0.032]),
                shape("shoulder", "sphere", [0.022], [0, -0.002, 0.029]),
                shape("neck", "sphere", [0.019], [-0.002, -0.004, 0.050]),
                shape("tip", "sphere", [0.014], [-0.002, -0.009, 0.072]),
                shape("cap", "sphere", [0.010], [0, -0.014, 0.082]),
            ]
            mass = params["mass"]
            reason = "Rotate side-lying pear around X. Retain vendor mass, estimate a compound belly and neck."
        elif category == "apple":
            scale = 0.072 / max(size[:2])
            bottom = -0.0336
            mass = params["mass"] * scale**3
            if size[2] * scale > 0.078:
                p["colliders"].append(
                    shape("upper_skin", "sphere", [0.0345], [0, 0, 0.013])
                )
            reason = "Uniform diameter fit with constant density. Keep a fruit proxy without the stem."
        else:
            raise ValueError(category)
        if category != "bowl":
            p["diagonal_inertia_kg_m2"] = [
                float(i * mass / p["mass_kg"]) for i in p["diagonal_inertia_kg_m2"]
            ]
        p["mass_kg"] = float(mass)
        p["sources"].update(
            mass_kg="asset_metadata" if category == "pear" else "derived",
            diagonal_inertia_kg_m2="derived",
            material="asset_metadata",
        )
        p["material"] = dict(
            static_friction=params["staticFriction"],
            dynamic_friction=params["dynamicFriction"],
            restitution=params["restitution"],
        )
        translation = np.array([0.0, 0.0, bottom]) - scale * rot.apply(origin)
        item.update(
            source="simready",
            usd=rec,
            registration=dict(
                scale=float(scale * rec["meters_per_unit"]),
                translate_m=translation.tolist(),
                rotation_xyzw=rot.as_quat().tolist(),
                original_mass_kg=params["mass"],
                reason=reason,
            ),
        )
