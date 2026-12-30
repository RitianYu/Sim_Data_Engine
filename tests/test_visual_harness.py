"""Exercise both reference routes, evidence locks and the two independent review stages."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from real2sim import engine
from real2sim.harness import realism, study, visual, workflow


def complete(form):
    form.update(reviewer="independent", limitations="No blind panel")
    for group in ("views", "inspection", "requirements"):
        for name, row in form[group].items():
            row.update({"finding": "Checked " + name, "pass": True})
            if group == "requirements":
                row["view"] = (
                    name
                    if name in realism.VIEWS
                    else (
                        "cam_left_wrist" if form["stage"] == "isaac" else "novel_wide"
                    )
                )
    return form


class VisualHarness(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p = p = Path(temp.name)
        out = patch.object(engine, "OUTPUT", p)
        out.start()
        self.addCleanup(out.stop)
        self.photos = []
        for i, role in enumerate(("context", "detail")):
            file = p / (role + ".png")
            Image.new("RGB", (32, 16), (i, 17, 117)).save(file)
            self.photos.append(
                {
                    "file": file.name,
                    "role": role,
                    "tags": ["书桌"],
                    "license": "private",
                    "source": "owner",
                }
            )
        self.req = {"id": "house", "artist": "Alice", "prompt": "书桌"}
        engine.write(p / "catalog.json", self.photos)
        engine.write(p / "request.json", self.req)

    def test_author_support_files_cannot_change_the_review_protocol(self):
        p = self.p
        author = p / "artist.py"
        author.write_text("# test")
        work = p / "bundle"
        work.mkdir()
        design = dict(author_files=["catalog.json"])
        paths = study.author_inputs(author, design, work)
        self.assertEqual(engine.read(paths[0]), engine.read(p / "catalog.json"))
        for name in ("../catalog.json", "catalog.json", "request.json", str(p / "request.json")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                study.author_inputs(author, dict(author_files=[name]), work)

    def test_search_and_deduplicate(self):
        p = self.p
        study.prepare(p / "request.json", p / "packet", p / "catalog.json")
        meta = engine.read(p / "packet/study.json")
        self.assertEqual(meta["kind"], "text")
        self.assertEqual(len(meta["references"]), 2)
        with self.assertRaises(ValueError):
            study.select_photos("bathroom", p / "catalog.json")
        (p / "context.png").write_bytes((p / "detail.png").read_bytes())
        with self.assertRaises(ValueError):
            study.select_photos("书桌", p / "catalog.json")
        with self.assertRaisesRegex(ValueError, "Visual source"):
            study.confirm(meta["inputs"])

    def test_uncalibrated_and_ambiguous(self):
        p = self.p
        engine.write(p / "manual.json", dict(self.req, photos=self.photos[:1]))
        study.prepare(p / "manual.json", p / "packet")
        self.assertEqual(engine.read(p / "packet/study.json")["kind"], "photos")
        engine.write(
            p / "manual.json", dict(self.req, capture="room", photos=self.photos)
        )
        with self.assertRaises(ValueError):
            study.prepare(p / "manual.json", p / "bad")

    def test_holdout_never_in_author_packet(self):
        p = self.p
        frames = [
            {
                "key": k,
                "role": role,
                "rgb": k + ".png",
                "c2w_blender": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
            }
            for k, role in (("context", "reference"), ("detail", "check"))
        ]
        data = {
            "frames": frames,
            "source": {"video_id": "kitchen"},
            "origin_in_scan_m": [0, 0, 0],
            "point_count": 0,
        }
        engine.write(p / "capture.json", data)
        engine.write(
            p / "posed.json",
            dict(self.req, capture=".", source="local", license="private"),
        )
        with (
            patch.object(study, "read_capture", return_value=data),
            patch.object(study.brief, "read_capture", return_value=data),
        ):
            study.prepare(p / "posed.json", p / "packet")
        self.assertEqual(
            [v["key"] for v in engine.read(p / "packet/authoring.json")["frames"]],
            ["context"],
        )
        info = engine.read(p / "packet/study.json")
        self.assertFalse(info["seen_all"])
        self.assertEqual(len(info["references"]), 1)
        self.assertIn(str(p / "detail.png"), info["inputs"])

    def make_master(self):
        p = self.p
        (p / "work").mkdir()
        for i, photo in enumerate(self.photos):
            (p / "work" / f"{i}.png").write_bytes((p / photo["file"]).read_bytes())
        engine.write(p / "design.json", {"must_have": ["chair"]})
        engine.write(
            p / "plan.json",
            {"frames": [{"key": "novel_wide"}, {"key": "novel_detail"}]},
        )
        engine.write(
            p / "visual.json",
            dict(
                self.req,
                standard=study.STANDARD,
                draft=False,
                inputs={},
                files=study.snapshot([p / "plan.json", p / "design.json"]),
            ),
        )
        engine.write(p / "status.json", {"stage": "review_required"})
        return complete(visual.form(p))

    def test_further_revision_preserves_prior_signoff(self):
        p = self.p
        critique = self.make_master()
        earlier = study.validate(p)
        with self.assertRaisesRegex(ValueError, "pending"):
            study.revision_evidence(p, earlier)
        engine.write(p / "review.json", critique)
        visual.sign(p, "accept", "first master", p / "review.json")
        paths = study.revision_evidence(p, earlier)
        self.assertIn(p / "release.json", paths)
        self.assertIn(p / "assessment.json", paths)
        engine.write(p / "assessment.json", {"decision": "reject"})
        with self.assertRaisesRegex(ValueError, "receipt"):
            study.revision_evidence(p, earlier)

    def test_every_dimension_blocks_every_new_master(self):
        self.make_master()
        p = self.p
        for kind in ("text", "photos", "posed", "demonstration"):
            engine.write(p / "visual.json", dict(engine.read(p / "visual.json"), kind=kind))
            for dimension in visual.DIMENSIONS:
                with self.subTest(kind=kind, dimension=dimension):
                    critique = complete(visual.form(p))
                    critique["inspection"][dimension]["pass"] = False
                    engine.write(p / "review.json", critique)
                    with self.assertRaisesRegex(ValueError, "Unresolved"):
                        visual.sign(p, "accept", "blocked", p / "review.json")
                    self.assertFalse((p / "release.json").exists())

    def test_reject_incomplete_master(self):
        p = self.p
        report = self.make_master()
        for key in ("views", "requirements", "inspection"):
            r = copy.deepcopy(report)
            r[key].popitem()
            with self.assertRaises(ValueError):
                visual.assess(p, r)
        report["inspection"]["background"]["pass"] = False
        engine.write(p / "form.json", report)
        with self.assertRaisesRegex(ValueError, "Unresolved"):
            visual.sign(p, "accept", "check", p / "form.json")
        visual.sign(p, "reject", "background", p / "form.json")
        self.assertFalse((p / "release.json").exists())
        repair = visual.review_status(p, engine.read(p / "status.json"))
        self.assertIn("--previous", repair["next"])
        self.assertIn("background", str(repair["issues"]))
        with self.assertRaises(ValueError):
            visual.verify(p)

    def test_separate_master_signoff_and_tamper(self):
        p = self.p
        report = self.make_master()
        for delta in (
            {"reviewer": " aLiCE "},
            {"stage": "isaac"},
            {"receipt": "stale"},
        ):
            with self.assertRaises(ValueError):
                visual.assess(p, dict(report, **delta))
        engine.write(p / "form.json", report)
        state = visual.sign(p, "accept", "OK", p / "form.json")
        self.assertFalse(state["physics_verified"])
        self.assertFalse(state["task_verified"])
        engine.write(p / "design.json", {"must_have": []})
        with self.assertRaisesRegex(ValueError, "source changed"):
            visual.verify(p)

    def test_scene_requires_real_sensor_views(self):
        p = self.p
        req = engine.read(engine.REPO / "examples/studio.json")
        manifest = p / "visual_manifest.json"
        art = {
            "artist": "maker",
            "rounds": [{"wide": "context.png", "detail": "detail.png"}],
        }
        engine.write(manifest, art)
        req.update(
            artist="maker",
            art=art,
            visual_standard=study.STANDARD,
            evidence={str(manifest): {"kind": "visual_manifest"}},
        )
        engine.write(p / "request.json", req)
        engine.write(
            p / "support.json",
            {
                "panels": [
                    {
                        "id": "desk",
                        "polygon": [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]],
                        "z": 0.8,
                        "thickness": 0.03,
                    }
                ],
                "rig": {"height_m": 0.7},
            },
        )
        engine.write(p / "checks.json", {})
        engine.write(p / "status.json", {"stage": "review_required"})
        (p / "scene").mkdir()
        (p / "scene/candidate.usdc").write_bytes(b"mock")
        (p / "preview").mkdir()
        for name in realism.VIEWS:
            (p / "preview" / (name + ".png")).write_bytes(
                (p / "detail.png").read_bytes()
            )
        report = complete(visual.form(p))
        self.assertIn("cycles:novel_detail", report["views"])
        self.assertIn("cycles:novel_wide", report["views"])
        for key in ["cam_head", "object/block", "support/desk"]:
            bad = copy.deepcopy(report)
            bad["requirements"][key]["view"] = "room"
            with self.assertRaises(ValueError):
                visual.assess(p, bad)
        engine.write(p / "form.json", report)
        row = {"pixels": {}, "peak_mm": 0.2, "min_support": 1, "ik": {"side": "left"}}
        with patch.object(workflow, "confirm", return_value=row):
            result = workflow.review(p, "accept", "ok", p / "form.json")
            self.assertTrue(result["baseline"]["passed"])
            self.assertEqual(workflow.verify(p, require_baseline=True), result)
            (p / "preview/cam_head.png").write_bytes(b"other")
            with self.assertRaises(ValueError):
                workflow.verify(p)

    def test_material_overrides_are_bounded(self):
        from real2sim.rooms.rigs import appearance

        data = {
            "Wood": {
                "uv": [0.1, 0, 0.7, 0.4],
                "contrast": [1, 1, 1],
                "diffuse_gain": [0.8, 0.6, 0.5],
            }
        }
        self.assertEqual(appearance(data), data)
        with self.assertRaises(TypeError):
            appearance([])
        for invalid in (
            {"Oak": {"uv": [0.5, 0, 0.8, 0.7]}},
            {"Oak": {"contrast": [1, 1, False]}},
            {"Oak": {"spp": 4}},
        ):
            with self.assertRaises(ValueError):
                appearance(invalid)
