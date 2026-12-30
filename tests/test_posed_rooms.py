"""Public calibrated room workflow, including the no-depth contract."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image

from real2sim import engine
from real2sim.__main__ import parser
from real2sim.inputs.arkit.geometry import verify_room
from real2sim.inputs.posed import CV_TO_BLENDER, ingest, read_capture
from real2sim.rooms.brief import brief
from real2sim.rooms.measure import measure, triangulate
from real2sim.rooms.render import plan
from real2sim.rooms.rigs import layout, rigs
from real2sim.viewer.room import report


class PosedRoomTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.capture = self.p / "capture"
        self.blend = self.p / "room.blend"
        self.blend.touch()
        self.rows = []
        for i in range(3):
            pose = np.eye(4)
            pose[0, 3] = i * 0.25
            image = f"input{i}.png"
            Image.new("RGB", (192, 144), (20 + i * 70, 92, 100)).save(self.p / image)
            self.rows.append(
                {
                    "rgb": image,
                    "intrinsics": [128, 126, 96, 72],
                    "c2w_cv": pose.tolist(),
                }
            )
        self.manifest = self.p / "images.json"

    def prepare(self, **extra):
        engine.write(self.manifest, {"frames": self.rows, **extra})
        ingest(self.manifest, self.capture)
        return read_capture(self.capture)

    def test_minimal_rgb_two_views(self):
        self.rows.pop()
        info = self.prepare()
        self.assertEqual([v["role"] for v in info["frames"]], ["reference"] * 2)
        self.assertFalse((self.capture / "depth").exists())
        self.assertEqual(info["geometry_source"], "poses_only")
        self.assertEqual(info["point_count"], 0)
        brief(self.capture, self.p / "packet", False)
        self.assertIsNone(engine.read(self.p / "packet/authoring.json")["points"])
        with self.assertRaises(FileExistsError):
            ingest(self.manifest, self.capture)

    def test_poses_and_units(self):
        for i, f in enumerate(self.rows):
            m = np.array(f.pop("c2w_cv"))
            m[0, 3] *= 1000
            f["intrinsics"] = [[128, 0, 96], [0, 126, 72], [0, 0, 1]]
            if i == 0:
                f["c2w_cv"] = m.tolist()
            if i == 1:
                f["w2c_cv"] = np.linalg.inv(m)[:3].tolist()
            if i == 2:
                f["c2w_blender"] = (m @ CV_TO_BLENDER).tolist()
        data = self.prepare(pose_unit_m=0.001)
        for i, v in enumerate(data["frames"]):
            self.assertEqual(v["intrinsics"], [128, 126, 96, 72])
            self.assertAlmostEqual(v["c2w_cv"][0][3], i * 0.25)
            np.testing.assert_allclose(
                np.asarray(v["c2w_cv"]) @ CV_TO_BLENDER, v["c2w_blender"]
            )

    def test_holdout_not_in_brief_or_sparse_evidence(self):
        for j in (0, 2):
            name = f"z{j}.png"
            Image.fromarray(np.full((144, 192), 10000 + j * 1000, np.uint16)).save(
                self.p / name
            )
            self.rows[j]["depth"] = name
        info = self.prepare(depth_unit_m=0.0001)
        points = np.load(self.capture / "work/points.npy")
        np.testing.assert_allclose(points[:, 2], 1.0)
        self.assertNotIn("depth", info["frames"][1])
        folder = self.p / "packet"
        brief(self.capture, folder, False)
        self.assertNotIn("view_0002", (folder / "authoring.json").read_text())
        spec = engine.read(folder / "design.json")
        with self.assertRaises(ValueError):
            plan(info, spec, True, ["view_0002"])
        with self.assertRaises(ValueError):
            plan(info, spec, False)
        spec["exposure_ev"] = {"view_0002": 0.1}
        with self.assertRaises(ValueError):
            plan(info, spec, True)
        brief(self.capture, self.p / "open", True)
        job = plan(info, engine.read(self.p / "open/design.json"), True)
        self.assertEqual([f["role"] for f in job["frames"]], ["reference"] * 3)

    def test_no_depth_is_never_zero_error(self):
        self.prepare()

        def stub(out, label, *args):
            frames = engine.read(out / "cameras.json")["frames"]
            self.assertTrue(
                all(not f["measure_depth"] and "rgb" not in f for f in frames)
            )
            engine.write(
                out / "audit.json",
                {"cameras": {v["key"]: {"max_error_px": 0.001} for v in frames}},
            )

        with patch("real2sim.engine.blender", stub):
            path = verify_room(self.capture, self.blend, self.p / "geo")
        for v in engine.read(path)["frames"]:
            self.assertEqual(v["status"], "calibration_only")
            self.assertNotIn("median_error_m", v)
            self.assertFalse(v["scene_verified"])

    def test_optional_measurement(self):
        frames = self.prepare()["frames"]
        a, b, c = [f["key"] for f in frames]
        obs = {a: [96, 72], b: [80, 72]}
        src = self.p / "points.json"
        engine.write(src, {"corner": obs})
        res = measure(self.capture, src, self.p / "result.json")
        cor = engine.read(res)["landmarks"]["corner"]
        np.testing.assert_allclose(cor["xyz_m"], [0, 0, 2], atol=1e-8)
        self.assertLess(max(cor["reprojection_error_px"].values()), 1e-6)
        engine.write(src, {"bad": {a: [96, 72], c: [64, 72]}})
        with self.assertRaises(ValueError):
            measure(self.capture, src, self.p / "incorrect.json")
        with self.assertRaises(ValueError):
            triangulate({a: frames[0], b: frames[1]}, {a: [96, 72], b: [96, 72]})

    def test_reject_wrong_convention_assets_or_unsafe_paths(self):
        for i, bad in enumerate(
            [
                {"mesh": "scan.ply"},
                {"key": "../out"},
                {"w2c_cv": np.eye(4).tolist()},
                {"c2w_cv": np.diag([-1, 1, 1, 1]).tolist()},
                {"intrinsics": [100, 0, 55, 72]},
                {"depth": "input0.png"},
                {"rgb": "../photo.jpg"},
                {"rgb": "input1.png"},
            ]
        ):
            with self.subTest(case=i), self.assertRaises(ValueError):
                engine.write(
                    self.manifest,
                    {
                        "frames": [{**self.rows[0], **bad}, *self.rows[1:]],
                        "depth_unit_m": 0.001,
                    },
                )
                ingest(self.manifest, self.p / str(i))

    def test_completed_design_and_offline_report(self):
        info = self.prepare()
        folder = self.p / "author"
        brief(self.capture, folder, False)
        spec = engine.read(folder / "design.json")
        spec.update(
            place_light="Window at left",
            must_have=["panel </script>"],
            objects={k: ["table"] for k in spec["objects"]},
        )
        for i, k in enumerate(("novel_wide", "novel_detail")):
            m = CV_TO_BLENDER.copy()
            m[1, 3] = i + 1
            spec["novel"].append(
                {
                    "key": k,
                    "size": [192, 144],
                    "intrinsics": [128, 126, 96, 72],
                    "c2w_blender": m.tolist(),
                }
            )
        job = plan(info, spec, False)
        self.assertEqual(job["frames"][2]["role"], "check")
        self.assertEqual(job["samples"], 288)
        self.assertEqual(len(job["frames"]), 5)
        draft = plan(info, spec, True, ["view_0000"])
        out = self.p / "draft"
        (out / "work").mkdir(parents=True)
        engine.write(out / "work/0.json", {"key": "view_0000"})
        Image.new("RGB", (96, 72)).save(out / "work/0.png")
        page = report(self.capture, out, info, spec, draft)
        self.assertEqual(page.read_text().count("</script>"), 1)
        self.assertIn("data:image/jpeg;base64,", page.read_text())
        result = engine.read(out / "review.json")
        self.assertFalse(result["scene_verified"])
        self.assertFalse(result["task_verified"])
        self.assertIsNone(result["blind_votes"])

    def test_rig_geometry(self):
        spec = {
            "center_m": [0.2, 1.0],
            "outward": [0, -1],
            "floor_m": -0.05,
            "height_m": 0.74,
            "thickness_m": 0.03,
            "size_m": [1.1, 0.65],
            "items": ["tea", "oats", "cocoa"],
        }
        ticket, cfg = layout(**spec)
        self.assertEqual(len(ticket["objects"]), 3)
        np.testing.assert_allclose(
            np.array(cfg["T"]) @ [*cfg["foot_m"], 1], [0, -0.46, 0, 1]
        )
        with self.assertRaises(ValueError):
            layout(**{**spec, "size_m": [0.28, 0.4]})
        self.prepare()
        engine.write(self.p / "same.json", {"A": spec, "B": spec})
        with self.assertRaises(ValueError):
            rigs(self.capture, self.blend, self.p / "same.json", self.p / "orders")

    def test_documented_examples(self):
        docs = engine.REPO / "examples/rooms"
        spec = engine.read(docs / "views.json")
        for f in spec["frames"]:
            Image.new("RGB", (1280, 960)).save(self.p / f["rgb"])
        engine.write(self.manifest, spec)
        ingest(self.manifest, self.capture)
        path = measure(self.capture, docs / "landmarks.json", self.p / "results.json")
        np.testing.assert_allclose(
            engine.read(path)["landmarks"]["corner"]["xyz_m"], [0, 2, 1.4], atol=1e-7
        )
        for s in engine.read(docs / "stations.json").values():
            layout(**s)

    def test_cli(self):
        for cmd in [
            "ingest m out",
            "brief c out",
            "render c b out --design s --draft",
            "measure c m out",
            "rigs c b s out",
        ]:
            args = parser().parse_args(["scan", *cmd.split()])
            self.assertEqual(args.action, cmd.split()[0])
