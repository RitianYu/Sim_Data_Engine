import unittest
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.labels.export import episode_key
from real2sim.motion.expert import command, compact_delta, knots
from real2sim.motion.protocol import task_text


class PickMacros(unittest.TestCase):
    def test_chord_and_geodesic(self):
        x = np.tile(np.eye(4), (101, 1, 1))
        self.assertEqual(knots(x), [])
        x[:, 0, 3] = np.linspace(0, 0.06, len(x))
        self.assertEqual(knots(x), [100])
        x[50, 1, 3] = 0.009
        self.assertIn(50, knots(x))
        x[50, 1, 3] = 0
        x[50, :3, :3] = Rotation.from_euler("z", 0.16).as_matrix()
        self.assertIn(50, knots(x))
        x[50, :3, :3] = np.eye(3)
        x[:, 0, 3] *= 4
        cuts = knots(x)
        self.assertGreaterEqual(len(cuts), 3)
        self.assertLessEqual(np.diff(x[[0] + cuts, 0, 3]).max(), 0.08)

    def test_smallest_euler_branch(self):
        for a, b in [
            ([0.0, 0.0, 3.13], [0.0, 0.0, -3.13]),
            ([0.0, 1.56, 0.0], [np.pi, 1.56, np.pi]),
        ]:
            d = compact_delta(np.array(a), np.array(b))
            self.assertLess(np.linalg.norm(d), 0.03)
            np.testing.assert_allclose(
                Rotation.from_euler("xyz", a + d).as_matrix(),
                Rotation.from_euler("xyz", b).as_matrix(),
                atol=1e-7,
            )

    def test_width_is_delta_from_observation(self):
        for side in ("left", "right"):
            for width, target in ((1, 1.2), (-1, -7.6)):
                a = command([dict(width=width)], 0, None, {}, arm=side, opening_cm=7.6)[
                    "action"
                ]
                self.assertEqual(a[side + "_gripper"]["width"], target)
                self.assertEqual(
                    sum(abs(v) for c in a.values() for v in c.values()), abs(target)
                )

    def test_control_splice_and_replay_window(self):
        from tempfile import TemporaryDirectory
        from real2sim.tasks.trace import trace

        with TemporaryDirectory() as t:
            root = Path(t)
            (root / "session.json").write_text('{"hold_steps": 5}')
            for sub, first, n in [("turns/0000", 1500, 3), ("postroll", 1502, 6)]:
                d = root / sub
                d.mkdir(parents=True)
                a = {
                    k: np.zeros((n, 1))
                    for k in ("xpos", "xquat", "T_base_eef", "qpos", "ctrl")
                }
                a["t"] = (first + np.arange(n)) / 250
                np.savez(d / "states.npz", **a)
                (d / "contacts.json").write_text("[]")
            self.assertEqual(len(trace(root, 1, postroll_steps=2)[0]["t"]), 5)
            a["ctrl"][:] = 1
            np.savez(d / "states.npz", **a)
            with self.assertRaisesRegex(ValueError, "postroll control splice"):
                trace(root, 1, postroll_steps=2)

    def test_explicit_pick_hold(self):
        from real2sim.grasp.planning import operation
        from real2sim.motion.diversity import objective

        op = dict(kind="pick", target="item", object_name="leftmost red jar", arm="right")
        cfg = dict(operation=op)
        self.assertTrue(task_text(cfg).endswith("hold it clear of its support."))
        op["hold_seconds"] = 0.5
        self.assertEqual(objective(op)["hold_seconds"], 0.5)
        self.assertEqual(
            task_text(cfg),
            "Pick up the leftmost red jar with the right arm and hold it steady "
            "in the air for 0.5 seconds.",
        )
        with self.assertRaisesRegex(ValueError, "unsupported pick hold duration"):
            operation(Path("."), dict(op, hold_seconds=2))

    def test_scene_and_arm_are_distinct(self):
        root = Path("batch/v00/run")
        ids = set()
        for scene in ("scene1", "scene2"):
            for side in ("left", "right"):
                op = dict(
                    kind="pick", arm=side, target="item", object_name="green lime"
                )
                cfg = dict(task="pick", scene=scene, operation=op)
                ids.add(episode_key(root, cfg))
                self.assertIn(side, task_text(cfg))
                self.assertIn("green lime", task_text(cfg))
        self.assertEqual(len(ids), 4)
