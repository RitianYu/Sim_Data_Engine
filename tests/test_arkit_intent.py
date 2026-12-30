"""The scan ticket must preserve metres, orientation and the held-out camera."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from real2sim.harness.objects import item
from real2sim.inputs.arkit.intent import _layout, _objects, make_intent


class ScanTicket(unittest.TestCase):
    def setUp(self):
        self.identity = {"video_id": "47204795", "visit_id": "472335"}
        self.station = {
            "kind": "table",
            "plate_m": [0, 0, 0.75],
            "floor_z_m": 0.02,
            "forward": [1, 0],
            "worktop_center_m": [0.445, 0, 0.78],
            "worktop_size_m": [1, 0.6],
            "worktop_z_m": 0.78,
            "placements_m": [[0.27, 0.12, 0.78], [0.33, -0.12, 0.78]],
            "max_radius_m": [0.035, 0.045],
            "height_clearance_m": 0.1,
        }
        self.meta = {
            "source": self.identity,
            "candidate": {**self.identity, "type": "kitchen"},
            "origin_in_scan_m": [0, 0, -1],
            "frames": [
                {"role": "reference", "rgb": "fit.png"},
                {"role": "check", "rgb": "held.png"},
            ],
        }
        self.report = {
            **self.identity,
            "frame": "blender_local_m",
            "origin_in_scan_m": [0, 0, -1],
            "stations": [self.station],
        }

    def test_wide_collision_panels(self):
        from real2sim.inputs.arkit.intent import _support_panels

        group = {"a": {"pose": [-0.31, -0.15, 0]}, "b": {"pose": [0.37, 0.02, 0]}}
        for width, depth in ((1.0, 0.55), (4.6, 0.67), (1.0, 3.7), (3.6, 2.0)):
            panel = [-width / 2, width / 2, -0.26, depth - 0.26, 0.85, 0.032]
            pieces = _support_panels(panel, group)
            area = 0
            for x0, x1, y0, y1, z, t in pieces.values():
                self.assertLess(max(x1 - x0, y1 - y0), 1.91)
                self.assertEqual([z, t], panel[-2:])
                self.assertTrue(x1 > x0 and y1 > y0)
                area += (x1 - x0) * (y1 - y0)
            self.assertAlmostEqual(area, width * depth)
            a, b, c, d, _, _ = pieces["counter"]
            for o in group.values():
                x, y, _ = o["pose"]
                self.assertTrue(a < x < b and c < y < d)
        with self.assertRaisesRegex(ValueError, "seam"):
            _support_panels([-2, 2, -0.5, 0.5, 0.8, 0.03], {"a": {"pose": [0.8, 0, 0]}})

    def test_metric_ticket(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            world = src / "room.py"
            world.write_text("assert world_from_capture")
            Image.new("RGB", (4, 4)).save(src / "fit.png")
            (src / "capture.json").write_text(json.dumps(self.meta))
            stations = src / "stations.json"
            stations.write_text(json.dumps(self.report))
            out = src / "ticket"
            intent = make_intent(src, stations, out, world=world)
            r = json.loads(intent.read_text())
            self.assertEqual(r["images"], [str((src / "fit.png").resolve())])
            self.assertEqual(r["through"], "scene")
            self.assertAlmostEqual(r["stand_height_m"], 0.73)
            self.assertEqual(len(r["fixture"]["walls"]), 4)
            np.testing.assert_allclose(
                r["fixture"]["panels"]["counter"],
                [-0.5, 0.5, -0.315, 0.285, 0.76, 0.032],
            )
            self.assertEqual(
                {o["kind"] for o in r["objects"].values()}, {"box", "cylinder"}
            )
            for i, o in enumerate(r["objects"].values()):
                item(o)
                w, d, h = o["size_m"]
                self.assertLessEqual(
                    np.hypot(w, d) / 2 if o["kind"] == "box" else w / 2, 0.035
                )
                self.assertLessEqual(h, 0.1)
                x, y, _ = self.station["placements_m"][i]
                np.testing.assert_allclose(o["pose"][:2], [-y, x - 0.46])
            audit = json.loads((out / "layout.json").read_text())
            np.testing.assert_allclose(
                np.array(audit["world_from_capture"]) @ [0, 0, 0.75, 1],
                [0, -0.46, 0.73, 1],
            )
            self.assertNotIn("surface", audit)
            self.assertNotIn("scan.npz", (out / "author.py").read_text())
            with self.assertRaisesRegex(ValueError, "independent"):
                make_intent(src, stations, src / "tmp", world=src / "missing.py")
            compile((out / "author.py").read_text(), "author.py", "exec")
            with self.assertRaises(FileExistsError):
                make_intent(src, stations, out, world=world)

    def test_alignment_and_clearance(self):
        for patch in (
            {"video_id": "0"},
            {"visit_id": "0"},
            {"frame": "world"},
            {"origin_in_scan_m": [1, 0, -1]},
            {"stations": []},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                _layout(self.meta, {**self.report, **patch}, 0)
        for patch in (
            {"forward": [1, 1]},
            {"plate_m": [0.13, 0, 0.75]},
            {"move_seats": [3]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                _layout(
                    self.meta,
                    {**self.report, "stations": [{**self.station, **patch}]},
                    0,
                )
        T, fixture, _ = _layout(self.meta, self.report, 0)
        panel = fixture["panels"]["counter"]
        for patch in (
            {"height_clearance_m": 0.02},
            {"max_radius_m": [0.02, 0.04]},
            {"placements_m": [[0.27, 0.12, 0.78]] * 2},
            {"placements_m": [[0.9, 0.12, 0.78], [0.33, -0.12, 0.78]]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                _objects({**self.station, **patch}, T, panel, 400, True)
