"""Reference provenance, revision evidence and per-camera visual release checks."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from real2sim.engine import REPO, read, write
from real2sim.harness import realism, study, visual, workflow


class VisualReview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.world = self.root / "final.py"
        self.world.write_text("# revised frame")
        (self.root / "first.py").write_text("# initial frame")
        (self.root / "prompt.txt").write_text("Make reference only")
        (self.root / "preview").mkdir()
        for i, name in enumerate(
            ["photo", "concept", "before", "after", "detail", "detail2"]
        ):
            Image.new("RGB", (20, 10), (10 + i, 0, 0)).save(self.root / (name + ".png"))
        for i, v in enumerate(realism.VIEWS):
            Image.new("RGB", (20, 10), (20 + i, 0, 0)).save(
                self.root / "preview" / (v + ".png")
            )
        self.doc = {
            "artist": "author",
            "critic": "independent",
            "assets": [],
            "references": [
                {
                    "file": "photo.png",
                    "source": "user",
                    "license": "private",
                    "role": "photo",
                },
                {
                    "file": "concept.png",
                    "source": "generated",
                    "license": "private",
                    "role": "concept",
                    "prompt": "prompt.txt",
                    "opt_in": True,
                },
            ],
            "rounds": [
                {
                    "wide": "before.png",
                    "detail": "detail.png",
                    "seconds": 3,
                    "findings": "blank lids",
                    "change": "model seams",
                    "world": "first.py",
                },
                {
                    "wide": "after.png",
                    "detail": "detail2.png",
                    "seconds": 2,
                    "findings": "legible",
                    "change": "add print",
                    "world": "final.py",
                },
            ],
        }
        self.manifest = self.root / "art.json"
        self.req = {"input_mode": "prompt", "evidence": {}, "world": str(self.world)}
        write(
            self.root / "request.json",
            {"artist": "author", "visual_standard": study.STANDARD, "mode": "adapt"},
        )
        write(self.root / "checks.json", {})
        self.form = visual.form(self.root)
        self.form.update(reviewer="reviewer", limitations="single view set")
        for v, item in self.form["views"].items():
            item["finding"] = v + " checked"
            item["pass"] = True
        for k, item in self.form["requirements"].items():
            item.update(
                view=k if k in realism.VIEWS else "room",
                finding=k + " inspected",
                **{"pass": True},
            )
        for k, item in self.form["inspection"].items():
            item.update(finding=k + " inspected", **{"pass": True})

    def collect(self):
        write(self.manifest, self.doc)
        return realism.collect(self.manifest, self.req)

    def test_real_instruction_path_and_binding(self):
        self.collect()
        self.assertEqual(len(self.req["evidence"]), 10)
        x = read(REPO / "examples/studio.json")
        x.update(world=self.world.name, visual_manifest="art.json")
        p = self.root / "request.json"
        write(p, x)
        with self.assertRaisesRegex(ValueError, "visual_manifest.sourcing"):
            workflow.resolve(p)
        self.doc["sourcing"] = "sourcing.json"
        self.req["evidence"] = {}
        self.collect()
        write(self.root / "sourcing.json", {})
        with (
            patch.object(workflow, "reference", return_value=("x5", "base")),
            patch("real2sim.harness.sourcing.bind", return_value={}) as bind,
        ):
            out = workflow.resolve(p)
        bind.assert_called_once()
        self.assertEqual(out["art"], self.doc)
        self.assertEqual(out["evidence"], self.req["evidence"])
        self.assertIn("Cycles", realism.brief())

    def test_require_real_photo_and_synthetic_consent(self):
        for change in ("missing", "duplicate", "declined", "demo"):
            with self.subTest(change=change):
                case = copy.deepcopy(self.doc)
                if change == "missing":
                    case["references"].pop(0)
                if change == "duplicate":
                    case["references"][1]["file"] = "photo.png"
                if change == "declined":
                    case["references"][1]["opt_in"] = False
                write(self.manifest, case)
                req = dict(
                    self.req,
                    evidence={},
                    input_mode="demonstration" if change == "demo" else "prompt",
                )
                with self.assertRaises(ValueError):
                    realism.collect(self.manifest, req)

    def test_revision_is_independent_and_not_reused(self):
        for field, value in (
            ("detail", "photo.png"),
            ("wide", "before.png"),
            ("seconds", 0),
            ("change", ""),
            ("world", "first.py"),
        ):
            case = copy.deepcopy(self.doc)
            case["rounds"][-1][field] = value
            write(self.manifest, case)
            with self.subTest(field=field), self.assertRaises(ValueError):
                realism.collect(self.manifest, dict(self.req, evidence={}))
        self.doc["critic"] = "author"
        with self.assertRaisesRegex(ValueError, "Independent"):
            self.collect()

    def test_stale_and_missing_views(self):
        self.assertTrue(visual.assess(self.root, self.form)["passed"])
        r = copy.deepcopy(self.form)
        del r["views"]["cam_left_wrist"]
        with self.assertRaises(ValueError):
            visual.assess(self.root, r)
        (self.root / "preview/top.png").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "top"):
            visual.assess(self.root, self.form)
        (self.root / "preview/top.png").unlink()
        with self.assertRaises(FileNotFoundError):
            visual.form(self.root)

    def test_unresolved_defects_and_old_scores(self):
        self.form["inspection"]["materials"]["pass"] = False
        self.assertFalse(visual.assess(self.root, self.form)["passed"])
        self.form["inspection"]["materials"]["pass"] = True
        self.form["blockers"] = ["floating milk"]
        self.assertFalse(visual.assess(self.root, self.form)["passed"])
        with self.assertRaises(ValueError):
            visual.assess(self.root, dict(self.form, scores={"materials": 10}))

    def test_no_self_review_or_bypass(self):
        write(self.root / "status.json", {"stage": "review_required"})

        f = self.root / "form.json"
        with patch.object(workflow, "confirm", return_value={}):
            with self.assertRaisesRegex(ValueError, "critique"):
                workflow.review(self.root, "accept", "text")
            for change in ({"reviewer": "author"}, {"blockers": ["missing food"]}):
                write(f, dict(self.form, **change))
                with self.assertRaises(ValueError):
                    workflow.review(self.root, "accept", "text", f)
            workflow.review(self.root, "reject", "repair", f)
        self.assertEqual(read(self.root / "status.json")["stage"], "rejected")
        self.assertFalse((self.root / "release.json").exists())

    def test_lights(self):
        cfg = {
            "sun": 0.2,
            "fill": 0.75,
            "sky": 0.9,
            "panels": [
                {
                    "xyz": [0, 0, 1],
                    "xyz_deg": [0, 0, 0],
                    "size_m": [0.1, 0.2],
                    "rgb": [1, 1, 1],
                    "intensity": 100,
                }
            ],
        }
        self.assertEqual(realism.lighting(cfg), cfg)
        for value in (-1, True, float("nan")):
            with self.assertRaises(ValueError):
                realism.lighting(dict(cfg, sun=value))
        cfg["panels"][0]["size_m"][0] = 0
        with self.assertRaises(ValueError):
            realism.lighting(cfg)
