"""Metric scan input invariants. Synthetic data only, no simulator required."""

import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image

from real2sim import engine
from real2sim.inputs.arkit import capture, geometry, ingest
from real2sim.inputs.arkit.catalog import select
from real2sim.viewer.appearance import compare


class ScanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.p = Path(folder.name)

    def test_metric_pose_interpolation_and_projection(self):
        track = np.array([[0, 0, 0, 0, -2, 0, 0], [0.1, 0, 0, np.pi, 4, 0, 0]], float)
        T, bracket = capture.match(track, 0.05)
        self.assertEqual(bracket, [0, 0.1])
        np.testing.assert_allclose(T[:3, 3], [3, 0, 0], atol=1e-6)
        np.testing.assert_allclose(T[:3, :3].T @ T[:3, :3], np.eye(3), atol=1e-6)
        uv, z = geometry.project(
            np.array([[3, 0, 2]]), {"c2w_cv": T, "intrinsics": [100, 110, 35, 30]}
        )
        np.testing.assert_allclose(uv, [[35, 30]], atol=1e-5)
        np.testing.assert_allclose(z, [2])
        self.assertIsNone(capture.match(track, 0.11))
        track[1, 0] = 0.4
        self.assertIsNone(capture.match(track, 0.02))

    def test_pose_diversity_and_worktop_target(self):
        track = np.zeros((6, 7))
        track[:, 0] = np.arange(6) * 0.1
        track[:, 4] = np.array([0, -0.02, -0.05, -0.9, -1.3, -1.8])
        keys = [f"12345678_0.{k}00" for k in range(6)]
        zones = [{"center_m": [0.0, 0.0, 1.3]}, {"center_m": [1.8, 0.0, 1.3]}]
        result = ingest.viewpoints(track, set(keys), zones, 3)
        self.assertIn(keys[0], result)
        self.assertIn(keys[-1], result)
        self.assertEqual(len(set(result)), 3)
        self.assertEqual(result, ingest.viewpoints(track, keys[::-1], zones, 3))
        with self.assertRaises(ValueError):
            ingest.viewpoints(track[::-1], keys, zones, 3)
        with self.assertRaises(ValueError):
            ingest.viewpoints(track, keys[:2], zones, 3)

    def test_depth_evidence_is_unconnected(self):
        Image.fromarray(np.full((24, 24), 1000, np.uint16)).save(self.p / "d.png")
        row = {
            "depth": "d.png",
            "c2w_cv": np.eye(4).tolist(),
            "intrinsics": [20, 20, 12, 12],
        }
        v = capture.unproject(self.p, row, step=4)
        self.assertEqual(v.shape, (36, 3))
        np.testing.assert_allclose(v[:, 2], 1)

    def test_cropped_comparison_camera(self):
        poses = []
        for pos in [9.0, 0.0, 0.1]:
            T = np.eye(4)
            T[0, 3] = pos
            poses.append(
                {
                    "size": [320, 240],
                    "intrinsics": [240.0, 240.0, 160.0, 120.0],
                    "c2w_cv": T.tolist(),
                    "valid_fraction": 1.0,
                }
            )
        v = np.mgrid[-0.9:0.9:0.05, -0.8:0.8:0.05].reshape(2, -1).T
        xyz = np.column_stack([v, np.full(len(v), 2.0)])
        capture.assign_roles(poses, np.array([[0, 0, 2]]), xyz)
        self.assertEqual(poses[1]["role"], "check")
        self.assertGreater(poses[1]["roi_occupancy"], 0.25)
        self.assertEqual(poses[-1]["roi_occupancy"], 0)

    def test_raw_folder_and_zip_pairing(self):
        video = "12345678"
        raw = self.p / "raw"
        d = raw / "Training" / video
        (d / "wide").mkdir(parents=True)
        (d / "wide_intrinsics").mkdir()
        (raw / "metadata.csv").write_text(
            "video_id,visit_id,fold,is_in_threedod,is_in_upsampling,sky_direction\n12345678,91,Training,True,True,Up\n"
        )
        boxes = [
            {
                "label": "table",
                "segments": {
                    "obbAligned": {
                        "centroid": [x, 0.0, 0.4],
                        "axesLengths": [1.0, 0.6, 0.8],
                        "normalizedAxes": np.eye(3).ravel().tolist(),
                    }
                },
            }
            for x in [0.0, 2.0]
        ]
        engine.write(d / (video + "_3dod_annotation.json"), {"data": boxes})
        # The official mesh is intentionally absent.
        (d / "lowres_wide.traj").write_text(
            "".join(f"{k * 0.1} 0 0 0 0 0 0\n" for k in range(4))
        )
        depth = self.p / "d.png"
        Image.fromarray(np.full((48, 64), 1000, np.uint16)).save(depth)
        with ZipFile(d / "highres_depth.zip", "w") as z:
            for k in range(4):
                key = f"{video}_0.{k}00"
                Image.new("RGB", (64, 48)).save(d / "wide" / (key + ".png"))
                (d / "wide_intrinsics" / (key + ".pincam")).write_text(
                    "64 48 50 50 32 24"
                )
                if k != 2:
                    z.write(depth, "highres_depth/" + key + ".png")
        cache = self.p / "cache"
        self.assertEqual(ingest.catalog(raw, cache), 1)
        with self.assertRaises(ValueError):
            select(cache / "catalog.zip", 2)
        data = select(cache / "catalog.zip", 1)
        sel = self.p / "selection.json"
        engine.write(sel, data)
        self.assertEqual(ingest.pack(raw, sel, video, cache, 4), 3)
        with self.assertRaises(FileExistsError):
            ingest.pack(raw, sel, video, cache, 4)
        out = self.p / "case"
        capture.prepare(sel, video, cache, out)
        meta = engine.read(out / "capture.json")
        self.assertFalse(meta["mesh_imported"])
        self.assertEqual([p.name for p in (out / "work").iterdir()], ["points.npy"])
        with ZipFile(cache / (video + ".zip")) as z:
            self.assertFalse(any(name.endswith(".ply") for name in z.namelist()))
        with self.assertRaisesRegex(ValueError, "room frame selection"):
            capture.prepare(sel, video, cache, self.p / "bad", keys=["invalid"])
        with self.assertRaisesRegex(ValueError, "Missing check camera"):
            capture.prepare(sel, video, cache, self.p / "missing", check_key="missing")
        self.assertEqual(meta["depth_unit_m"], 0.001)
        self.assertEqual(len(meta["frames"]), 3)
        check = next(r for r in meta["frames"] if r["role"] == "check")
        self.assertNotIn(check["rgb"], engine.read(out / "evidence.json")["images"])
        np.testing.assert_allclose(
            np.array(check["c2w_blender"])[:3, :3], np.diag([1, -1, -1])
        )
        self.assertFalse(meta["physics_verified"])
        data["scenes"] *= 2
        data["requested"] = 2
        engine.write(sel, data)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            capture.prepare(sel, video, cache, self.p / "dup")

    def test_depth_coverage_and_reprojection(self):
        p = self.p
        (p / "work").mkdir()
        camera = {
            "key": "hold",
            "depth": "d.png",
            "role": "check",
            "intrinsics": [120, 120, 120, 120],
            "c2w_cv": np.eye(4).tolist(),
            "size": [240, 240],
        }
        Image.fromarray(np.full((240, 240), 2000, np.uint16)).save(p / "d.png")
        engine.write(p / "capture.json", {"frames": [camera], "roi_half_width_m": 1.0})
        pred = np.full((20, 20), 2.03)
        info = engine.read(p / "capture.json")
        m = geometry.metrics(p, info, camera, pred, {"max_error_px": 0.002})
        self.assertAlmostEqual(m["median_error_m"], 0.03)
        self.assertEqual(m["depth_samples"], 100)
        self.assertFalse(m["scene_verified"])
        with self.assertRaisesRegex(ValueError, "projection"):
            geometry.metrics(p, info, camera, pred, {"max_error_px": 3})
        with self.assertRaisesRegex(ValueError, "overlap"):
            geometry.metrics(
                p, info, camera, np.zeros_like(pred), {"max_error_px": 0.002}
            )

    def test_full_frame_photometric_error(self):
        pic = self.p / "source.png"
        img = self.p / "render.png"
        out = self.p / "error.png"
        Image.new("RGB", (48, 32), "white").save(pic)
        Image.new("RGBA", (24, 16), "white").save(img)
        m = compare(pic, img, out, 90)
        self.assertAlmostEqual(m["ssim"], 1)
        self.assertEqual(m["mae_rgb_255"], 0)
        with Image.open(out) as result:
            self.assertEqual(result.size, (16, 24))
        Image.new("RGBA", (24, 16), (255, 255, 255, 0)).save(img)
        m = compare(pic, img, out, 0)
        self.assertEqual(m["missing_fraction"], 1)
        self.assertAlmostEqual(m["mae_rgb_255"], 255)
        self.assertLess(m["ssim"], 0.001)
        with Image.open(out) as result:
            self.assertEqual(result.getpixel((10, 10)), (169, 86, 225))

    def test_reject_unmatched_photo_dimensions(self):
        pic = self.p / "photo.png"
        out = self.p / "out.png"
        Image.new("RGB", (24, 16)).save(pic)
        for size, error in [((16, 24), "aspect"), ((8, 8), "pixels")]:
            rendered = self.p / "render.png"
            Image.new("RGBA", size).save(rendered)
            with self.assertRaisesRegex(ValueError, error):
                compare(pic, rendered, out, 0)
