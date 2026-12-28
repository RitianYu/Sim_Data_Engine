"""Base coordinates, message isolation, frozen feedback and idempotency."""

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, PngImagePlugin
from scipy.spatial.transform import Rotation

from real2sim.motion import protocol as p
from real2sim.motion.controller import distance, state, target, vector, waypoint
from real2sim.motion.io import read, write
from real2sim.motion.session import observation, probe_actions, probe_reply, submit

CAL = {
    "R_link6_gripper": [[0, 0, -1], [1, 0, 0], [0, -1, 0]],
    "T_base_arm_mount": [np.eye(4)] * 2,
    "tcp_m": 0.155,
}


def zero():
    return next(probe_actions())


class Protocol(unittest.TestCase):
    def test_measurements(self):
        t = np.eye(4)
        t[:3, 3] = [0.12346, -0.1614, 0.2456]
        q = np.zeros((2, 8))
        q[0, 6:] = 0.038
        a = state([t, t], q, CAL)
        self.assertEqual(a["left_arm"]["x"], 12.3)
        self.assertEqual(a["left_gripper"]["width"], 7.6)
        for _ in range(2):
            d = target(t, [1, -1, 0, 0, 0, 0], CAL)
            np.testing.assert_allclose(d[:3, 3], [0.13346, -0.1714, 0.2456])
            t[:3, :3] = Rotation.from_euler("xyz", [0.2, 0.4, -0.1]).as_matrix()

    def test_rotation_and_wrap(self):
        t = np.eye(4)
        t[:3, :3] = (
            Rotation.from_euler("xyz", [0.3, -0.4, 3.11]).as_matrix()
            @ np.array(CAL["R_link6_gripper"]).T
        )
        end = target(t, [0, 0, 0, 0, 0, 0.12], CAL)
        self.assertAlmostEqual(distance(t, waypoint(t, end, 0.5))[1], 0.06)
        for pitch in (-np.pi / 2, np.pi / 2):
            t[:3, :3] = (
                Rotation.from_euler("xyz", [0.3, pitch, 1.0]).as_matrix()
                @ np.array(CAL["R_link6_gripper"]).T
            )
            self.assertAlmostEqual(vector(t, CAL)[3], 0.0)
            np.testing.assert_allclose(target(t, np.zeros(6), CAL), t, atol=1e-7)

    def test_reject(self):
        for x in (False, "3", None, float("nan"), float("inf")):
            a = zero()
            a["left_arm"]["x"] = x
            with self.assertRaises(ValueError):
                p.quantities(a)
        bad = zero()
        bad["depth"] = 1
        with self.assertRaises(ValueError):
            p.quantities(bad)
        reply = probe_reply(0, zero())
        for s in (
            reply + reply,
            reply.replace("hold", "query_depth"),
            reply.replace('"phase":', '"phase":"x","phase":'),
            reply + "noise",
            reply.replace("left_arm", "left_gripper"),
        ):
            with self.assertRaises(ValueError):
                p.parse_reply(s)

    def test_no_leaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)

            def build(hidden, s):
                write(d / "obs.json", dict(state=s, **hidden))
                write(d / "calibration.json", hidden)
                for c in p.CAMERAS:
                    info = PngImagePlugin.PngInfo()
                    info.add_text("metadata", json.dumps(hidden))
                    Image.new("RGB", (640, 480), (130, 120, 10)).save(
                        d / f"cam_{c}.png", pnginfo=info
                    )
                return p.messages("apple_transfer", [observation(d)], [])

            a = build(dict(depth=3, K=1, T_base_camera=9, score=1, pose=1), zero())
            b = build(dict(depth=8, K=5, T_base_camera=5, score=0, pose=2), zero())
            self.assertEqual(a, b)
            s = zero()
            s["right_arm"]["x"] = 12
            self.assertNotEqual(b, build({}, s))
            blocks = a[-1]["content"]
            self.assertEqual(
                [k["text"] for k in blocks[1::2]],
                ["[head]", "[left_wrist]", "[right_wrist]"],
            )

    def test_history(self):
        self.assertEqual(p.retained(8), {0, *range(2, 9)})
        self.assertEqual(p.retained(16), {0, *range(10, 17)})
        self.assertEqual(p.retained(33), {0, *range(26, 34)})
        from unittest.mock import patch

        actions = [p.parse_reply(probe_reply(i, zero())) for i in range(17)]
        with patch.object(p, "image_block", return_value={"type": "image_url"}):
            msgs = p.messages("apple_transfer", [(zero(), [b""] * 3)] * 18, actions)
        self.assertEqual(len(msgs), 36)
        self.assertEqual(
            [i for i, m in enumerate(msgs[1::2]) if type(m["content"]) == list],
            sorted(p.retained(17)),
        )
        for i, m in enumerate(msgs[2::2]):
            self.assertEqual(m["reasoning_content"], actions[i]["decision_summary"])
            self.assertEqual(m["content"], p.action_text(zero()))
            self.assertNotIn("Execution unverified", str(m))

    def test_stale_or_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = Path(tmp)
            write(r / "cursor.json", dict(turn=0, status="waiting"))
            text = probe_reply(0, zero())
            with self.assertRaises(ValueError):
                submit(r, 1, text)
            with self.assertRaises(ValueError):
                submit(r, 0, "{}")
            self.assertEqual(submit(r, 0, text), "received")
            self.assertEqual(submit(r, 0, text), "already_received")
            with self.assertRaises(ValueError):
                submit(r, 0, probe_reply(1, zero()))
            self.assertEqual(read(r / "turns/0000/submission.json")["text"], text)

    def test_two_stand_heights(self):
        from real2sim.measure import mat
        from real2sim.motion.controller import Solver
        from real2sim.robots.kinematics import forward

        mounts = np.stack([np.eye(4), np.eye(4)])
        mounts[:, 1, 3] = [0.3, -0.3]
        q = np.tile(np.array([0.12, 2.06, 2.13, -1.64, 0, 0.12, 0.038, 0.038]), 2)
        _, tools = forward(q[None, :], mounts)
        result = []
        for height in (0.67, 0.84):
            W = mat(
                np.array([0.0, -0.45, height]), np.array([2**-0.5, 0.0, 0.0, 2**-0.5])
            )
            cal = dict(CAL, T_world_base=W, T_base_arm_mount=mounts)
            base = np.linalg.inv(W) @ (W @ tools[0])
            result.append(state(base, q.reshape(2, 8), cal))
            solver = Solver(cal)
            for j in range(2):
                goal = target(base[j], [0.7, -0.4, 0.3, 0.01, 0.02, -0.03], cal)
                start = q.reshape(2, 8)[j, :6]
                new = solver.solve(j, start, goal)
                self.assertIsNotNone(new)
                q1 = q.copy().reshape(2, 8)
                q1[j, :6] = new
                _, actual = forward(q1.reshape(1, 16), mounts)
                self.assertLess(max(distance(actual[0, j], goal)), 1e-5)
        self.assertEqual(result[0], result[1])

    def test_wait_timeout_and_abort(self):
        from real2sim.motion.io import wait

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(TimeoutError):
                wait(root / "missing.json", root, 0)
            write(root / "abort.json", dict(status="error"))
            with self.assertRaises(RuntimeError):
                wait(root / "missing.json", root, 1)

    def test_illegal_motion(self):
        for value in (10001, -10001):
            action = zero()
            action["right_arm"]["y"] = value
            with self.assertRaises(ValueError):
                p.parse_reply(probe_reply(0, action))
