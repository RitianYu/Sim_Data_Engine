import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from real2sim.geometry.fit import circular_fit, fit, flat_base
from real2sim.geometry.trial import evidence, output_dir
from real2sim.motion.io import write


class TestSkinFit(unittest.TestCase):
    def test_offset_circle(self):
        theta = np.arange(96) * np.pi / 48
        pts = 13 * np.stack([np.cos(theta), np.sin(theta)], axis=1) + [2, -3]
        model, error = circular_fit(pts)
        np.testing.assert_allclose(model, [2, -3, 13])
        self.assertLess(error, 1e-6)

    def test_variable_span_and_flat_contact(self):
        class Shell:
            lo = np.array([-32, -32, -20])
            hi = np.array([32, 32, 20])

            def cast(self, starts, dirs):
                return np.linalg.norm(starts[:, :2], axis=1) - np.where(
                    starts[:, 2] < 0, 32.0, 10.0
                )

        parts, meta = fit(Shell())
        self.assertEqual(len(parts), 2)
        self.assertEqual(meta["top_omitted_mm"], 0)
        self.assertAlmostEqual(parts[0]["size_m"][0], 0.032)
        self.assertAlmostEqual(parts[1]["size_m"][0], 0.010)
        revised = flat_base(parts)
        self.assertEqual(len(revised), 3)
        self.assertEqual(revised[0]["shape"], "box")
        self.assertAlmostEqual(
            revised[0]["pos_m"][2] - revised[0]["size_m"][-1], -0.020
        )
        self.assertAlmostEqual(
            revised[1]["pos_m"][2] - revised[1]["size_m"][-1],
            revised[0]["pos_m"][2] + revised[0]["size_m"][-1],
        )
        self.assertEqual(parts[0]["shape"], "cylinder")

    def test_no_interpolation_through_gap(self):
        class Shell:
            lo = np.array([-10, -10, 0])
            hi = np.array([10, 10, 40])

            def cast(self, starts, dirs):
                return np.where(
                    abs(starts[:, 2] - 20) < 3,
                    np.nan,
                    np.linalg.norm(starts[:, :2], axis=1) - 10.0,
                )

        with self.assertRaisesRegex(ValueError, "disconnected"):
            fit(Shell())

    def test_denies_stale_or_unreproduced_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            write(
                path / "run/session.json",
                {
                    "planner": "curobo",
                    "operation": {"kind": "pick"},
                    "settle_steps": 250,
                },
            )
            write(path / "replay/task_report.json", {"reproduced": False, "turns": 1})
            with self.assertRaises(ValueError):
                evidence(path)
            write(path / "replay/task_report.json", {"reproduced": True, "turns": 1})
            for f in [
                "run/turns/0000/command.json",
                "run/turns/0000/decision.json",
                "replay/turns/0000/command.json",
            ]:
                write(path / f, {"action": {"x": 1}})
            self.assertEqual(evidence(path)[1], [{"x": 1}])
            write(path / "replay/turns/0000/command.json", {"action": {"x": 2}})
            with self.assertRaisesRegex(ValueError, "mismatch"):
                evidence(path)

    def test_writes_only_to_new_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(
                "os.environ",
                R2S_LIBRARY=str(root / "library"),
                REAL2SIM_ASSETS=str(root / "assets"),
            ):
                for k in ["assets", "library", "input"]:
                    with self.assertRaises(ValueError):
                        output_dir(root / k / "child", root / "input")
                output_dir(root / "out", root / "input")
                with self.assertRaises(FileExistsError):
                    output_dir(root / "out")
