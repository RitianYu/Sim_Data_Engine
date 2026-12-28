import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

import numpy as np
from scipy.spatial import ConvexHull

from real2sim.geometry import poly
from real2sim.geometry.bundle import metrics
from real2sim.grasp.planning import operation


def cube():
    return np.asarray(list(product([-10.0, 10.0], repeat=3)))


class GeneralCollision(unittest.TestCase):
    def test_valid_hull_and_winding(self):
        hull = poly.compact(cube())
        v = np.array(hull["vertices_m"])
        a, b, c = v[np.array(hull["faces"])].transpose(1, 0, 2)
        self.assertTrue((np.sum(np.cross(b - a, c - a) * a, axis=1) > 0).all())
        self.assertTrue(np.allclose(hull["size_m"], 0.01))
        self.assertIsNone(poly.compact(np.zeros((10, 3))))
        self.assertIsNone(poly.compact(cube()[:3]))

    def test_sections_include_intersections_and_preserve_component_extent(self):
        v = cube()
        t = ConvexHull(v).simplices
        v = np.vstack([v, [0, 0, 100]])
        pieces = poly.slabs(v, t, np.eye(3)[2], 4)
        self.assertEqual(len(pieces), 4)
        for i, p in enumerate(pieces):
            verts = np.array(p["vertices_m"]) * 1000
            np.testing.assert_allclose(
                [verts[:, 2].min(), verts[:, 2].max()],
                [-10 + i * 5, -5 + i * 5],
                atol=1e-5,
            )
        m = poly.clip_half(v[t], np.eye(3)[0], 2.0)
        self.assertTrue(np.min(m[:, :, 0]) >= 2 - 1e-7)

    def test_axial_hole_not_filled(self):
        v = []
        faces = []
        for i in range(32):
            a = i * np.pi / 16
            for z in (-8, 8):
                v.append([12 * np.cos(a), 12 * np.sin(a), z])
            x = 2 * i
            y = (x + 2) % 64
            faces.extend([[x, x + 1, y], [x + 1, y, y + 1]])
        parts = poly.banded(np.array(v), np.array(faces), 8, [0, 0.5, 1], True)
        self.assertEqual(len(parts), 16)
        for p in parts:
            eq = ConvexHull(np.array(p["vertices_m"])).equations
            self.assertGreater(np.max(eq[:, -1]), 0.010)
        self.assertNotIn(
            "hull", dict(poly.proposals(np.array(v), np.array(faces), True))
        )

    def test_planar_retry_and_reject_ambiguous_base(self):
        h = dict(poly.compact(cube()), id="a")
        foot, body = poly.stable_foot([h])
        self.assertAlmostEqual(foot["pos_m"][2] - foot["size_m"][2], -0.010)
        self.assertAlmostEqual(min(np.array(body["vertices_m"])[:, 2]), -0.0085)
        self.assertEqual(h["shape"], "convex")
        with self.assertRaises(ValueError):
            poly.stable_foot([h, h])
        with self.assertRaises(ValueError):
            poly.stable_foot([dict(poly.compact(cube() + [13, 0, 0]), id="a")])

    def test_ambiguity_and_no_contact_are_unmeasured(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "steps.csv"
            p.write_text("header\n10,1,0,0,3,4\n11,0,0,0,30,40\n")
            endpoint = {"valid": 1, "count": 2, "worst_mm": 0.3}
            rec = {
                "windows": {
                    "all": {"samples": 2, "both_contact_frames": 0, "max_mm": 40},
                    "postroll": {"contact_fraction": 0.0},
                },
                "stopped": 0,
                "task": {"passed": False, "gates": {"lift": False}},
                "extended": {"passed": False},
                "geometry_and_task_pass": False,
            }
            args = ({"surface": {"p95_mm": 1}}, endpoint, rec, p)
            m = metrics(*args)
            self.assertIsNone(m["static"])
            self.assertFalse(m["static_ok"])
            self.assertIsNone(m["both_peak"])
            self.assertEqual(m["failed_checks"], "lift")
            p.write_text("header\n10,1,0,0,3,4\n12,0,0,0,30,40\n")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                metrics(*args)

    def test_pick_pose_override_exclusions(self):
        with patch(
            "real2sim.grasp.planning.read", return_value={"instances": {"fruit": {}}}
        ):
            for bad in [
                {"jaw_yaw_deg": 181},
                {"jaw_yaw_deg": True},
                {"inventory_pose": True},
                {
                    "arm": "right",
                    "region": "solid",
                    "strategy": "top",
                    "inventory_pose": True,
                    "offset_m": 0.004,
                },
                {"jaw_yaw_deg": 0, "inventory_pose": True},
            ]:
                with self.assertRaises(ValueError):
                    operation(Path("."), dict(kind="pick", target="fruit", **bad))
