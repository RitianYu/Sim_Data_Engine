"""Behaviour tests for the cold-start workflow, without a GPU or a private scene."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from real2sim.assets.designs import designs
from real2sim.engine import REPO, read, write
from real2sim.harness import objects, tools
from real2sim.harness import workflow as w
from real2sim.robots import stand
from real2sim.scenes import settle
from real2sim.schemas.scene import validate_body
from real2sim.tasks.lounge import supports


class Harness(unittest.TestCase):
    def test_routes(self):
        for mode in ("create", "adapt", "batch"):
            for endpoint in ("visual", "scene", "trajectory", "dataset"):
                r = tools.route(mode, endpoint)
                self.assertTrue(all((REPO / f).is_file() for f in r))
                self.assertEqual(
                    any("r2s-physics/" in f for f in r), endpoint != "visual"
                )
                self.assertEqual(
                    any("r2s-dataset/" in f for f in r), endpoint == "dataset"
                )
                self.assertEqual(
                    any("r2s-motion/" in f for f in r),
                    endpoint in ("trajectory", "dataset"),
                )
        with self.assertRaises(ValueError):
            tools.route("create", "animation")

    def test_no_depth_query_for_visual_decisions(self):
        catalog = tools.catalog()
        for group in ("local", "external"):
            self.assertNotIn("query_depth", catalog[group])
        with self.assertRaisesRegex(ValueError, "Unknown external model tool"):
            tools.invoke(tools.ModelRequest("query_depth", (), "", Path(".")))

    def test_models_are_disabled(self):
        for tool, desc in tools.catalog()["external"].items():
            self.assertFalse(desc["enabled"])
            with self.assertRaises(NotImplementedError):
                tools.invoke(tools.ModelRequest(tool, (), "", Path(".")))

    def test_stand(self):
        for key, panels in designs().items():
            if not panels:
                continue
            for h in [0.62, 0.729, 0.75, 0.90]:
                frame = stand.design(h, panels)
                self.assertGreaterEqual(frame["gap_m"], 0.01)
                self.assertTrue(frame["locked"])
                for side in ["left", "right"]:
                    p = {e["name"]: e for e in frame["parts"]}
                    self.assertAlmostEqual(
                        p[side + "_slide"]["center"][2]
                        + p[side + "_slide"]["size"][2] / 2,
                        h - 0.032,
                    )
        with self.assertRaises(ValueError):
            stand.design(0.75, [dict(polygon=[[0, -0.4]])])
        with self.assertRaises(ValueError):
            stand.design(
                0.75,
                panels or designs()["split_level"],
                [dict(kind="box", size=[0.1, 0.1, 0.5], center=[0, -0.36, 0.25])],
            )
        for h in [float("nan"), 0.91, 0.619, True]:
            with self.assertRaises(ValueError):
                stand.design(h, designs()["split_level"])

    def test_rigid_elevation(self):
        cfg = {"T_world_base": np.eye(4).tolist(), "intrinsics": [1, 2, 3]}
        cfg["T_world_base"][2][3] = 0.765
        initial = {"xpos": np.zeros((1, 23, 3))}
        moved = stand.configure(
            cfg, initial, stand.design(0.75, designs()["glass_round"])
        )
        self.assertAlmostEqual(moved["T_world_base"][2][3], 0.786)
        self.assertEqual(cfg["T_world_base"][2][3], 0.765)
        self.assertEqual(moved["intrinsics"], cfg["intrinsics"])
        self.assertTrue(np.allclose(initial["xpos"][0, 1:20, 2], 0.021))
        self.assertFalse(initial["xpos"][0, 20:].any())

    def test_shape_and_tray(self):
        req = read(REPO / "examples/studio.json")
        for v in req["objects"].values():
            f, b, c = objects.item(v)
            validate_body("test", b)
            if c:
                self.assertEqual(len(b["colliders"]), 5)
        with self.assertRaises(ValueError):
            objects.item(dict(v, kind="cylinder", size_m=[1, 2, 3]))
        with self.assertRaises(ValueError):
            objects.item(dict(v, kind="mesh"))

    def test_plan_examples_and_scope(self):
        with patch.object(w, "reference", return_value=("x5", "v01")):
            for f in ["studio.json", "studio_adapt.json"]:
                parsed = w.resolve(REPO / "examples" / f)
                self.assertEqual(parsed["stand_height_m"], 0.729)
                self.assertIn(
                    "world" if parsed["mode"] == "create" else "poses", parsed
                )
            with tempfile.TemporaryDirectory() as d:
                p = Path(d) / "source.json"
                for changes in [
                    dict(through="trajectory"),
                    dict(stand_height_m=1),
                    dict(input_mode="demonstration"),
                    dict(poses={"apple": [0, 0, 0]}),
                    dict(stand_height=0.73),
                ]:
                    write(p, dict(read(REPO / "examples/studio_adapt.json"), **changes))
                    with self.assertRaises(ValueError):
                        w.resolve(p)

    def test_adapt_preserves_plate_unless_overridden(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(w, "reference", return_value=("manifest", "native")),
            patch.object(w, "verify"),
        ):
            parent = Path(d) / "prior"
            parent.mkdir()
            write(parent / "release.json", {})
            write(
                parent / "request.json",
                {"task": "apple_transfer", "poses": {}, "stand_height_m": 0.75},
            )
            source = Path(d) / "adapt.json"
            data = read(REPO / "examples/studio_adapt.json")
            data.update(base="prior", poses={})
            write(source, data)
            self.assertEqual(w.resolve(source)["stand_height_m"], 0.75)
            data["stand_height_m"] = 0.72
            write(source, data)
            self.assertEqual(w.resolve(source)["stand_height_m"], 0.72)

    def test_shared_empty_work_dir(self):
        # The CLI allocates work/ before the lounge adapter starts.
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "new"
            (p / "work").mkdir(parents=True)
            with (
                patch.object(
                    supports.Scene, "load", side_effect=RuntimeError("entered loader")
                ),
                self.assertRaisesRegex(RuntimeError, "entered loader"),
            ):
                supports.prepare(p, p, "walnut", {}, {})
            with self.assertRaises(FileExistsError):
                supports.prepare(p, p, "walnut", {}, {})

    def test_rejection_and_change(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            (p / "work/audit").mkdir(parents=True)
            write(p / "work/audit/complete.json", {})
            write(p / "status.json", dict(stage="review_required"))
            write(p / "intent.json", dict(prompt="test"))
            write(p / "checks.json", w.evidence(p))
            write(p / "intent.json", dict(prompt="other"))
            with self.assertRaisesRegex(ValueError, "evidence changed"):
                w.confirm(p)
            with patch.object(w, "confirm", return_value={}):
                w.review(p, "reject", "occlusion")
            self.assertEqual(read(p / "status.json")["stage"], "rejected")
            with self.assertRaises(ValueError):
                w.review(p, "accept", "later")
            self.assertFalse((p / "release.json").exists())

    def test_probes_required(self):
        with self.assertRaises(ValueError):
            settle.validate_probes({"cavities": {}}, {"joints": {}, "cavities": {}})
