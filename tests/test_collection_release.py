"""Production gates must reject stale, impossible and partial episodes."""

import unittest
from copy import deepcopy

import numpy as np

from real2sim.geometry.certify import contact_gate
from real2sim.geometry.release import coverage, same_request
from real2sim.geometry.stock import matrix, project, transformed_grasp


class TestCollection(unittest.TestCase):
    def setUp(self):
        self.g = {
            "center_base_m": [0.25, -0.13, 0.11],
            "yaw_rad": 0.8,
            "tilt_rad": 0.31,
            "vertical": True,
            "span_m": 0.052,
            "reach_m": 0.125,
            "rise_m": 0.08,
            "withdraw_m": 0.035,
        }
        self.pose = dict(
            version="new", T_object_grasp=matrix(self.g).tolist(), **self.g
        )

    def test_reproject(self):
        a = np.eye(4)
        a[:2, :2] = [[0, -1], [1, 0]]
        a[0, 3] = 0.12
        g = transformed_grasp(self.pose, a, "new")
        np.testing.assert_allclose(matrix(g), a @ matrix(self.g), atol=1e-7)
        self.assertEqual(g["rise_m"], 0.08)
        self.assertEqual(g["withdraw_m"], 0.035)
        with self.assertRaises(ValueError):
            project(self.pose, a, "old")
        for mat in [
            np.eye(3),
            np.diag([1, 1, -1, 1]),
            np.diag([1.0, 2.0, 1.0, 1.0]),
            np.full((4, 4), np.nan),
        ]:
            with self.assertRaises(ValueError):
                project(self.pose, mat, "new")
        a = np.eye(4)
        a[1:3, 1:3] = [[0, -1], [1, 0]]
        with self.assertRaises(ValueError):
            transformed_grasp(self.pose, a, "new")

    def test_inventory(self):
        source = {"id": "S001", "expected": {"a": True, "b": False}}
        inv = {"eligible": ["a"], "objects": {"a": {}, "b": {}}}
        build = {
            "objects": {
                "a": {"candidate": True, "version": "new", "issues": []},
                "b": {"candidate": False, "issues": []},
            }
        }
        poses = {"a": [{"scene": "S001", "object": "a", "version": "new"}]}
        coverage(source, inv, build, poses)
        for bad in (
            {},
            {"a": []},
            dict(poses, b=[{}]),
            {"a": [dict(poses["a"][0], version="old")]},
        ):
            with self.assertRaises(ValueError):
                coverage(source, inv, build, bad)
        with self.assertRaises(ValueError):
            coverage(source, dict(inv, eligible=[]), build, poses)

    def test_equivalence(self):
        a = {"goals": [{"wxyz": [1, 0, 0, 0]}], "grasp": self.g}
        b = deepcopy(a)
        b["goals"][0]["wxyz"][0] = -1
        b["grasp"]["yaw_rad"] += 2 * np.pi
        self.assertTrue(same_request(a, b))
        b["grasp"]["reach_m"] += 0.005
        self.assertFalse(same_request(a, b))
        b = deepcopy(a)
        b["goals"][0]["wxyz"] = [0, 0, 1, 0]
        self.assertFalse(same_request(a, b))

    def test_contact_and_separation(self):
        s = np.zeros((1300, 6))
        s[:, 0] = np.arange(1300)
        s[:, 1:3] = 1
        s[:, 4:] = 0.7
        state = {"passed": True, "gates": {"held": True}}
        record = {
            "task": state,
            "extended": state,
            "geometry_and_task_pass": True,
            "stopped": 0,
            "close_step": 1,
            "windows": {
                "all": {"samples": 1300, "max_mm": 0.7, "exceed_frames": 0},
                "postroll": {"samples": 1250, "contact_fraction": 1.0},
            },
            "keyframes": {
                "step_1": {"step": 0},
                "hold_250": {"lift_mm": 78},
                "hold_1250": {"lift_mm": 77, "step": 1299},
            },
        }
        score = {
            "status": "passed",
            "peak": 0.7,
            "rate": 1.0,
            "relative_mm": 1.1,
            "relative_deg": 6.7,
        }
        contact_gate(record, score, s)
        for bad in (
            dict(score, status="failed"),
            dict(score, relative_mm=5.01),
            dict(score, relative_deg=10.01),
        ):
            with self.assertRaises(ValueError):
                contact_gate(record, bad, s)
        for col, value in [(0, 0), (4, -1.1), (5, 0.9), (3, np.nan)]:
            a = s.copy()
            a[30, col] = value
            with self.assertRaises(ValueError):
                contact_gate(record, score, a)
        with self.assertRaises(ValueError):
            contact_gate(record, score, np.delete(s, 5, axis=0))
        s[-140:, 2] = 0
        with self.assertRaises(ValueError):
            contact_gate(record, score, s)
