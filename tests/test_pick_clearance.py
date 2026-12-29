"""Opt-in pick heights for free-standing objects in confined spaces."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np

from real2sim.grasp.planning import operation, box_height_shift, explicit_yaw
from real2sim.motion.io import write


class Heights(unittest.TestCase):
    def test_symmetric_top_yaw(self):
        box = dict(kind="box")
        top = dict(strategy="top", jaw_yaw_deg=109)
        axis = np.deg2rad(-71)
        self.assertAlmostEqual(explicit_yaw(box, np.eye(3), axis, top, 0), axis + np.pi)
        for change in (dict(strategy="side"), dict(strategy="oblique"), dict(source="basket"),
                       dict(jaw_yaw_deg=108.99)):
            with self.assertRaises(ValueError):
                explicit_yaw(box, np.eye(3), axis, {**top,**change}, 0)
        with self.assertRaises(ValueError):
            explicit_yaw(box, np.eye(3), axis, top, 1)
        cylinder = dict(kind="cylinder", axis=[0,0,1])
        self.assertAlmostEqual(explicit_yaw(cylinder, np.eye(3), 0, top, 0), np.deg2rad(109))
        with self.assertRaises(ValueError):
            explicit_yaw(dict(kind="cylinder", axis=[0,1,0]), np.eye(3), 0, top, 0)

    def test_geometry(self):
        box = dict(shape="box", quat_wxyz=[1, 0, 0, 0], size_m=[.027, .027, .0645])
        meta = dict(colliders=[box])
        region = dict(kind="box")
        np.testing.assert_allclose(box_height_shift(meta, region, np.eye(3), .026), [0, 0, .026])
        for spec, r, dz in ((dict(colliders=[box, box]),np.eye(3),.02),
                            (meta,np.diag([1,-1,-1]),.02), (meta,np.eye(3),.06)):
            with self.assertRaises(ValueError):
                box_height_shift(spec, region, r, dz)

    def test_pick_only(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            write(p/"scene_spec.json", {"instances":{"box":{}}})
            with patch("real2sim.grasp.planning.profile", return_value={"regions":[{"id":"body","span_m":.05}]}):
                raw = dict(kind="pick",target="box",arm="right")
                self.assertNotIn("pick_lift_m",operation(p,raw))
                self.assertEqual(operation(p,dict(raw,pick_lift_m=.075))["pick_lift_m"],.075)
                side = dict(raw, inventory_pose=True, region="body", strategy="side", pick_lift_m=.075)
                self.assertTrue(operation(p,side)["inventory_pose"])
                shelf = dict(side, shelf_exit_m=.15)
                self.assertEqual(operation(p,shelf)["shelf_exit_m"], .15)
                for change in (dict(shelf_exit_m=.161),dict(shelf_exit_m=.009),
                               dict(shelf_exit_m=True),dict(shelf_exit_m=float("nan")),
                               dict(strategy="top"),dict(inventory_pose=False),dict(source="bin")):
                    with self.assertRaises(ValueError):
                        operation(p,{**shelf,**change})
                self.assertEqual(operation(p,dict(shelf,shelf_clearance_m=.036))["shelf_clearance_m"],.036)
                with self.assertRaises(ValueError):
                    operation(p,dict(side,shelf_clearance_m=.035))
                for distance in (0, .051, True, float("nan")):
                    with self.assertRaises(ValueError):
                        operation(p,dict(shelf,shelf_clearance_m=distance))
                for omit in ("pick_lift_m", "inventory_pose"):
                    with self.assertRaises(ValueError):
                        operation(p,{k:v for k,v in shelf.items() if k!=omit})
                for invalid in (dict(strategy="top"),dict(strategy="oblique"),dict(box_z_m=0),
                                dict(inventory_pose=False),dict(offset_m=0),dict(pick_lift_m=.04),
                                dict(source="bin"),dict(stored_grasp=1)):
                    with self.assertRaises(ValueError):
                        operation(p,{**side,**invalid})
                angled = dict(raw, box_z_m=0, strategy="oblique", box_tilt_deg=40)
                self.assertEqual(operation(p,angled)["box_tilt_deg"],40)
                self.assertNotIn("box_opposite",operation(p,angled))
                inset = dict(angled,box_opposite=True,box_shelf_entry_m=.133,box_shelf_rise_m=.04,pick_lift_m=.075)
                self.assertEqual(operation(p,inset)["box_shelf_entry_m"],.133)
                for patch_inset in (dict(box_opposite=False),dict(box_shelf_entry_m=.2),
                                    dict(box_shelf_rise_m=.05),dict(pick_lift_m=.066),dict(box_shelf_entry_m=True)):
                    with self.assertRaises(ValueError):
                        operation(p,{**inset,**patch_inset})
                for side in (True,False):
                    self.assertIs(operation(p,dict(angled,box_opposite=side))["box_opposite"],side)
                for invalid in (dict(raw,box_opposite=True),dict(angled,box_opposite="true"),
                                dict(angled,box_opposite=1),dict(angled,box_opposite=True,box_tilt_deg=56)):
                    with self.assertRaises(ValueError):
                        operation(p,invalid)
                for override in (dict(strategy="top"),dict(box_tilt_deg=19),
                                 dict(box_tilt_deg=56),dict(box_tilt_deg=True)):
                    with self.assertRaises(ValueError):
                        operation(p,{**angled,**override})
                with self.assertRaises(ValueError):
                    operation(p,dict(raw,strategy="oblique",box_tilt_deg=40))
                for a in (dict(pick_lift_m=.02), dict(pick_lift_m=True), dict(box_z_m=.055),
                          dict(pick_lift_m=.08,kind="place_on"),dict(box_z_m=.01,offset_m=.01),
                          dict(box_z_m=0,inventory_pose=True), dict(box_z_m=.02,source="bin"),
                          dict(pick_lift_m=.08, stored_grasp=0),dict(pick_lift_m=float("nan"))):
                    with self.assertRaises(ValueError):
                        operation(p,{**raw,**a})
