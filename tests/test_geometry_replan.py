import tempfile
import unittest
from pathlib import Path

import numpy as np

from real2sim.geometry.contact_series import verify_repeat
from real2sim.geometry.poses import default_seeds, offsets
from real2sim.geometry.replan import equivalent
from real2sim.geometry.review import alignment
from real2sim.motion.io import write


class TestReplanning(unittest.TestCase):
    def setUp(self):
        self.seed = {
            "center_base_m": [0.3, -0.1, 0.02],
            "yaw_rad": np.pi / 2,
            "tilt_rad": 0.0,
        }

    def test_relative_grasp_uses_base_and_mm(self):
        p, axis, angle, tilt = offsets(self.seed, [0, -6, 10, -30, 122, 0, 4])
        np.testing.assert_allclose(p, [290, -96, 14], atol=1e-7)
        np.testing.assert_allclose(axis, [0, 1, 0], atol=1e-7)
        self.assertAlmostEqual(angle, np.pi / 2)
        self.assertAlmostEqual(tilt, -np.pi / 6)
        for change in default_seeds(self.seed):
            self.assertGreater(
                np.linalg.norm(offsets(self.seed, change)[0] - [300, -100, 20]), 1.4
            )

    def test_reject_unmodified_or_out_of_bounds(self):
        for delta in (
            [0, 0, 0, 0, 120, 1],
            [360, 0, 0, 0, 120, 1],
            [6, 0, 0, 0, 120, 2],
            [0, 1, 1, 0, 120, 1, 40],
            [0, float("nan"), 0, 0, 120, 1],
            [0, 7, 2, 0, 30, 0],
            [0.0, 0, 0, 90, 150, 0],
            [1, 2],
        ):
            with self.assertRaises(ValueError):
                offsets(self.seed, delta)

    def test_cross_runtime_roundoff_only(self):
        req = {
            "opening_cm": 7.59999975562,
            "goals": [{"position": [0.003, 0.001, 0.02]}],
        }
        self.assertTrue(equivalent(req, dict(req, opening_cm=7.59999990463)))
        for bad in [
            dict(req, opening_cm=7.5999),
            dict(req, goals=[]),
            dict(req, changed=True),
            dict(req, opening_cm=float("nan")),
        ]:
            self.assertFalse(equivalent(req, bad))

    def test_align_unequal_lengths_without_dropping_or_synthesizing_actions(self):
        for a, b in [((8, 6), (13, 10)), ((12, 10), (11, 6)), ((8, 6), (8, 6))]:
            pairs, close = alignment(a, b)
            self.assertEqual(pairs[close], (a[1], b[1]))
            self.assertEqual(pairs[close - 1], (a[1] - 1, b[1] - 1))
            self.assertEqual(pairs[-4], (a[0], b[0]))
            for j, (n, _) in enumerate((a, b)):
                self.assertEqual(sorted({x[j] for x in pairs}), list(range(n + 4)))
                self.assertEqual(pairs[-1][j], n + 3)
        with self.assertRaises(ValueError):
            alignment((5, 6), (7, 4))

    def test_slip_uses_moving_wrist(self):
        from scipy.spatial.transform import Rotation

        from real2sim.geometry.review import relative_metrics

        r = Rotation.from_euler("z", [[0], [45], [90]], degrees=True)
        q = np.roll(r.as_quat(), 1, axis=1)
        v = np.array([[0.1, 0.0, 0], [0.2, 0, 0], [0.3, 0, 0]])
        data = {
            "t": np.arange(3),
            "xpos": np.stack([v, v + r.apply([0.04, 0, 0])], axis=1),
            "xquat": np.stack([q, q], axis=1),
        }
        self.assertEqual(
            relative_metrics(data, 1, 0, 3), {"relative_mm": 0, "relative_deg": 0}
        )
        data["xquat"][-1, 1] = q[1]
        data["xpos"][-1, 1, 0] += 0.002
        self.assertEqual(
            relative_metrics(data, 1, 0, 3), {"relative_mm": 2, "relative_deg": 45}
        )

    def test_verify_repeat_refuses_self_or_changed_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                verify_repeat(root, root, 4)
            for j in [1, 2]:
                write(root / str(j) / "session.json", {"gpus": [j], "hold_steps": j})
            with self.assertRaisesRegex(ValueError, "session"):
                verify_repeat(root / "1", root / "2", 1)
