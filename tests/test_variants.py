"""Scene edits have no prior action replay and preserve object hierarchy."""

from pathlib import Path
import unittest
from copy import deepcopy
import numpy as np
from scipy.spatial.transform import Rotation
from real2sim.inputs.request import load_request
from real2sim.scenes.variants import validate_request, propose, centers
from real2sim.scenes.placement import Shape, moved
from real2sim.scenes.catalog import fingerprint
from real2sim.tasks.lounge import layout, recipe


class SceneVariants(unittest.TestCase):
    def setUp(self):
        examples = Path(__file__).parents[1] / "tests/fixtures/recipes"
        self.req = load_request(examples / "lounge_batch.json")
        self.local = load_request(examples / "lounge_adapt.json")
        self.base = recipe.resolve(load_request(examples / "lounge.json"))
        self.poses = {
            k: [*self.base.instances[k]["position_m"][:2], 0] for k in layout.MOVABLE
        }

    def test_surface_and_overlap(self):
        layout.validate(self.poses)
        for change in (
            dict(blue_mug=[0.75, 0.1, 0]),
            dict(cola=[-0.7, 0.46, 1.2]),
            dict(fruit_bowl=self.poses["empty_bowl"]),
            dict(fruit_bowl=[-0.3, -0.43, 0]),
            dict(pencil_cup=[0.46, 0.34, 0]),
            dict(apple=[0.4, 0, 0]),
        ):
            with self.assertRaises(ValueError):
                layout.validate(dict(self.poses, **change))

    def test_distance_oriented(self):
        a = Shape(0.1, 0.1, 0.08, 0.17, np.pi / 3)
        b = Shape(0.1, 0.1, 0.1, 0.04)
        self.assertLess(a.clearance(b), 0.0)
        self.assertAlmostEqual(
            a.clearance(Shape(1, 2, 0.09)), Shape(1, 2, 0.09).clearance(a)
        )
        self.assertFalse(a.inside([0.2, 0.14], 0.01))

    def test_rigid_subtrees(self):
        before = deepcopy(self.base)
        poses = deepcopy(self.poses)
        for k in ("fruit_bowl", "pencil_cup"):
            poses[k] = [0.03, -0.24, 1.24]
        b = moved(self.base, poses)
        self.assertEqual(before, self.base)
        self.assertEqual(
            b.instances["rag"]["position_m"], before.instances["rag"]["position_m"]
        )
        np.testing.assert_allclose(
            b.instances["rag"]["quat_wxyz"],
            before.instances["rag"]["quat_wxyz"],
            rtol=0,
            atol=1.0e-14,
        )
        for child in ("pear", "apple", "pencil_1", "pencil_2", "pencil_3"):

            def relative(scene):
                c = scene.instances[child]
                p = scene.instances[c["support"]]
                return (
                    Rotation.from_quat(p["quat_wxyz"], scalar_first=True)
                    .inv()
                    .apply(np.subtract(c["position_m"], p["position_m"]))
                )

            np.testing.assert_allclose(relative(before), relative(b), atol=1e-12)

    def test_independent_of_previous_plan(self):
        for r in (self.req, self.local):
            self.assertNotIn("trajectory", r)
            with self.assertRaises(ValueError):
                validate_request(dict(r, commands="old_plan.npz"))
        with self.assertRaises(ValueError):
            validate_request(dict(self.req, count=-1))
        with self.assertRaises(ValueError):
            validate_request(dict(self.local, replace={"table": "broken"}))
        with self.assertRaises(ValueError):
            validate_request(dict(self.local, look={"sun": 0}))

    def test_repeatable(self):
        class Allow:
            def check(self, a, b):
                return dict(side="left")

        def sample(seed):
            ctx = (self.base, dict(id="test"), layout, Allow())
            return propose(dict(self.req, seed=seed), ctx, 0, [centers(self.base)])

        self.assertEqual(sample(42), sample(42))
        self.assertNotEqual(sample(42).instances, sample(43).instances)

    def test_reach_rejects_far_away(self):
        config = dict(T_world_base=np.eye(4), T_base_arm_mount=[np.eye(4), np.eye(4)])
        reach = layout.Reach(config, np.zeros(16))
        with self.assertRaisesRegex(ValueError, "No shared"):
            reach.check([5.0, 5.0, 0.77], [0.0, 0.0, 0.73])

    def test_change_invalidates_identity(self):
        a = deepcopy(self.base.physics["apple"])
        self.assertNotEqual(fingerprint(a), fingerprint(dict(a, mass_kg=0.3)))
