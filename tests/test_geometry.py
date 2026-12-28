import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from real2sim.geometry.common import grade
from real2sim.geometry.metrics import options, stats
from real2sim.geometry.report import load, publish, validate
from real2sim.motion.io import write


def sample():
    item = {
        "geometry": "mock",
        "eligible": True,
        "panel": "main",
        "defects": [],
        "base": {"status": "near"},
        "endpoint": {
            "count": 2,
            "valid": 2,
            "best_mm": 0.4,
            "worst_mm": 2,
            "grade": "C",
        },
        "nominal": {
            "count": 0,
            "valid": 0,
            "best_mm": None,
            "worst_mm": None,
            "grade": "U",
        },
        "regions": [
            {"source": "left", "grade": "C", "error_mm": 2, "pads_mm": [2, 1.5]},
            {"source": "right", "grade": "A", "error_mm": 0.4, "pads_mm": [-0.4, 0.3]},
        ],
    }
    return {
        "id": "S001",
        "inputs": {},
        "source": "/fixture",
        "expected": {"foo": True},
        "objects": {"foo": item},
        "rig": {
            arm + "_link" + k: {"same_source": True}
            for arm in ("left", "right")
            for k in ("7", "8")
        },
        "pairs": [],
        "defects": [],
        "panels": {"main": {"p95_mm": 1.0, "missing": 1, "exposed": 20}},
        "support_parts": 1,
        "structure": {},
    }


class GeometryReview(unittest.TestCase):
    def test_grade_limits(self):
        self.assertEqual(
            [grade(d) for d in [0, 0.5, 0.5001, 1, 1.0001, 3, 3.0001, None]],
            list("AABBCCDU"),
        )
        for value in [-1, float("nan"), float("inf")]:
            with self.assertRaises(ValueError):
                grade(value)

    def test_risk_and_alternate_arm(self):
        s = sample()
        self.assertEqual(options(s["objects"]["foo"]), ["right"])
        result = stats([s])
        for k in [
            "flagged_objects",
            "primary_objects",
            "primary_scenes",
            "shortlist_arms",
            "conservative_scenes",
            "gap_scenes",
        ]:
            self.assertEqual(result[k], 1, k)
        s["objects"]["foo"]["regions"][0]["pads_mm"] = [2, -2]
        s["panels"]["main"]["missing"] = 2
        self.assertEqual(stats([s])["kind"], {"mixed": 1})
        self.assertEqual(stats([s])["conservative_scenes"], 0)
        self.assertEqual(stats([s])["shortlist"], 1)
        s["objects"]["foo"]["defects"].append({"reason": "bad mesh"})
        self.assertEqual(stats([s])["primary_objects"], 1)
        self.assertEqual(stats([s])["empty"], ["S001"])

    def test_missing_is_not_pass(self):
        s = sample()
        o = s["objects"]["foo"]
        o.update(regions=[], endpoint=o["nominal"], eligible=False)
        self.assertEqual(stats([s])["primary_objects"], 0)
        self.assertEqual(options(o), [])
        o["base"]["status"] = "unresolved"
        self.assertEqual(stats([s])["primary_objects"], 1)

    @patch("real2sim.geometry.report.source_state", return_value={})
    def test_reject_corrupt_records(self, state):
        s = sample()
        entry = {k: s[k] for k in ("id", "expected", "source")}
        validate(s, entry)
        s["objects"]["foo"]["regions"][0]["pads_mm"][0] = 1
        with self.assertRaisesRegex(ValueError, "finger"):
            validate(s, entry)
        state.return_value = {"a.usdc": [0, 0]}
        with self.assertRaisesRegex(ValueError, "stale"):
            validate(s, entry)

    def test_no_output_in_assets_or_scan(self):
        with tempfile.TemporaryDirectory() as root:
            a = Path(root) / "assets"
            src = Path(root) / "audit"
            with patch.dict(
                os.environ, REAL2SIM_ASSETS=str(a), R2S_LIBRARY=str(a / "library")
            ):
                for dest in (a / "wrong", src / "wrong"):
                    with self.assertRaises(ValueError):
                        publish(src, dest)
                    self.assertFalse(dest.exists())
            write(src / "scan.json", {"schema": 1, "scenes": ["S001"]})
            write(src / "status.json", {"complete": False, "failures": ["S001"]})
            with self.assertRaisesRegex(ValueError, "incomplete"):
                load(src)
            write(src / "status.json", {"complete": True, "failures": []})
            with self.assertRaisesRegex(ValueError, "incomplete"):
                load(src)
