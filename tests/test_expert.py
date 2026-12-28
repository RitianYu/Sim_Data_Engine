"""Counterfactual tests for the expert boundary, with no simulator or GPU."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

from real2sim.motion.annotation import prefix
from real2sim.motion.expert import command, knots
from real2sim.motion.io import turn, write
from real2sim.motion.planners import check_source, select
from real2sim.motion.protocol import CAMERAS, PARTS


class ExpertTest(unittest.TestCase):
    def test_selector(self):
        self.assertEqual(check_source(select("gpt", False, 19432)), "gpt")
        self.assertEqual(check_source(select("curobo", False, None)), "curobo")
        for args in [
            ("gpt", False, None),
            ("curobo", False, 19432),
            ("curobo", True, None),
            ("auto", False, None),
        ]:
            with self.assertRaises(ValueError):
                select(*args)

    def test_mixed_records(self):
        cfg = select("curobo", False, None)
        for field, value in [
            ("planner", "gpt"),
            ("policy", "independent_gpt"),
            ("decision_source", "native_macro"),
            ("mode", "teacher"),
        ]:
            with self.assertRaises(ValueError):
                check_source(dict(cfg, **{field: value}))
        old = select("gpt", False, 19432)
        old.pop("planner")
        self.assertEqual(check_source(old), "gpt")

    def test_expert_macro(self):
        xyz = np.repeat(np.eye(4)[None], 3, axis=0)
        xyz[:, 0, 3] = [0, 0.03, 0.06]
        self.assertEqual(knots(xyz), [2])
        xyz[1, 1, 3] = 0.025
        self.assertEqual(knots(xyz), [1, 2])
        plan = [dict(tcp=xyz[2], width=0), dict(width=-1)]
        cal = dict(R_link6_gripper=np.eye(3))
        arm = command(plan, 0, xyz[1], cal)["action"]
        self.assertEqual(arm["left_arm"]["x"], 3.0)
        self.assertEqual(arm["left_arm"]["y"], -2.5)
        self.assertFalse(any(arm["right_arm"].values()))
        self.assertEqual(
            command(plan, 1, xyz[1], cal)["action"]["left_gripper"]["width"], -1
        )
        self.assertFalse(
            any(
                v
                for p in command(plan, 2, xyz[1], cal)["action"].values()
                for v in p.values()
            )
        )

    def test_only_past_actions_and_current_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(
                root / "session.json",
                dict(
                    task="apple_transfer",
                    mode="expert",
                    planner="curobo",
                    hold_ticks=25,
                    scene="SECRET",
                ),
            )
            write(root / "cursor.json", dict(turn=3, status="closed"))
            zeros = {part: {k: 0 for k in keys} for part, keys in PARTS.items()}
            for i in range(4):
                d = turn(root, i)
                write(d / "obs.json", dict(state=zeros, private="SECRET"))
                write(d / "decision.json", dict(action=zeros, phase="SECRET"))
                for cam in CAMERAS:
                    Image.new("RGB", (640, 480), (i, 0, 0)).save(d / f"cam_{cam}.png")
            before = prefix(root, 1)
            self.assertEqual(
                [m["role"] for m in before], ["system", "user", "assistant", "user"]
            )
            self.assertEqual(len(before[-1]["content"]), 7)
            self.assertNotIn("SECRET", json.dumps(before))
            self.assertNotIn("reasoning_content", before[2])
            # Current labels, future records and private feedback are not even opened.
            for p in [
                turn(root, 1) / "decision.json",
                turn(root, 1) / "result.json",
                turn(root, 2) / "obs.json",
                turn(root, 2) / "decision.json",
                turn(root, 2) / "cam_head.png",
            ]:
                p.write_bytes(b"not decodable")
            self.assertEqual(prefix(root, 1), before)
            zeros["left_arm"]["x"] = 7
            write(turn(root, 0) / "decision.json", dict(action=zeros))
            self.assertNotEqual(prefix(root, 1), before)
            self.assertEqual(len(prefix(root, 0)), 2)
            for i in (-1, 3):
                with self.assertRaises(ValueError):
                    prefix(root, i)
