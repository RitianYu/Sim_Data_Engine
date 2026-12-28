import tempfile
from pathlib import Path
import unittest
import os
from unittest.mock import patch
from real2sim.assets import factory
from real2sim.assets.designs import designs
from real2sim.scenes.placement import Shape
from real2sim.tasks.lounge.supports import clearance, fits
from real2sim.engine import write, read
from real2sim.schemas.scene import validate_body


class SupportTests(unittest.TestCase):
    def test_concavity_and_edge(self):
        outline = designs()["corner_desk"][0]["polygon"]
        self.assertLess(clearance((0.42, 0.37), outline), 0)
        self.assertFalse(fits(Shape(0.42, 0.37, 0.03), outline))
        self.assertFalse(fits(Shape(-0.08, 0.3, 0.06), outline))
        self.assertTrue(fits(Shape(-0.35, 0.3, 0.1), outline))

    def test_split(self):
        a, b = designs()["split_level"]
        self.assertAlmostEqual(b["z"] - a["z"], 0.082)
        for panel in [a, b]:
            self.assertFalse(fits(Shape(0, 0, 0.04), panel["polygon"]))
        self.assertTrue(fits(Shape(-0.425, -0.27, 0.116, 0.036, 0), a["polygon"]))
        self.assertFalse(fits(Shape(-0.425, -0.27, 0.116, 0.036, 1.5708), a["polygon"]))

    def test_round(self):
        ring = designs()["glass_round"][0]["polygon"]
        self.assertTrue(fits(Shape(0, 0.1, 0.03), ring))
        self.assertFalse(fits(Shape(0.49, 0.31, 0.08), ring))

    def test_invalid_prism(self):
        base = dict(
            body="static",
            sources={"material": "estimated", "colliders": "designed"},
            material=dict(static_friction=0.65, dynamic_friction=0.65, restitution=0),
            colliders=[
                dict(
                    id="top",
                    shape="prism",
                    z=0.72,
                    thickness=0.04,
                    polygon=[[0, 0], [1, 0], [1, 1]],
                )
            ],
        )
        validate_body("board", base)
        base["colliders"][0]["thickness"] = -0.1
        with self.assertRaises(ValueError):
            validate_body("board", base)

    def test_cache_and_integrity(self):
        def model(path, label, *args):
            p = Path(args[-1])
            for name in ["visual.usdc", "design.blend"]:
                (p / name).write_bytes(b"test only")
            write(p / "parts.json", [])

        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, REAL2SIM_ASSETS=d),
            patch.object(factory, "blender", side_effect=model) as create,
        ):
            path = Path(d)
            first = factory.build(path, "glass_round")
            self.assertFalse(first["hit"])
            package = factory.install(first)
            again = factory.build(path, "glass_round")
            self.assertTrue(again["hit"])
            create.assert_called_once()
            data = read(package / "asset.json")
            data["parts"] = [{"changed": True}]
            write(package / "asset.json", data)
            with self.assertRaisesRegex(ValueError, "collision parts"):
                factory.inspect(package)
            (package / "visual.usdc").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Damaged support"):
                factory.build(path, "glass_round")
            with self.assertRaises(ValueError):
                factory.resolve("../foo", "rev")
