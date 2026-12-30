"""Geometry, camera evidence and acceptance boundaries of shelf scenes."""

import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from real2sim.engine import write
from real2sim.harness import fixtures, objects, realism
from real2sim.scenes import inspection
from real2sim.scenes.pick_inventory import swept_hand


class Shelves(unittest.TestCase):
    def setUp(self):
        self.decks, _ = fixtures.describe(
            {
                "panels": {
                    "bottom": [-0.3, 0.3, -0.1, 0.28, 0.7, 0.015],
                    "upper": [-0.3, 0.3, 0, 0.28, 0.95, 0.019],
                },
                "walls": [],
            }
        )
        self.item = {
            "kind": "box",
            "size_m": [0.06, 0.055, 0.1],
            "pose": [0, 0.1, 0.23],
            "color": [0.1] * 3,
            "mass_kg": 0.23,
        }

    def locate(self, **kwargs):
        obj = {**self.item, **kwargs}
        return objects.choose_panel(obj, objects.item(obj)[0], self.decks, "test")

    def test_overlapping_layers_need_explicit_deck(self):
        with self.assertRaises(ValueError):
            self.locate()
        self.assertEqual(self.locate(panel="upper")["z"], 0.95)
        self.assertEqual(self.locate(panel="bottom")["z"], 0.7)
        with self.assertRaises(ValueError):
            self.locate(panel="missing")

    def test_height_and_partial_overhang(self):
        with self.assertRaises(ValueError):
            self.locate(panel="bottom", size_m=[0.06, 0.055, 0.232])
        with self.assertRaises(ValueError):
            self.locate(
                panel="bottom", size_m=[0.06, 0.055, 0.25], pose=[0, -0.017, 0.23]
            )
        self.locate(panel="bottom", size_m=[0.06, 0.055, 0.25], pose=[0, -0.053, 0])

    def test_side_insertion(self):
        point = np.array([0.0, 0.1, 0.79])
        axis = np.array([1.0, 0.0, 0.0])
        roof = ("roof", (np.array([-0.3, 0, 0.931]), np.array([0.3, 0.28, 0.95])))
        front = ("door", (np.array([-0.3, -0.1, 0.7]), np.array([0.3, -0.08, 1.0])))
        side = np.array([0.0, -1.0, 0.0])
        self.assertEqual(
            swept_hand(point, axis, np.array([0.0, 0.0, 1.0]), [roof]), "roof"
        )
        self.assertIsNone(swept_hand(point, axis, side, [roof]))
        self.assertEqual(swept_hand(point, axis, side, [roof, front]), "door")

    def test_reject_malformed_poses(self):
        for bad in (
            {},
            {"../out": [0.0] * 12},
            {"door": [0.0] * 16},
            {"door": [float("nan")] * 12},
        ):
            with self.assertRaises(ValueError):
                inspection.validate(bad)

    def test_pose_photo_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            write(p / "support.json", {"inspection_poses": {"door": [0.0] * 12}})
            for key in realism.review_views(p):
                file = p / "preview" / (key + ".png")
                file.parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (2, 2)).save(file)
            from real2sim.harness import visual

            write(p / "request.json", {"artist": "shelf"})
            write(p / "checks.json", {})
            f = visual.form(p)
            self.assertEqual(len(f["views"]), 8)
            f.update(
                reviewer="independent",
                limitations="static",
            )
            for item in f["views"].values():
                item.update({"finding": "read", "pass": True})
            for k, item in f["requirements"].items():
                item.update(
                    {
                        "view": k if k in realism.VIEWS else "room",
                        "finding": "read",
                        "pass": True,
                    }
                )
            for k, item in f["inspection"].items():
                item.update({"finding": "read", "pass": True})
            visual.assess(p, f)
            del f["views"]["inspection/door/cam_right_wrist"]
            with self.assertRaises(ValueError):
                visual.assess(p, f)
