"""Check the measured diversity gates without touching Kit."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from real2sim.motion.batch import attempt, validate
from real2sim.motion.diversity import (
    choose,
    compare_start,
    lateral_mm,
    resample,
    spacing,
)
from real2sim.motion.io import read
from real2sim.motion.planners import check_source, select
from real2sim.grasp.paths import VARIANTS, bend, recipe


def fake(angle, mm, carry=None):
    def segment(y):
        return resample(np.array([[0, y, 0], [5, y, 0], [10, y, 0]]))

    return {
        "yaw_deg": angle,
        "approach": segment(mm),
        "carry": segment(mm if carry is None else carry),
    }


class Diversity(unittest.TestCase):
    def test_proposals(self):
        a, b = np.array([2.0, 1.0]), np.array([6.0, 1.0])
        np.testing.assert_allclose(bend(a, b, 0.07), [4, 1.07])
        with self.assertRaises(ValueError):
            bend(a, a, 0.1)
        self.assertEqual(len({recipe(i)["yaw_deg"] for i in range(VARIANTS)}), VARIANTS)
        self.assertEqual(recipe(0)["yaw_deg"], 0)
        for i in (-1, VARIANTS, 1.2, True):
            with self.assertRaises(ValueError):
                recipe(i)

    def test_signed_distance(self):
        p = np.array([[0, 0, 0], [2, -3, 7], [3, 2, 4], [5, 0, 20]])
        self.assertEqual(lateral_mm(p), -3)
        self.assertEqual(lateral_mm(p[::-1]), 3)
        with self.assertRaises(ValueError):
            lateral_mm(p[[0, 0]])

    def test_arc(self):
        a = fake(-10, 0)
        b = fake(170, 0)
        b["approach"] = resample(
            np.array([[0, 0, 0], [1, 0, 0], [1, 0, 0], [9, 0, 0], [10, 0, 0]])
        )
        metric = spacing(a, b)
        self.assertEqual(metric["grasp_deg"], 0)
        self.assertAlmostEqual(metric["approach_mm"], 0)
        self.assertFalse(metric["distinct"])
        with self.assertRaises(ValueError):
            resample(np.zeros((4, 3)))

    def test_both_legs_and_angle(self):
        a = fake(0, 0)
        for b in [fake(4.99, 11), fake(6, 9, 12), fake(10, 12, 9)]:
            self.assertFalse(spacing(a, b)["distinct"])
        self.assertTrue(spacing(a, fake(5, 10))["distinct"])
        self.assertAlmostEqual(spacing(fake(89, 0), fake(-89, 1))["grasp_deg"], 2)

    def test_best_subset(self):
        # Candidate zero overlaps both endpoints. A greedy filter would return one.
        rows = {0: fake(0, 0), 1: fake(12, 8), 2: fake(-12, -8)}
        picks, pairs = choose(rows, 3)
        self.assertEqual(picks, [1, 2])
        self.assertEqual(len(pairs), 3)
        self.assertEqual(choose({}, 2), ([], []))
        with self.assertRaises(ValueError):
            choose(rows, 0)

    def test_guard(self):
        validate([0, 1], [2, 3])
        for v, g in [
            ([0, 0], [1, 2]),
            ([0], [2, 2]),
            ([2], [4]),
            ([1], [-1, 1]),
            ([], [0, 1]),
        ]:
            with self.assertRaises(ValueError):
                validate(v, g)
        s = {"qpos": np.array([0.0])}
        self.assertEqual(compare_start(s, s), {"qpos": 0})
        with self.assertRaises(ValueError):
            compare_start(s, {"qpos": np.array([1e-4])})
        with self.assertRaises(ValueError):
            compare_start(s, {"qpos": np.array([np.nan])})
        cfg = dict(select("curobo", False, None), variant=1, recipe=recipe(1))
        self.assertEqual(check_source(cfg), "curobo")
        for c in (
            dict(cfg, variant=2),
            dict(select("gpt", False, 17666), variant=1, recipe=recipe(1)),
        ):
            with self.assertRaises(ValueError):
                check_source(c)

    def test_preserve_worker_error(self):
        with (
            TemporaryDirectory() as base,
            patch(
                "real2sim.motion.batch.subprocess.run",
                side_effect=OSError("test failure"),
            ),
        ):
            root = Path(base)
            record = attempt(root, root, 0, [0, 1], 21)
            self.assertEqual(read(root / "v00/status.json"), record)
            self.assertFalse(record["verified"])
            self.assertIn("error", record)
            with self.assertRaises(FileExistsError):
                attempt(root, root, 0, [0, 1], 21)
