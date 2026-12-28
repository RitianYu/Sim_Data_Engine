"""Target-free scene requests and their static screening contract."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np

from real2sim.engine import REPO, read, write
from real2sim.harness import workflow, fixtures, objects
from real2sim.scenes.pick_inventory import blocked
from real2sim.scenes.settle import validate_drawer


class PickRequest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.file = self.folder / "request.json"
        self.req = read(REPO / "examples/studio.json")
        for key in ("task", "target", "container"):
            self.req.pop(key)
        self.req["purpose"] = "pick"
        self.req["prompt"] = "Prepare a workspace for future picks"
        del self.req["objects"]["bin_tray"]
        (self.folder / self.req["world"]).write_text("# dummy")

    def resolve(self):
        write(self.file, self.req)
        with patch.object(workflow, "reference", return_value=("test", "test")):
            return workflow.resolve(self.file)

    def test_only_pick(self):
        req = self.resolve()
        self.assertEqual(req["task"], "pick")
        self.assertFalse({"target", "container"} & req.keys())
        self.assertEqual(len(req["objects"]), 1)

    def test_no_target_coercion(self):
        for key in ("task", "target", "container"):
            self.req[key] = "block"
            with self.assertRaises(ValueError):
                self.resolve()
            del self.req[key]
        self.req["objects"] = {}
        with self.assertRaises(ValueError):
            self.resolve()

    def test_no_change_to_explicit_operation(self):
        self.req.pop("purpose")
        self.req["task"] = "place"
        with self.assertRaises(ValueError):
            self.resolve()

    def test_pick_inherited_and_never_rebinds(self):
        original = self.resolve()
        (self.folder / "release.json").write_text("{}")
        write(self.folder / "request.json", original)
        f = self.folder / "adapt.json"
        write(
            f,
            dict(
                mode="adapt",
                through="scene",
                base=str(self.folder),
                id="child",
                prompt="Move it",
                surface="live_edge",
            ),
        )
        with (
            patch.object(workflow, "verify"),
            patch.object(workflow, "reference", return_value=("test", "test")),
        ):
            result = workflow.resolve(f)
        self.assertEqual(result["purpose"], "pick")
        self.assertNotIn("container", result)

    def test_native_x5_unless_explicitly_overridden(self):
        self.assertEqual(self.resolve()["x5_finish"], "stock")
        self.req["x5_finish"] = "coated"
        parent = self.resolve()
        self.assertEqual(parent["x5_finish"], "coated")
        write(self.folder / "request.json", parent)
        (self.folder / "release.json").write_text("{}")
        self.file = self.folder / "child.json"
        self.req = dict(
            mode="adapt", through="scene", base=str(self.folder),
            id="child", prompt="Move it", surface="live_edge"
        )
        with patch.object(workflow, "verify"):
            self.assertEqual(self.resolve()["x5_finish"], "stock")
            self.req["x5_finish"] = "coated"
            self.assertEqual(self.resolve()["x5_finish"], "coated")
            self.req["x5_finish"] = "invalid"
            with self.assertRaises(ValueError):
                self.resolve()

    def test_fixture(self):
        self.req.update(
            surface="fixture",
            fixture=dict(
                panels=dict(deck=[-0.5, 0.5, -0.3, 0.5, 0.75, 0.015]), walls=[]
            ),
        )
        self.assertEqual(self.resolve()["surface"], "fixture")
        self.req["fixture"]["walls"] = [[0, -0.43, 0.75, 0.7, 0.05, 0.1]]
        with self.assertRaises(ValueError):
            self.resolve()
        self.req["fixture"]["panels"]["deck"][0] = 1
        with self.assertRaises(ValueError):
            fixtures.describe(self.req["fixture"])

    def test_non_targets(self):
        obj = self.req["objects"]["block"]
        objects.item(dict(obj, role="clutter"))
        with self.assertRaises(ValueError):
            objects.item(dict(obj, role="target"))

    def test_clearance(self):
        xy = np.array([0.0, 0.0, 0.8])
        axis = np.array([1.0, 0.0, 0.0])
        wall = ("wall", (np.array([0.045, -0.01, 0.82]), np.array([0.06, 0.01, 0.83])))
        self.assertEqual(blocked(xy, axis, [wall]), "wall")
        self.assertIsNone(blocked(xy + 0.2, axis, [wall]))

    def test_drawer_needs_motion_and_return(self):
        t = np.zeros((900, 3))
        t[:, 1] = np.r_[np.linspace(0, 0.3, 450), np.linspace(0.3, 0, 450)]

        def check():
            validate_drawer(
                dict(travel_m=0.3),
                dict(
                    samples_m=t, closed_m=0.3, reopened_m=0, travel_m=0.3, lateral_m=0.0
                ),
            )

        check()
        t[500, 0] = 0.01
        with self.assertRaises(ValueError):
            check()
        t[:] = 0
        with self.assertRaises(ValueError):
            check()
