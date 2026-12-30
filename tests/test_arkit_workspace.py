"""Geometry checks for ARKitScenes workstations without a simulator."""

import json
import tempfile
import unittest
from itertools import combinations
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from real2sim.inputs.arkit.workspace import plan


def patch(left, right, front, back, z):
    """Triangulated measured rectangle in a local fixture."""
    y, x = np.mgrid[front:back:0.015, left:right:0.015]
    v = np.column_stack((x.ravel(), y.ravel(), np.full(x.size, z)))
    a = np.arange(x.size).reshape(x.shape)[:-1, :-1].ravel()
    w = x.shape[1]
    f = a[:, None, None] + np.array([[0, 1, w], [w, 1, w + 1]])
    return v, f.reshape(-1, 3)


class Workspaces(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "work").mkdir()
        self.floor = patch(-1.25, 1.25, -0.85, 0.01, 0.0)
        self.top = patch(-0.55, 0.55, 0, 0.65, 0.76)
        self.face = {"forward": [0, 1], "plate_xy_m": [1, 1.855], "move_seats": []}
        self.zone = {
            "kind": "table",
            "index": 5,
            "width_m": 1.1,
            "depth_m": 0.65,
            "center_m": [1, 2.325, -0.24],
            "approaches": [self.face],
        }
        source = {"video_id": "video", "visit_id": "visit"}
        self.info = {
            "source": source,
            "origin_in_scan_m": [1, 2, -1],
            "candidate": {**source, "zones": [self.zone]},
        }

    def save(self, *patches, unused=None):
        v = np.vstack([a[np.unique(f)] for a, f in patches])
        if unused is not None:
            np.save(self.root / "work/excluded.npy", unused)
        np.save(self.root / "work/points.npy", v)
        self.info["point_count"] = len(v)
        self.info["geometry_source"] = "depth_samples_only"
        (self.root / "capture.json").write_text(json.dumps(self.info))

    def test_stand_and_multiple_local_contacts(self):
        self.save(self.floor, self.top)
        data = plan(self.root)
        json.dumps(data, allow_nan=False)
        self.assertEqual(data["status"], "geometry_candidate")
        self.assertFalse(data["physics_verified"])
        (s,) = data["stations"]
        np.testing.assert_allclose(s["plate_m"], [0, -0.145, 0.73], atol=1e-6)
        np.testing.assert_allclose(s["worktop_center_m"], [0, 0.325, 0.76])
        np.testing.assert_allclose(s["worktop_size_m"], [1.1, 0.65])
        self.assertAlmostEqual(s["floor_z_m"], 0.0)
        self.assertGreaterEqual(min(s["evidence"]["foot_coverage"]), 0.75)
        self.assertGreaterEqual(min(s["evidence"]["patch_coverage"]), 0.75)
        self.assertEqual(s["height_clearance_m"], 0.10)
        points = s["placements_m"]
        self.assertGreaterEqual(len(points), 2)
        self.assertEqual(len(points), len(s["max_radius_m"]))
        self.assertGreaterEqual(min(s["max_radius_m"]), 0.035)
        for x, y, z in points:
            self.assertLess(abs(x), 0.55)
            self.assertTrue(0 < y < 0.65)
            self.assertAlmostEqual(z, s["worktop_z_m"])
        for a, b in combinations(points, 2):
            self.assertGreaterEqual(np.linalg.norm(np.subtract(a, b)), 0.155)

    def test_rotated_surface_and_correspondence(self):
        self.face.update(forward=[1, 0], plate_xy_m=[0.855, 2])
        self.zone["center_m"] = [1.325, 2, -0.24]
        self.save(*[(v[:, [1, 0, 2]], f) for v, f in (self.floor, self.top)])
        s = plan(self.root)["stations"][0]
        np.testing.assert_allclose(s["plate_m"], [-0.145, 0, 0.73], atol=1e-6)
        self.assertTrue(all(x > 0 for x, y, z in s["placements_m"]))

    def test_scan_holes_and_unreferenced_vertices_are_not_support(self):
        self.save(self.top, unused=self.floor[0])
        result = plan(self.root)
        self.assertEqual(result["status"], "needs_layout_review")
        self.assertEqual(
            result["rejections"][0]["reason"], "insufficient_floor_evidence"
        )
        self.save(self.floor, unused=self.top[0])
        self.assertEqual(plan(self.root)["stations"], [])

    def test_observed_occupancy_is_not_erased_by_movable_labels(self):
        self.face["move_seats"] = [7]
        self.save(self.floor, self.top, patch(-1.2, 1.2, -0.4, -0.18, 0.35))
        result = plan(self.root)
        self.assertEqual(result["stations"], [])
        self.assertEqual(result["rejections"][0]["reason"], "occupied_stand_envelope")

    def test_observed_obstruction_rejected(self):
        self.save(self.floor, self.top)
        self.save(self.floor, self.top, patch(-0.55, 0.55, 0, 0.65, 0.86))
        result = plan(self.root)
        self.assertEqual(result["geometry"], "depth_samples_only")
        self.assertEqual(result["stations"], [])

    def test_small_patch_has_no_distinct_contacts(self):
        self.save(self.floor, patch(-0.07, 0.07, 0.11, 0.25, 0.76))
        result = plan(self.root)
        self.assertEqual(result["stations"], [])
        self.assertEqual(
            result["rejections"][0]["reason"], "insufficient_separate_contacts"
        )

    def test_invalid_data_cannot_pass(self):
        self.info["candidate"]["visit_id"] = "other"
        self.save(self.floor, self.top)
        with self.assertRaisesRegex(ValueError, "identity"):
            plan(self.root)
        self.info["candidate"]["visit_id"] = "visit"
        self.save(self.floor, self.top)
        np.save(self.root / "work/points.npy", np.array([[0, 0, np.nan]]))
        with self.assertRaisesRegex(ValueError, "geometry"):
            plan(self.root)
        self.save(self.floor, self.top)
        self.info["point_count"] += 1
        (self.root / "capture.json").write_text(json.dumps(self.info))
        with self.assertRaisesRegex(ValueError, "disagree"):
            plan(self.root)

    def archives(self, with_seat=False):
        self.zone.update(index=0, width_m=1.90)
        self.info["candidate"]["floor_prior_m"] = -1.0

        def box(label, center, size):
            return {
                "label": label,
                "segments": {
                    "obbAligned": {
                        "centroid": center,
                        "axesLengths": size,
                        "normalizedAxes": np.eye(3).ravel().tolist(),
                    }
                },
            }

        objects = [box("table", [1, 2.325, -0.62], [1.9, 0.65, 0.76])]
        if with_seat:
            objects.append(box("chair", [1, 1.58, -0.68], [2.4, 0.36, 0.64]))
        with ZipFile(self.root / "video.zip", "w") as z:
            z.writestr("video_3dod_annotation.json", json.dumps({"data": objects}))

    def test_optional_search_preserves_default_and_finds_two_ends(self):
        self.archives()
        self.save(self.floor, patch(-0.95, 0.95, 0, 0.65, 0.76))
        original = plan(self.root)
        self.assertNotIn("region_pair", original)
        self.assertEqual(len(original["stations"]), 1)
        result = plan(self.root, expand=True, archives=self.root)
        self.assertEqual(
            result["stations"][: result["original_station_count"]], original["stations"]
        )
        self.assertEqual(plan(self.root), original)
        pair = result["region_pair"]
        self.assertGreaterEqual(pair["distance_m"], 0.75)
        self.assertGreaterEqual(pair["nearest_sites_m"], 0.155)
        self.assertFalse(pair["different_furniture"])
        self.assertTrue(pair["stand_envelopes_disjoint"])
        for k in pair["station_indices"]:
            self.assertGreaterEqual(len(result["stations"][k]["placements_m"]), 2)
        json.dumps(result, allow_nan=False)

    def test_shifted_stand_cannot_hide_an_annotated_chair(self):
        self.archives(with_seat=True)
        self.save(self.floor, patch(-0.95, 0.95, 0, 0.65, 0.76))
        result = plan(self.root, expand=True, archives=self.root)
        self.assertIsNone(result["region_pair"])
        self.assertEqual(result["stations"], plan(self.root)["stations"])

    def test_other_side_keeps_the_original_zone(self):
        self.archives()
        self.save(
            patch(-1.25, 1.25, 0.65, 1.50, 0.0), patch(-0.95, 0.95, 0, 0.65, 0.76)
        )
        result = plan(self.root, expand=True, archives=self.root)
        self.assertEqual(result["original_station_count"], 0)
        s = result["stations"][0]
        self.assertEqual(s["zone_index"], 0)
        self.assertIsNone(s["approach_index"])
        self.assertEqual(s["source"], "alternate_face")
        self.assertTrue(s["evidence"]["shifted_obb_clear"])
        self.assertEqual(s["forward"], [0.0, -1.0])

    def test_expansion_requires_matching_capture_annotation(self):
        self.archives()
        self.zone["width_m"] = 1.5
        self.save(self.floor, self.top)
        with self.assertRaisesRegex(ValueError, "archives"):
            plan(self.root, expand=True)
        with self.assertRaisesRegex(ValueError, "annotation"):
            plan(self.root, expand=True, archives=self.root)
