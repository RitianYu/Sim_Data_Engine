"""A clean checkout works without site data and enforces a manifest-sized cohort."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from real2sim.engine import REPO
from real2sim.geometry.batch import cohort, validate_inputs
from real2sim.geometry.fleet import perform


class ReleaseTests(unittest.TestCase):
    def test_variable_size_rejects_incomplete_sets(self):
        rows = {f"S{i}": {"expected": {"a": True, "b": False}} for i in range(3)}
        self.assertEqual(cohort(rows), {"scenes": 3, "objects": 6, "targets": 3})
        with patch("real2sim.geometry.batch.catalog", return_value=rows):
            self.assertEqual(validate_inputs(None, rows), cohort(rows))
            for changed in (
                {},
                {"S1": rows["S1"]},
                {**rows, "S1": {"expected": {"a": False, "b": True}}},
            ):
                with self.assertRaises(ValueError):
                    validate_inputs(None, changed)
        for empty in ({}, {"S9": {"expected": {"x": False}}}):
            with self.assertRaises(ValueError):
                cohort(empty)

    def test_shard_coverage(self):
        work = [{"scene": str(i), "id": "a" + str(i)} for i in range(11)]
        for hosts in (1, 3):
            with (
                tempfile.TemporaryDirectory() as d,
                patch("real2sim.geometry.release.seal") as seal,
            ):
                root = Path(d)

                def mark(_, key, folder):
                    (folder / "seal.json").write_text('{"status":"sealed"}')

                seal.side_effect = mark
                for index in range(1, hosts + 1):
                    perform(root, "seal", index, 1, "sample", work, hosts)
                self.assertCountEqual(
                    [call.args[1] for call in seal.call_args_list],
                    [j["scene"] for j in work],
                )
                self.assertEqual(
                    len(list(root.glob("sample/*/outcome.json"))), len(work)
                )
                with self.assertRaises(ValueError):
                    perform(root, "seal", hosts + 1, 1, "invalid", work, hosts)

    def test_motion_scene_handles(self):
        from real2sim.__main__ import parser
        from real2sim.motion.cli import execute

        for verb, extra in [
            ("candidates", ["--operation", "pick.json"]),
            ("run", ["--output", "out", "--gpus", "0", "1"]),
            ("diversify", ["--output", "out", "--gpus", "0", "1", "--variants", "0"]),
        ]:
            args = parser().parse_args(["motion", verb, "library:sample", *extra])
            with patch(
                "real2sim.harness.library.scene", side_effect=ValueError("lookup")
            ) as resolve:
                with self.assertRaisesRegex(ValueError, "lookup"):
                    execute(args)
                resolve.assert_called_once_with("library:sample", Path.cwd())

    def test_router_without_site_or_assets(self):
        for args in (["tools"], ["route", "adapt", "scene"]):
            subprocess.run(
                [sys.executable, "-P", "-m", "real2sim", "agent", *args],
                cwd=REPO,
                env={"PYTHONPATH": str(REPO / "src"), "PYTHONDONTWRITEBYTECODE": "1"},
                check=True,
                capture_output=True,
            )

    def test_unconfigured_and_malformed_profiles(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "configs").mkdir()
            for script in ("env.sh", "r2s.sh"):
                (base / script).write_bytes((REPO / script).read_bytes())

            def run(*args):
                return subprocess.run(
                    ["/bin/bash", str(base / "r2s.sh"), *args],
                    env={"PATH": "/bin:/usr/bin"},
                    capture_output=True,
                    text=True,
                    check=False,
                )

            self.assertEqual(run("--help").returncode, 0)
            result = run("agent", "doctor")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("environment.local.env", result.stderr)
            marker = base / "unsafe"
            profile = base / "configs/environment.local.env"
            profile.write_text(f"SIM_PY=$(touch {marker})\n")
            self.assertNotEqual(run("agent", "doctor").returncode, 0)
            self.assertFalse(marker.exists())

    def test_pose_edit_reuses_parent_asset_not_support(self):
        import json
        from real2sim.harness.objects import inherited_bodies, factory

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "scene").mkdir()
            obj = {"pose": [0, 0, 0], "size_m": [0.1, 0.2, 0.3]}
            body = {"colliders": [{"shape": "convex"}]}
            for name, data in {
                "release.json": {"accepted": True},
                "request.json": {"objects": {"fruit": obj}},
                "scene_spec.json": {"instances": {"fruit": {"asset_id": "mesh"}}},
                "scene/physics_spec.json": {"assets": {"mesh": body, "table": {}}},
            }.items():
                (base / name).write_text(json.dumps(data))
            req = dict(
                mode="adapt",
                base=tmp,
                objects={"fruit": dict(obj, pose=[1, 0, 1])},
                parent_receipt=factory.checksum(base / "release.json"),
            )
            self.assertEqual(inherited_bodies(req), {"fruit": body})
            req["objects"]["fruit"]["size_m"] = [1, 1, 1]
            with self.assertRaisesRegex(ValueError, "pose changes"):
                inherited_bodies(req)
            (base / "release.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "Changed parent"):
                inherited_bodies(req)

    def test_fitted_hulls_use_whole_object_width(self):
        from real2sim.grasp.affordance import describe, local_regions
        from real2sim.schemas.scene import validate_body

        hull = dict(
            id="a",
            shape="convex",
            size_m=[0.01, 0.01, 0.01],
            pos_m=[-0.02, 0, 0],
            quat_wxyz=[1, 0, 0, 0],
            vertices_m=[[0, 0, 0], [0.02, 0, 0], [0, 0.02, 0], [0, 0, 0.02]],
            faces=[[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
        )
        physics = dict(
            body="dynamic",
            colliders=[hull, dict(hull, id="b", pos_m=[0.02, 0, 0])],
            mass_kg=0.1,
            com_m=[0, 0, 0],
            diagonal_inertia_kg_m2=[0.01] * 3,
            material=dict(static_friction=0.5, dynamic_friction=0.4, restitution=0.2),
            sources=dict(
                mass_kg="estimated",
                com_m="estimated",
                material="estimated",
                diagonal_inertia_kg_m2="derived",
                colliders="geometry_fit_slabs_x+sole",
            ),
        )
        validate_body("pair", physics)
        profile = describe("pair", {}, physics)
        self.assertAlmostEqual(local_regions(profile, "envelope-x")[0]["span_m"], 0.06)
        self.assertAlmostEqual(local_regions(profile, "envelope-y")[0]["span_m"], 0.02)
        hull["faces"][0][0] = -1
        with self.assertRaisesRegex(ValueError, "invalid convex"):
            validate_body("pair", physics)
