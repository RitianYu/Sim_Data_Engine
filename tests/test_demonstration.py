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
        with self.assertRaisesRegex(ValueError, "not approved"):
            demo_report.export([output], self.root / "blocked")
        self.assertFalse((self.root / "blocked").exists())
        with self.assertRaisesRegex(ValueError, "not approved"):
            demonstration.verify(output)
        report = demo_report.export([output], self.root / "site", preview=True)
        self.assertFalse(report["visual_approved"])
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

    def test_actual_encoded_clock_including_last_picture(self):
        from real2sim.harness.demo_render import encode

        for name, times in [
            ("steady", [i/24 for i in range(8)]),
            ("variable", [0, .1, .139, .1804, .2, .2189, .360, .412]),
        ]:
            out = self.root / name
            out.mkdir()
            files = []
            for i in range(len(times)):
                file = out / f"{i}.png"
                Image.new("RGB", (64, 48), (25 * i, 64, 75)).save(file)
                files.append(file)
            source = {"frames": len(times), "time_s": times, "size_wh": [64, 48]}
            self.assertLess(encode(files, source, out), 0.001)
            self.assertEqual(video.clock(out / "replica.mp4")["frames"], 8)

    def test_same_routing_for_every_evidence_source(self):
        from real2sim.harness.tools import route

        for intent, kind in [("prompt", "text"), ("prompt", "photos"),
                             ("prompt", "posed"), ("demonstration", "photos")]:
            skills = route("create", "visual", input_mode=intent, reference=kind)
            self.assertIn(".agents/skills/r2s-create/SKILL.md", skills)
            self.assertEqual(skills[-1], ".agents/skills/r2s-visual-review/SKILL.md")

    def mock_master(self, spec):
        """Tiny renderer fixture, including shot selection and the real review checks."""
        from real2sim.assets.factory import checksum
        from real2sim.harness import study
        from real2sim.rooms.animated import plan

        master = self.root / "master"
        (master / "work").mkdir(parents=True)
        packet = self.packet / "author"
        meta = read(packet / "study.json")
        design = dict(exposure_gain=.8, inferred=["occlusion"], place_light="indoor",
                      must_have=["handle"])
        job, _ = plan(spec, meta, design, False)
        self.assertEqual(len(job["frames"]), len(spec["keyframes"]) + 2)
        self.assertEqual(job["samples"], 288)
        self.assertEqual(job["sensor_exposures"], 1)
        for n in (False, 0, 9):
            with self.assertRaisesRegex(ValueError, "sensor samples"):
                plan(spec, meta, dict(design, sensor_exposures=n), False)
        with self.assertRaises(ValueError):
            plan(spec, meta, dict(design, exposure_gain=0), False)
        write(master / "plan.json", job)
        write(master / "design.json", design)
        (master / "room.blend").write_bytes(b"BLENDER-mock")
        for i in range(len(job["frames"])):
            Image.new("RGB", (64, 48), (20, i, 30)).save(master / "work" / f"{i}.png")
        write(master / "visual.json", dict(
            meta, input_mode="demonstration", demo=checksum(self.packet / "demo.json"),
            packet=checksum(packet / "study.json"), draft=False,
            files=study.snapshot(p for p in master.rglob("*") if p.is_file())))
        write(master / "status.json", {"stage": "review_required"})
        return master

    def feedback(self, folder):
        from real2sim.harness import visual

        report = visual.form(folder)
        report.update(reviewer="reviewer", limitations="fixture only")
        for group in ("views", "requirements", "inspection"):
            for row in report[group].values():
                row.update(finding="fixture", **{"pass": True})
                if group == "requirements":
                    row.update(view=next(iter(report["views"])))
        return report

    def test_static_and_motion_reviews_both_required(self):
        import shutil
        from real2sim.assets.factory import checksum
        from real2sim.harness import study, visual, demo_render

        spec = self.prepare()
        master = self.mock_master(spec)
        p = self.root
        with self.assertRaisesRegex(ValueError, "not approved"):
            demo_render.master_plan(self.packet, master)
        feedback = self.feedback(master)
        self.assertEqual(set(feedback["inspection"]), set(visual.DIMENSIONS))
        decision = p / "decision.json"
        write(decision, feedback)
        visual.sign(master, "accept", "unit fixture", decision)
        demo_render.master_plan(self.packet, master)
        take = p / "take"
        take.mkdir()
        trace = tracks(spec["evidence"][str(self.movie)])
        write(take / "tracks.json", trace)
        shutil.copyfile(master / "room.blend", take / "scene.blend")
        film(take / "replica.mp4", 10)
        Image.new("RGB", (20, 20), "grey").save(take / "novel.jpg")

        def render_stamp(preview):
            write(take / "render.json", dict(
                standard=study.STANDARD, preview=preview, samples=288, sensor="vtt.calibrated",
                master=visual.receipt(master), packet=checksum(self.packet / "demo.json"),
                outputs=study.snapshot(take / k for k in
                    ("scene.blend", "replica.mp4", "tracks.json", "novel.jpg"))))
            write(take / "status.json", dict(stage="render_complete", preview=preview,
                                             receipt=checksum(take / "render.json")))

        fit = p / "fit"
        render_stamp(True)
        with self.assertRaisesRegex(ValueError, "verified master render"):
            demo_fit.bind(self.packet, take, "case", fit, master=master)
        render_stamp(False)
        demo_fit.bind(self.packet, take, "case", fit, master=master)
        with self.assertRaisesRegex(ValueError, "not approved"):
            demo_report.export([fit], p / "blocked")
        report = self.feedback(fit)
        self.assertEqual(report["stage"], "replay")
        self.assertIn("video_000001", report["views"])
        self.assertIn("master_novel_detail", report["views"])
        report["inspection"]["materials"]["pass"] = False
        write(decision, report)
        with self.assertRaisesRegex(ValueError, "Unresolved visual defects"):
            visual.sign(fit, "accept", "unit", decision)
        report["inspection"]["materials"]["pass"] = True
        write(decision, report)
        result = visual.sign(fit, "accept", "unit", decision)
        self.assertEqual(result["through"], "replay")
        self.assertFalse(result["task_verified"])
        with self.assertRaisesRegex(ValueError, "preview cannot publish"):
            demo_report.export([fit], p / "mixed", preview=True, with_review=True)
        self.assertTrue(demo_report.export([fit], p / "signed", with_review=True)["visual_approved"])
        page = (p / "signed/index.html").read_text()
        self.assertIn('"reviews":[{"views":', page)
        self.assertEqual(page.count('"limitations":"fixture only"'), 2)
        self.assertNotIn(str(self.root), page)
        (master / "room.blend").write_bytes(b"BLENDER-revised")
        with self.assertRaisesRegex(ValueError, "source changed"):
            visual.verify(fit)
        with self.assertRaises(ValueError):
            demo_report.export([fit], p / "stale")
        self.assertFalse((p / "stale").exists())

    def test_appearance_video_uses_ordinary_study(self):
        from real2sim.harness import study

        self.prepare()
        request, out = self.root / "tour.json", self.root / "tour"
        write(request, dict(artist="author", id="tour", video="raw.mp4", count=4,
                            prompt="Study only the bench", source="owner", license="test"))
        study.prepare(request, out)
        spec = read(out / "study.json")
        self.assertEqual(spec["kind"], "photos")
        self.assertEqual(len(spec["references"]), 4)
        self.assertFalse((out / "demo.json").exists())
        self.movie.write_bytes(b"replaced")
        with self.assertRaisesRegex(ValueError, "Visual source changed"):
            study.confirm(spec["inputs"])

    def test_mismatched_demo_master_and_missing_evidence(self):
        from real2sim.harness import demo_render, visual

        master = self.mock_master(self.prepare())
        other = self.root / "other"
        video.intake(self.movie, other, demonstrator="human", annotations=[],
                     artist="another", prompt="Different operation", count=5)
        with self.assertRaisesRegex(ValueError, "animated master"):
            demo_render.master_plan(other, master, preview=True)
        report = self.feedback(master)
        report["inspection"]["geometry"]["pass"] = False
        write(self.root / "failed.json", report)
        visual.sign(master, "reject", "arm geometry", self.root / "failed.json")
        with self.assertRaisesRegex(ValueError, "not approved"):
            demo_render.master_plan(self.packet, master)
        with self.assertRaisesRegex(ValueError, "pending"):
            visual.sign(master, "accept", "no revision", self.root / "failed.json")
