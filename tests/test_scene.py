"""V2 portable descriptions and checkpoint integrity, without starting Kit."""

import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from real2sim.inputs.request import load_request
from real2sim.scenes.checks import VISUAL_FILES, checked_scene, collider_bounds, digest
from real2sim.scenes.compile import populate
from real2sim.schemas.scene import Scene
from real2sim.tasks.kitchen.recipe import resolve


class SceneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "scene").mkdir()
        (self.folder / "work").mkdir()
        self.request = load_request(
            Path(__file__).resolve().parents[1] / "tests/fixtures/recipes/tomato.json"
        )
        self.bundle = resolve(self.request)

    def test_roundtrip(self):
        self.bundle.save(self.folder)
        scene = Scene.load(self.folder)
        self.assertEqual(scene, self.bundle)
        self.assertEqual(
            scene.geometry("tomato_A")["radius_m"],
            scene.body("tomato_A")["colliders"][0]["size_m"][0],
        )
        self.assertEqual(len(scene.body("bowl")["colliders"]), 161)
        self.assertEqual(scene.body("tomato_A")["sources"]["mass_kg"], "estimated")
        lo, hi = collider_bounds(scene.body("tomato_A")["colliders"])
        self.assertAlmostEqual(float(hi[0] - lo[0]), 0.064)
        self.assertEqual(scene.body("table")["body"], "static")

    def test_no_implicit_fallback(self):
        self.bundle.spec.update(
            input_mode="demonstration", demonstration_policy="expert"
        )
        with self.assertRaisesRegex(ValueError, "motion policy"):
            self.bundle.validate()

    def test_bad_physics(self):
        for key, value in [
            ("mass_kg", -1),
            ("mass_kg", float("nan")),
            ("diagonal_inertia_kg_m2", [1, 1, 5]),
            ("sources", {}),
            ("colliders", []),
        ]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                scene = resolve(self.request)
                scene.body("tomato_A")[key] = value
                scene.validate()
        for key, value in [
            ("size_m", [0]),
            ("size_m", [0.02, 0.02]),
            ("shape", "unknown"),
            ("quat_wxyz", [2, 0, 0, 0]),
        ]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                scene = resolve(self.request)
                scene.body("tomato_A")["colliders"][0][key] = value
                scene.validate()
        with self.assertRaises(ValueError):
            self.bundle.body("bottle")["material"]["restitution"] = 1.2
            self.bundle.validate()

    def test_broken_references(self):
        for field, value in [
            ("asset_id", "missing"),
            ("position_m", [1, 2]),
            ("quat_wxyz", [0] * 4),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                scene = resolve(self.request)
                scene.instances["bowl"][field] = value
                scene.validate()

    def test_physics_fields_and_placement(self):
        mat = self.bundle.body("tomato_A")["material"]
        mat.update(static_friction=0.84, dynamic_friction=0.55, restitution=0.15)
        self.bundle.instances["tomato_A"]["position_m"][0] = 0.14
        root = ET.Element("worldbody")
        populate(root, self.bundle)
        obj = root.find("body[@name='tomato_A']")
        self.assertEqual(float(obj.get("pos").split()[0]), 0.14)
        for field, value in mat.items():
            self.assertEqual(float(obj.find("geom").get(field)), value)
        self.assertEqual(float(obj.find("inertial").get("mass")), 0.124)
        self.assertIsNotNone(obj.find("freejoint"))

    def test_stale_checkpoint(self):
        self.bundle.save(self.folder)
        for name in VISUAL_FILES:
            (self.folder / name).touch(exist_ok=True)
        (self.folder / "work/visual.json").write_text(
            json.dumps(digest(self.folder, VISUAL_FILES))
        )
        self.assertEqual(checked_scene(self.folder), self.bundle)
        self.bundle.body("tomato_A")["mass_kg"] = 0.4
        self.bundle.save(self.folder)
        with self.assertRaisesRegex(ValueError, "Stale visual"):
            checked_scene(self.folder)

    def test_future_modes_fail_explicitly(self):
        f = self.folder / "input.json"
        req = {
            k: v
            for k, v in self.request.items()
            if k not in {"request_file", "media_info"}
        }
        for changes in [
            dict(mode="adapt"),
            dict(mode="batch"),
            dict(asset_source="library"),
            dict(reference_generation=dict(enabled=True, count=2)),
        ]:
            f.write_text(json.dumps({**req, **changes}))
            with self.assertRaises(NotImplementedError):
                load_request(f)
