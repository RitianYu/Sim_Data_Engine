import unittest
import numpy as np
from real2sim.robots.dojo import Decoder, parse, KEYS


class Controls(unittest.TestCase):
    def setUp(self):
        self.q = np.zeros((2, 8), dtype="f")
        self.q[:, 6:] = 0.038
        self.action = dict(zip(KEYS, [[0.09] * 6, [0.5], [-0.09] * 6, [1.0]]))

    def test_10_steps(self):
        seq = np.array(list(Decoder().expand(self.action, lambda: self.q)))
        self.assertEqual(seq.shape, (10, 2, 8))
        self.assertTrue(
            np.allclose(
                seq[:, 0, 0],
                [0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.09],
            )
        )
        self.assertTrue(np.allclose(seq[:, 1, 1], -seq[:, 0, 0]))
        self.assertTrue(np.array_equal(seq[:, :, 6], seq[:, :, 7]))
        self.assertAlmostEqual(seq[-1, 0, 6], 0.038 - 0.0108, places=7)
        self.assertAlmostEqual(seq[-1, 1, 6], 0.044, places=7)

    def test_float_and_history(self):
        d = Decoder()
        self.action[KEYS[1]] = [(0.038 + 0.01) / 0.054]
        sub = list(d.expand(self.action, lambda: self.q))
        self.assertEqual(sub[3][0, 6], np.float32(0.038))
        self.q[:, 6:] = 0.033
        self.action[KEYS[1]] = [0.0]
        self.assertAlmostEqual(
            next(d.expand(self.action, lambda: self.q))[0, 6],
            (8 * 0.038 - 0.01) / 9,
            places=7,
        )

    def test_bad_action(self):
        for a in (
            {},
            dict(self.action, left_arm_joint_state=[0]),
            dict(self.action, left_ee_joint_state=[np.inf]),
            dict(self.action, right_ee_joint_state=[True]),
            dict(self.action, left_ee_pose=[0] * 7),
        ):
            with self.assertRaises(ValueError):
                parse(a)
