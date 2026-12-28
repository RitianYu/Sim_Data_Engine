import hashlib
import tempfile
import unittest
from pathlib import Path

import numpy as np

from real2sim.inputs.motion import guidance


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "motion.npz"
        self.cfg = dict(T_world_base=np.eye(4), grasp_center_m=0.145, tcp_m=0.155)
        self.points = np.zeros((2, 2, 7))
        self.points[:, :, 3] = 1
        self.points[1, 0, 0] = 0.2
        self.grid = np.array([0, 4, 8])

    def ref(self, t=(0, 1)):
        np.savez(self.path, t=t, eef_base=self.points)
        return dict(
            path=self.path,
            frame="x5_base",
            point="tcp",
            sha256=hashlib.sha256(self.path.read_bytes()).hexdigest(),
        )

    def test_position_interpolation(self):
        ref = self.ref((2, 6))
        path = guidance(ref, self.cfg, self.grid)
        np.testing.assert_allclose(path[:, 0, 0], [-0.01, 0.09, 0.19])
        np.testing.assert_allclose(path[:, 1, 0], -0.01)
        self.path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            guidance(ref, self.cfg, self.grid)

    def test_bad_timestamps_and_rotation(self):
        for t in [(3, 3), (1, 0), (0, np.inf)]:
            with self.assertRaises(ValueError):
                guidance(self.ref(t), self.cfg, self.grid)
        self.points[0, 1, 3] = 0
        with self.assertRaises(ValueError):
            guidance(self.ref(), self.cfg, self.grid)

    def test_no_guessing_frame(self):
        with self.assertRaises(NotImplementedError):
            guidance({**self.ref(), "frame": "camera"}, self.cfg, self.grid)
