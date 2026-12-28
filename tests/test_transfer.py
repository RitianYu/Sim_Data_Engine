import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from real2sim.motion.io import turn, write
from real2sim.motion.protocol import parse_reply
from real2sim.motion.replay import errors
from real2sim.motion.session import probe_actions, probe_reply, submit
from real2sim.motion.teacher import encode_answer, public
from real2sim.tasks.lounge.transfer import score


class Transfer(unittest.TestCase):
    def setUp(self):
        n = 240
        self.names = ["apple", "pear", "fruit_bowl", "empty_bowl"]
        self.cavities = {
            k: dict(radius_m=0.08, height_m=0.09, floor_m=0.002) for k in self.names[2:]
        }
        self.shape = [dict(shape="sphere", size_m=[0.03], pos_m=[0, 0, 0])]
        self.frames = dict(
            xpos=np.zeros((n, 4, 3)),
            xquat=np.zeros((n, 4, 4)),
            T_base_eef=np.tile(np.eye(4), (n, 2, 1, 1)),
            t=np.arange(n) / 250,
            qpos=np.zeros((n, 16)),
            ctrl=np.zeros((n, 16)),
        )
        self.frames["xquat"][:, :, 0] = 1
        x = self.frames["xpos"]
        x[:, :2, 2] = 0.04
        x[:, 1, 1] = 0.05
        x[:, 3, 0] = 0.3
        x[10:20, 0, 2] = np.linspace(0.04, 0.16, 10)
        x[20:60, 0, 2] = 0.16
        x[60:70, 0, 2] = np.linspace(0.16, 0.04, 10)
        x[25:60, 0, 0] = np.linspace(0, 0.3, 35)
        x[60:, 0, 0] = 0.3
        self.hits = [[1500 + i, "pear", "fruit_bowl", 1] for i in range(n)]
        self.hits += [[1500 + i, "apple", "fruit_bowl", 1] for i in range(10)]
        self.hits += [[1500 + i, "apple", "empty_bowl", 1] for i in range(70, n)]
        self.hits += [
            [1500 + i, k, "apple", 1]
            for i in range(5, 60)
            for k in ("left_link7", "left_link8")
        ]

    def get(self):
        return score(self.frames, self.hits, self.names, self.cavities, self.shape)

    def test_continuous_carry(self):
        r = self.get()
        self.assertTrue(all(r["gates"].values()))
        self.assertEqual(r["steps"]["release"], 1560)
        self.assertEqual(r["arm"], "left")

    def test_rolled_without_pinch(self):
        self.hits = [e for e in self.hits if "left_link8" not in e]
        self.assertFalse(self.get()["gates"]["pinch"])
        self.assertFalse(self.get()["gates"]["stable"])

    def test_dropped_before_carry(self):
        self.hits = [e for e in self.hits if "left_link8" not in e or e[0] < 1524]
        self.assertTrue(self.get()["gates"]["lift"])
        self.assertFalse(self.get()["gates"]["carry"])

    def test_hovers(self):
        self.hits = [e for e in self.hits if "empty_bowl" not in e]
        self.assertFalse(self.get()["gates"]["stable"])

    def test_rolls_out(self):
        self.frames["xpos"][-1, 0, 0] += 0.1
        self.assertFalse(self.get()["gates"]["inside_target"])

    def test_bowl_moves(self):
        self.frames["xpos"][-1, 3, 0] += 0.1
        self.assertFalse(self.get()["gates"]["stable"])

    def test_disturbed_pear_or_arm(self):
        self.frames["xpos"][-30, 1, 1] = 0.3
        self.frames["T_base_eef"][-1, 1, 1, 3] = 0.1
        r = self.get()["gates"]
        self.assertFalse(r["pear"])
        self.assertFalse(r["home"])

    def test_visibly_in_bowl_but_unsettled(self):
        self.frames["xpos"][-1, 0, 1] = 0.0001
        self.assertTrue(self.get()["gates"]["inside_target"])
        self.assertFalse(self.get()["gates"]["stable"])

    def test_replay_quaternion_sign(self):
        other = self.frames.copy()
        other["xquat"] = -self.frames["xquat"]
        other["qpos"] = self.frames["qpos"] + 0.03
        r = errors(self.frames, other)
        self.assertEqual(r["body_rad"], 0)
        self.assertAlmostEqual(r["joint"], 0.03)


class Transport(unittest.TestCase):
    def test_action_indivisible(self):
        reply = parse_reply(probe_reply(0, next(probe_actions())))
        reply["action"]["left_arm"]["x"] = 0.1
        i, answer = encode_answer(dict(turn=3, reply=reply))
        self.assertEqual(i, 3)
        self.assertEqual(parse_reply(answer), reply)
        with self.assertRaises(ValueError):
            encode_answer(dict(turn=3, reply=reply, scene="unknown"))
        with self.assertRaises(ValueError):
            encode_answer(dict(turn=3, reply=dict(reply, phase="query_depth")))

    def test_no_privileged_state_or_manual_override(self):
        with TemporaryDirectory() as t:
            root = Path(t)
            write(root / "session.json", dict(mode="teacher"))
            write(root / "cursor.json", dict(turn=1, status="waiting"))
            d = turn(root, 1)
            write(d / "internal.json", dict(reward=True))
            write(d / "request.json", ["first", "last"])
            self.assertEqual(public(root), dict(turn=1, messages=["first", "last"]))
            self.assertEqual(public(root, 0), dict(turn=1, messages=["last"]))
            with self.assertRaises(ValueError):
                submit(root, 1, None)
            write(root / "cursor.json", dict(turn=2, status="finishing"))
            self.assertEqual(public(root), {"end": True})


class Hold(unittest.TestCase):
    def test_only_zero_extends(self):
        from unittest.mock import Mock, patch

        from real2sim.motion.controller import Control

        plant = Mock()
        plant.tools.return_value = np.tile(np.eye(4), (2, 1, 1))
        plant.q.return_value = np.zeros((2, 8))
        with patch("real2sim.motion.controller.Solver") as solver:
            solver.return_value.solve.return_value = np.zeros(6)
            c = Control({}, plant.q())
            cmd = next(probe_actions())
            self.assertEqual(len(c.execute(cmd, plant)["controls"]), 1)
            self.assertEqual(len(c.execute(cmd, plant, hold_ticks=25)["controls"]), 25)
            cmd["left_gripper"]["width"] = -1
            self.assertLess(len(c.execute(cmd, plant, hold_ticks=25)["controls"]), 25)
            with self.assertRaises(ValueError):
                c.execute(cmd, plant, hold_ticks=101)
