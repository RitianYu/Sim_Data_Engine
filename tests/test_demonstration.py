"""The demonstration pipeline may check timing and visual fit, never release an episode."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg as ff
import numpy as np
from PIL import Image

from real2sim.engine import REPO, read, write
from real2sim.harness import demo_fit, demo_report, demo_solve, demonstration, workflow
from real2sim.inputs import video


def film(path, delta=0):
    encoder = ff.write_frames(str(path), (64, 48), fps=12, codec="libx264")
    encoder.send(None)
    try:
        for i in range(8):
            img = np.full((48, 64, 3), 50 + delta, np.uint8)
            img[:, i * 6 : i * 6 + 8] = 200
            encoder.send(img.tobytes())
    finally:
        encoder.close()


def tracks(sha):
    return {
        "video_sha256": sha,
        "method": "synthetic test",
        "limitations": ["no calibration"],
        "labels": {"left": "left jaw"},
        "events": [{"frame": 1, "label": "</script>"}],
        "frames": [
            {
                "frame": i,
                "points": {
                    "left": {
                        "xyz": [i / 100, 0.0, 0.0],
                        "uv": [i + 1, 20],
                        "observed": [i, 20] if i % 2 == 0 else None,
                    }
                },
            }
            for i in range(8)
        ],
    }


class Demo(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        p = patch("real2sim.engine.OUTPUT", self.root)
        p.start()
        self.addCleanup(p.stop)
        self.movie = self.root / "raw.mp4"
        film(self.movie)
        self.packet = self.root / "packet"

    def prepare(self, labels=()):
        video.intake(
            self.movie,
            self.packet,
            demonstrator="robot",
            annotations=labels,
            artist="author",
            prompt="Replicate motion.",
            count=4,
        )
        return read(self.packet / "demo.json")

    def test_no_annotations_until_alignment(self):
        spec = self.prepare()
        self.assertEqual(spec["annotations"], [])
        self.assertEqual(4, len(spec["keyframes"]))
        self.assertFalse(demonstration.verify(self.packet)["task_verified"])
        self.assertFalse((self.packet / "visual.json").exists())
        with self.assertRaises(ValueError):
            self.prepare()
        (self.packet / "frames/002.png").write_bytes(b"stale")
        with self.assertRaisesRegex(ValueError, "source changed"):
            video.verify_packet(self.packet)

    def test_scene_intake(self):
        request = read(REPO / "examples/studio_adapt.json")
        request.update(
            input_mode="demonstration",
            videos=["raw.mp4"],
            demonstrator="robot",
            evidence_notes="Camera uncalibrated.",
        )
        f = self.root / "request.json"
        with patch.object(workflow, "reference", return_value=("x5", "v01")):
            write(f, request)
            self.assertEqual(workflow.resolve(f)["motion_policy"], "motion_guided")
            for change in [
                {"videos": []},
                {"annotations": None},
                {"annotations": ["raw.mp4"]},
                {"demonstrator": "unknown"},
                {"annotations": "file.npz"},
            ]:
                write(f, dict(request, **change))
                with self.assertRaises(ValueError):
                    workflow.resolve(f)

    def test_optional_prior_requires_registered_clock(self):
        path = self.root / "measurements.npz"
        data = np.zeros((4, 2, 7))
        data[:, :, 3] = 1.0
        data[:, 0, 0] = np.linspace(0, 1, 4)
        np.savez(path, t=np.linspace(0, 1, 4), eef_base=data)
        spec = self.prepare([path])
        profile = {
            "annotation_index": 0,
            "world_from_base": np.eye(4).tolist(),
            "start_s": 0,
            "seconds_per_video_second": 1,
        }
        prior = demo_solve.registered_positions(spec, profile)
        np.testing.assert_allclose(prior["left"][:, 0], spec["clock"]["time_s"])
        with self.assertRaises(ValueError):
            demo_solve.registered_positions(
                spec, dict(profile, seconds_per_video_second=2)
            )
        path.write_bytes(b"wrong annotation")
        with self.assertRaises(ValueError):
            video.verify_packet(self.packet)

    def test_visual_chain(self):
        spec = self.prepare()
        project = {
            "intrinsics": [60, 60, 32, 24],
            "center_m": [0, 0, -2],
            "world_to_camera": np.eye(3).tolist(),
        }
        arm = {
            "label": "arm",
            "base_m": [0, 0, 0],
            "lengths_m": [0.2, 0.2, 0.1],
            "anchors": [],
        }
        for i in [0, 7]:
            initial = [i * 5, 0, 0, i * 5, 0]
            xyz = demo_solve.chain(np.zeros(3), np.array(arm["lengths_m"]), initial)
            pixels = demo_solve.camera(project)(xyz[1:]).ravel().tolist()
            arm["anchors"].append(
                {
                    "frame": i,
                    "pixels": pixels,
                    "tip_z_m": 0,
                    "sigma_z_m": 0.01,
                    "initial_deg": initial,
                    "opening_m": 0.02,
                    "visible": True,
                }
            )
        rig = self.root / "rig.json"
        t = tracks(spec["evidence"][str(self.movie)])
        write(rig, dict(t, camera=project, arms={"left": arm}))
        result = demo_solve.solve(self.packet, rig, self.root / "solved")
        self.assertFalse(result["task_verified"])
        out = read(self.root / "solved/tracks.json")
        for row in out["frames"]:
            xyz = np.array(row["points"]["left"]["joints_m"])
            np.testing.assert_allclose(
                np.linalg.norm(np.diff(xyz, axis=0), axis=1), arm["lengths_m"]
            )

    def test_pair_and_stale_evidence(self):
        spec = self.prepare()
        take = self.root / "take"
        take.mkdir()
        film(take / "replica.mp4", delta=50)
        Image.new("RGB", (20, 20), "black").save(take / "novel.jpg")
        # Container signature only. A real engine re-open is an independent review.
        (take / "scene.blend").write_bytes(b"BLENDER-v-test")
        trace = tracks("wrong")
        write(take / "tracks.json", trace)
        output = self.root / "fit"
        with self.assertRaisesRegex(ValueError, "Wrong source"):
            demo_fit.bind(self.packet, take, "Test", output)
        trace["video_sha256"] = spec["evidence"][str(self.movie)]
        write(take / "tracks.json", trace)
        m = demo_fit.bind(self.packet, take, "Test", output)
        self.assertEqual(m["fit_px"]["left"], {"n": 4, "median_px": 1.0, "p90_px": 1.0})
        report = demo_report.export([output], self.root / "site")
        self.assertFalse(report["task_verified"])
        page = Path(report["page"]).read_text()
        self.assertNotIn(str(self.root), page)
        self.assertEqual(page.count("</script>"), 1)
        self.assertEqual(video.clock(self.root / "site/1/pair.mp4")["frames"], 8)
        (take / "scene.blend").write_bytes(b"BLENDER-changed")
        with self.assertRaises(ValueError):
            demo_fit.verified(output)

    def test_probes_require_matched_trajectory_and_replay(self):
        from real2sim.harness.demo_contacts import inspect

        spec = [
            {
                "record": "first.npz",
                "replay": "second.npz",
                "track": "left",
                "frames": [0, 7],
                "pairs": ["Inside|Test"],
                "scope": "contact only",
            }
        ]
        write(self.root / "probes.json", spec)
        pose = np.zeros((8, 7))
        pose[:, 0] = np.arange(8) / 100
        pose[:, 6] = 1
        arrays = {
            "frame": np.arange(8),
            "motion": pose,
            "command": pose[:, None, :],
            "drivers": ["Inside"],
            "Inside|Test": np.ones(8),
        }
        for name in ("first", "second"):
            np.savez(self.root / (name + ".npz"), **arrays)
        result, _ = inspect(self.root, tracks("test"))
        self.assertEqual(result[0]["displacement_cm"], 7.0)
        wrong = tracks("test")
        wrong["frames"][0]["points"]["left"]["xyz"][0] = 0.01
        with self.assertRaisesRegex(ValueError, "differs"):
            inspect(self.root, wrong)
        arrays["Inside|Test"][4] = 0
        np.savez(self.root / "second.npz", **arrays)
        with self.assertRaisesRegex(ValueError, "interaction"):
            inspect(self.root, tracks("test"))

    def test_bad_times_and_anchors(self):
        meta = {"frames": 8, "size_wh": [64, 48], "time_s": list(range(8))}
        for change in [
            {"frames": 9},
            {"time_s": list(range(1, 9))},
            {"size_wh": [68, 120]},
        ]:
            with self.assertRaises(ValueError):
                demo_fit.check_clock(meta, dict(meta, **change))
        for bad in [
            {"xyz": [0, 0, float("nan")]},
            {"observed": [100, 1]},
            {"uv": [1, "x"]},
        ]:
            data = tracks("test")
            data["frames"][1]["points"]["left"].update(bad)
            with self.assertRaises(ValueError):
                demo_fit.residuals(data, meta)
