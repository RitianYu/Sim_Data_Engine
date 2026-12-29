"""A fitted bottom support alone does not describe a grippable cup."""

import unittest
import numpy as np

from real2sim.grasp.affordance import describe, jaw, local_regions


def profile(second_z=0.01, radius=0.035):
    def part(name, shape, sizes, z):
        return dict(id=name, shape=shape, size_m=sizes, pos_m=[0, 0, z],
                    quat_wxyz=[1, 0, 0, 0])

    parts = [
        part("sole", "box", [.018, .018, .002], -.022),
        part("a", "cylinder", [.029, .01], -.01),
        part("b", "cylinder", [radius, .01], second_z),
    ]
    return describe("cup", {}, dict(body="dynamic", colliders=parts))


class Taper(unittest.TestCase):
    def test_fitted_region(self):
        meta = profile()
        region, = local_regions(meta, "taper-body")
        self.assertAlmostEqual(region["span_m"], .07)
        np.testing.assert_allclose(jaw(region, np.eye(3), .6, 0)[0], np.zeros(3))
        self.assertEqual([r["id"] for r in local_regions(meta, None)], ["sole-x", "sole-y"])

    def test_unrelated_bands_and_too_wide_body(self):
        self.assertEqual(local_regions(profile(second_z=.02), "taper-body"), [])
        meta = profile()
        meta["colliders"][1]["pos_m"][0] = .01
        self.assertEqual(local_regions(meta, "taper-body"), [])
        region, = local_regions(profile(radius=.05), "taper-body")
        with self.assertRaisesRegex(ValueError, "jaw clearance"):
            jaw(region, np.eye(3), 0, 0)
