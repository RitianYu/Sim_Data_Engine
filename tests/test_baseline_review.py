"""Independent base qualification, separate from the static scene receipt."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from real2sim.assets.factory import checksum
from real2sim.engine import REPO, read, write
from real2sim.harness import historical, realism, workflow


def old_form(p):
    req = read(p / "request.json")
    return {
        "views": {
            v: {"sha256": checksum(p / "preview" / (v + ".png"))}
            for v in realism.review_views(p)
        },
        "blockers": [],
        "baseline": {key: {} for key in realism.subjects(p, req)},
    }


class BaselineReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        p = self.p = Path(temp.name)
        self.req = read(REPO / "examples/studio.json")
        self.req["art"] = {
            "artist": "maker",
            "references": [{"role": "photo"}, {"role": "concept"}, {"role": "photo"}],
        }
        write(p / "request.json", self.req)
        self.support = {
            "panels": [
                {
                    "id": "desk",
                    "polygon": [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]],
                    "z": 0.8,
                    "thickness": 0.03,
                }
            ],
            "inspection_poses": {"near": [0] * 12},
            "rig": {"height_m": 0.7},
        }
        write(p / "support.json", self.support)
        for i, name in enumerate(realism.review_views(p)):
            file = p / "preview" / (name + ".png")
            file.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (10, 10), (i, 0, 0)).save(file)
        self.form = old_form(p)
        self.form.update(
            reviewer="other",
            limitations="fixture",
            scores=dict.fromkeys(historical.WEIGHTS, 8.5),
        )
        for name, item in self.form["views"].items():
            item["finding"] = name + " checked"
        for name, row in self.form["baseline"].items():
            camera = name if name in realism.VIEWS[3:] else "cam_left_wrist"
            row.update(
                photo=1 if name == "cam_head" else 3,
                comparison=name + " difference",
                score=8,
                view="cam_head" if name == "cam_head" else "inspection/near/" + camera,
            )

    def assess(self, report):
        quality = historical.critique(self.p, report)
        return historical.baseline(self.p, report, quality["points"])

    def test_shared_and_stacked_supports(self):
        self.assertEqual(self.assess(self.form), {"passed": True, "reasons": []})
        self.assertEqual(len(self.form["baseline"]), 7)
        upper = dict(self.support["panels"][0], id="upper", z=1.05)
        self.support["panels"].append(upper)
        write(self.p / "support.json", self.support)
        for key, layer in (("block", "desk"), ("bin_tray", "upper")):
            self.req["objects"][key]["panel"] = layer
        write(self.p / "request.json", self.req)
        self.assertIn("support/upper", old_form(self.p)["baseline"])
        with self.assertRaisesRegex(ValueError, "every subject"):
            self.assess(self.form)

    def test_no_missing_or_mislabelled_evidence(self):
        for key, change in (
            ("object/block", None),
            ("support/desk", {"view": "room"}),
            ("object/block", {"photo": 2}),
            ("lighting", {"photo": True}),
            ("object/block", {"photo": 4}),
            ("cam_left_wrist", {"view": "inspection/near/cam_right_wrist"}),
            ("object/block", {"score": float("nan")}),
            ("lighting", {"comparison": " "}),
        ):
            with self.subTest(key=key, change=change):
                f = copy.deepcopy(self.form)
                if change is None:
                    del f["baseline"][key]
                else:
                    f["baseline"][key].update(change)
                with self.assertRaises(ValueError):
                    self.assess(f)
        with self.assertRaisesRegex(ValueError, "Independent"):
            self.assess(dict(self.form, reviewer=" MAKER "))

    def test_no_averaging_away_defects(self):
        for key, change in (
            ("lighting", {"score": 7.9}),
            ("cam_right_wrist", {"score": None}),
            ("object/block", {"view": "cam_head"}),
            ("support/desk", {"view": "cam_left_wrist"}),
        ):
            f = copy.deepcopy(self.form)
            f["baseline"][key].update(change)
            self.assertFalse(self.assess(f)["passed"])
        for scores in (
            dict.fromkeys(historical.WEIGHTS, 8),
            dict(dict.fromkeys(historical.WEIGHTS, 10), materials=7),
        ):
            self.assertFalse(self.assess(dict(self.form, scores=scores))["passed"])
        self.assertFalse(self.assess(dict(self.form, blockers=["floating"]))["passed"])
        self.form["baseline"]["cam_head"]["photo"] = 3
        self.assertFalse(self.assess(self.form)["passed"])

    def test_signed_scene_and_strict_verification(self):
        p = self.p
        row = {"peak_mm": 0.2, "pixels": {}, "min_support": 1, "ik": {"side": "left"}}
        with patch.object(workflow, "confirm", return_value=row):
            (p / "scene").mkdir()
            write(p / "checks.json", {})
            for complete in (False, True):
                write(p / "status.json", {"stage": "review_required"})
                (p / "scene/candidate.usdc").write_bytes(b"test")
                report = copy.deepcopy(self.form)
                if not complete:
                    report.pop("baseline")
                write(p / "form.json", report)
                with self.assertRaisesRegex(ValueError, "current visual standard"):
                    workflow.review(p, "accept", "no resubmission", p / "form.json")
                write(
                    p / "review.json",
                    {
                        "decision": "accept",
                        "quality": historical.critique(p, report),
                        "critique": report,
                    },
                )
                write(p / "status.json", {"stage": "scene"})
                write(
                    p / "release.json",
                    {
                        "through": "scene",
                        "files": workflow.digest(p, ["checks.json", "review.json"]),
                        "peak_mm": row["peak_mm"],
                    },
                )
                result = workflow.verify(p)
                self.assertEqual(result["baseline"]["passed"], complete)
                if not complete:
                    with self.assertRaisesRegex(
                        ValueError, "Missing per-subject review"
                    ):
                        workflow.verify(p, require_baseline=True)
                else:
                    self.assertEqual(result, workflow.verify(p, require_baseline=True))
            write(p / "review.json", dict(read(p / "review.json"), note="edit"))
            with self.assertRaisesRegex(ValueError, "receipt changed"):
                workflow.verify(p, require_baseline=True)
