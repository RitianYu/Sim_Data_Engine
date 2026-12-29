"""Fixture augmentation contracts, without a running Kit."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from real2sim.engine import write
from real2sim.harness.augmentation import plans
from real2sim.scenes.sampling import parameters
from real2sim.scenes.variation import (
    calibration,
    check_head,
    contained,
    rigid,
    validate,
)


def draws(i=0):
    return parameters(np.random.default_rng(32 + i), i, 0.08, {})


def box(w):
    return dict(kind="box", panel="a", pose=[0.0, 0.0, 0.0], size_m=[w, w, 0.03])


class AugmentationTest(unittest.TestCase):
    def test_seeds_and_ranges(self):
        v = draws()
        self.assertEqual(v, draws())
        self.assertEqual(len({tuple(draws(i)["mount"]) for i in range(10)}), 10)
        self.assertEqual(len({draws(i)["light"]["sun"] for i in range(10)}), 10)
        for i in range(10):
            validate(draws(i), {})
        for k in ["finger_m", "head_deg", "mount", "joint_delta"]:
            v = draws()
            v[k][0] = -1 if k == "finger_m" else 27
            with self.assertRaises(ValueError):
                validate(v, {})

    def test_rig(self):
        v = draws()
        T = rigid(v["mount"])
        pivot = np.array([0, -0.45, 0, 1])
        np.testing.assert_allclose(T @ pivot, pivot + [*v["mount"][:2], 0, 0])
        np.testing.assert_allclose(T[:3, :3] @ T[:3, :3].T, np.eye(3), atol=1.0e-9)
        c = calibration(
            dict(
                T_world_base=np.eye(4).tolist(),
                T_base_head_cv=np.eye(4).tolist(),
                wrist="fixed",
            ),
            v,
        )
        self.assertEqual(c["wrist"], "fixed")
        np.testing.assert_allclose(np.array(c["T_base_head_cv"])[:3, 3], v["head_m"])
        np.testing.assert_allclose(c["T_world_base"], T)

    def test_support(self):
        objs = {"piece": box(0.03), "box": box(0.1)}
        v = draws()
        v["relations"] = {"piece": dict(parent="box", kind="stack")}
        validate(v, objs)
        objs["piece"]["pose"][0] = 0.04
        with self.assertRaisesRegex(ValueError, "footprint"):
            validate(v, objs)
        objs["piece"]["pose"][0] = 0
        v["relations"]["piece"]["parent"] = "piece"
        with self.assertRaisesRegex(ValueError, "relation"):
            validate(v, objs)
        v["relations"]["piece"] = dict(parent="box", kind="inside")
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            validate(v, objs)
        objs["box"]["kind"] = "tray"
        validate(v, objs)
        self.assertFalse(contained(box(0.1), [0, 0, 0.06]))
        self.assertTrue(contained(box(0.1), [0, 0, 0.09]))
        v["disks"] = {"a": [0.0, 0.0, 0.06]}
        with self.assertRaisesRegex(ValueError, "curved"):
            validate(v, objs)

    def test_camera_housing(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = root / "preview"
            p.mkdir()
            write(
                p / "capture.json",
                {
                    "labels": {
                        "4": "/Kitchen/x5_base/Visual90",
                        "3": "/Kitchen/x5_base/Visual89",
                    }
                },
            )
            np.savez(p / "instances.npz", ids=np.full((2, 2), 3))
            check_head(root)
            np.savez(p / "instances.npz", ids=np.full((2, 2), 4))
            with self.assertRaisesRegex(ValueError, "obscured"):
                check_head(root)

    def test_duplicate(self):
        with patch(
            "real2sim.harness.augmentation.sample",
            return_value={"poses": {"a": [0, 0, 0]}},
        ):
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                list(plans(None, 2, 5, None))
        with self.assertRaisesRegex(ValueError, "map"):
            list(plans(None, 2, 5, [{}]))

    def test_failed_variant_is_recorded_and_does_not_skip_rest(self):
        import json
        import real2sim.harness.augmentation as aug

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = root / "batch"

            def build(path, target, gpu):
                if path.parent.name == "v000":
                    raise ValueError("bad probe")
                target.mkdir()
                write(target / "status.json", {"stage": "review_required"})

            with (
                patch.object(aug, "OUTPUT", root),
                patch.object(aug.library, "scene", return_value=root),
                patch.object(aug.workflow, "verify"),
                patch.object(aug.workflow, "resolve"),
                patch.object(aug, "plans", return_value=[{}, {}]),
                patch.object(aug.workflow, "build", side_effect=build),
            ):
                with self.assertRaisesRegex(ValueError, "distinct GPU"):
                    aug.run("library:x", batch, 2, 1, None, [0, 0])
                with self.assertRaisesRegex(ValueError, "Some builds failed"):
                    aug.run("library:x", batch, 2, 1, None, [1])
                with self.assertRaisesRegex(ValueError, "new exp_output"):
                    aug.run("library:x", batch, 2, 1, None, [1])
                results = json.loads((batch / "results.json").read_text())
                self.assertEqual(results["v000"]["reason"], "bad probe")
                self.assertEqual(results["v001"]["stage"], "review_required")


class RestingPose(unittest.TestCase):
    def test_resting_height_and_world_yaw(self):
        from real2sim.harness.objects import resting_pose
        from scipy.spatial.transform import Rotation

        tilted = Rotation.from_euler("xyz", [0.7, -0.25, 0.3])
        source = {"position_m": [0., 0., .814], "quat_wxyz": np.roll(tilted.as_quat(), 1)}
        xyz, q = resting_pose(source, [.150, .035, -.1], .2)
        np.testing.assert_allclose(xyz, [.150, .035, .814])
        expected = Rotation.from_euler("z", -.3) * tilted
        np.testing.assert_allclose(
            Rotation.from_quat(np.roll(q, -1)).as_matrix(), expected.as_matrix(), atol=1e-9
        )

    def test_resting_rotation_rejected(self):
        from real2sim.harness.objects import resting_pose

        with self.assertRaisesRegex(ValueError, "Bad resting rotation"):
            resting_pose({"quat_wxyz": [2., 0., 0., 0.]}, [0., 0., 0.], 0.)

