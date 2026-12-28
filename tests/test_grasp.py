"""Geometry, task gates and routing checks independent of simulator availability."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.grasp.affordance import bounds, describe, jaw, publish
from real2sim.grasp.planning import inside_polygon, operation
from real2sim.harness import tools
from real2sim.motion.diversity import objective
from real2sim.motion.io import write
from real2sim.motion.protocol import task_text
from real2sim.tasks.acceptance import score


def proxy(shape, size):
    return {
        "shape": shape,
        "size_m": size,
        "pos_m": [0.0, 0.0, 0.0],
        "id": "solid",
        "quat_wxyz": [1, 0, 0, 0],
    }


def meta(c):
    return describe("sample", {"revision": 1}, {"body": "dynamic", "colliders": [c]})


class Profiles(unittest.TestCase):
    def test_box_axes(self):
        a = meta(proxy("box", [0.016, 0.045, 0.025]))
        self.assertEqual(len(a["regions"]), 2)
        _, yaw = jaw(a["regions"][0], Rotation.from_euler("z", 0.42).as_matrix(), 0, 0)
        self.assertAlmostEqual(yaw, 0.42)
        with self.assertRaises(ValueError):
            jaw(a["regions"][1], np.eye(3), 0, 0)
        with self.assertRaises(ValueError):
            describe("stand", {}, {"body": "static"})

    def test_project_cylinder(self):
        c = proxy("cylinder", [0.034, 0.1135])
        r = meta(c)["regions"][0]
        R = Rotation.from_euler("x", np.pi / 2).as_matrix()
        pos, angle = jaw(r, R, 0.4, 0.02)
        np.testing.assert_allclose(pos, [0, -0.02, 0], atol=1e-8)
        self.assertAlmostEqual(angle, 0)
        self.assertAlmostEqual(jaw(r, np.eye(3), 0.4, 0)[1], 0.4)
        lo, hi = bounds([c], R)
        np.testing.assert_allclose(hi, [0.034, 0.1135, 0.034], atol=1e-8)
        np.testing.assert_allclose(lo, -hi)

    def test_library_conflicts(self):
        a, b = [meta(proxy("sphere", [x])) for x in [0.025, 0.033]]
        with (
            TemporaryDirectory() as temp,
            patch("real2sim.grasp.affordance.profile", side_effect=[a, a, b]),
        ):
            lib = Path(temp)
            self.assertEqual(publish(lib, "one", lib), publish(lib, "two", lib))
            with self.assertRaises(ValueError):
                publish(lib, "three", lib)

    def test_validate(self):
        polygon = [[0, 0], [1, 0], [1, 1], [0, 1]]
        self.assertTrue(inside_polygon([0.3, 0.5], polygon[::-1], 0.03))
        self.assertFalse(inside_polygon([0.01, 0.6], polygon, 0.03))
        with TemporaryDirectory() as temp:
            p = Path(temp)
            write(
                p / "scene_spec.json",
                {"instances": {"cube": {}}, "cavities": {"cup": {}}},
            )
            for bad in [
                {"kind": "carry"},
                {"kind": "pick", "target": "fake"},
                {
                    "kind": "place_on",
                    "target": "cube",
                    "destination": "table",
                    "xy_base_m": [float("nan"), 1],
                },
                {"kind": "place_in", "target": "cube", "destination": "cube"},
                {"kind": "pick", "target": "cube", "action": [0]},
            ]:
                with self.assertRaises(ValueError):
                    operation(p, bad)

    def test_prompt(self):
        op = {
            "kind": "place_in",
            "target": "pear",
            "source": "fruit_bowl",
            "destination": "empty_bowl",
            "profile": {"hidden": "SECRET"},
            "region": "belly",
            "strategy": "oblique",
        }
        msg = task_text({"task": "apple_transfer", "operation": op})
        self.assertIn("pear", msg)
        for k in ["SECRET", "belly", "oblique", "apple"]:
            self.assertNotIn(k, msg)
        self.assertNotEqual(objective(op), objective({**op, "target": "apple"}))
        self.assertEqual(objective(op), objective({**op, "strategy": "top"}))
        with self.assertRaises(ValueError):
            task_text({"operation": {**op, "target": "injected\\nword"}})

    def test_skills(self):
        for planner, expected, excluded in [
            ("curobo", "expert", "teacher"),
            ("gpt", "teacher", "expert"),
        ]:
            paths = tools.route("adapt", "dataset", planner)
            self.assertTrue(
                all((Path(__file__).resolve().parents[1] / p).is_file() for p in paths)
            )
            self.assertIn("r2s-" + expected, " ".join(paths))
            self.assertNotIn("r2s-" + excluded, " ".join(paths))
            self.assertIn("r2s-verify", " ".join(paths))
        with self.assertRaises(ValueError):
            tools.route("adapt", "scene", "gpt")


class Gates(unittest.TestCase):
    def evaluate(
        self,
        kind,
        single=False,
        open_cmd=True,
        support=True,
        x=0.2,
        arm="left",
        contact=None,
    ):
        # Synthetic measurements exercise the acceptance predicate only.
        n = 251
        names = ["obj", "cup"]
        pos = np.zeros((n, 2, 3))
        pos[:, 1, 0] = 0.2
        pos[:, 0, 2] = 0.04
        pos[30:, 0, 2] = 0.15
        if kind != "pick":
            pos[50:, 0, 0] = x
            pos[101:, 0, 2] = 0.04
        a = {
            "xpos": pos,
            "t": np.arange(n) / 250,
            "xquat": np.tile([1, 0, 0, 0], (n, 2, 1)),
            "T_base_eef": np.tile(np.eye(4), (n, 2, 1, 1)),
        }
        hits = [[1500 + i, "table", "obj", 1] for i in range(20)]
        for i in range(21, n if kind == "pick" else 100):
            hits.append([1500 + i, (contact or arm) + "_link7", "obj", 1])
            if not single:
                hits.append([1500 + i, (contact or arm) + "_link8", "obj", 1])
        op = {
            "arm": arm,
            "kind": kind,
            "target": "obj",
            "profile": meta(proxy("sphere", [0.025])),
        }
        if kind != "pick":
            op["destination"] = "cup" if kind == "place_in" else "table"
            if kind == "place_on":
                op["xy_base_m"] = [0.2, 0]
            if support:
                hits.extend(
                    [[1500 + i, "obj", op["destination"], 1] for i in range(101, n)]
                )
        commands = [
            {"step": 1500 + i, "action": {arm + "_gripper": {"width": w}}}
            for i, w in [(20, -1), (98, 1 if open_cmd else 0)]
        ]
        cap = {"cup": {"radius_m": 0.084, "height_m": 0.09, "floor_m": 0.002}}
        return score(a, hits, commands, names, cap, op, np.eye(4))

    def test_arm_specific_contacts(self):
        result = self.evaluate("pick", arm="right")
        self.assertTrue(result["passed"])
        self.assertEqual(result["arm"], "right")
        self.assertFalse(self.evaluate("pick", arm="right", contact="left")["passed"])

    def test_hold(self):
        self.assertTrue(self.evaluate("pick")["passed"])
        self.assertFalse(self.evaluate("pick", single=True)["passed"])

    def test_release_and_feedback(self):
        for kind in ["place_in", "place_on"]:
            self.assertTrue(self.evaluate(kind)["passed"])
            for kw in [
                {"single": True},
                {"open_cmd": False},
                {"support": False},
                {"x": 0.36},
            ]:
                self.assertFalse(self.evaluate(kind, **kw)["passed"])
