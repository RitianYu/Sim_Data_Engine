"""Navigation routing, strict configuration and diagnostic release boundary."""

import os
import subprocess
import tempfile
import unittest
import importlib.util
from pathlib import Path
from unittest.mock import patch

import numpy as np

from real2sim import engine
from real2sim.__main__ import parser
from real2sim.harness import tools, visual
from real2sim.navigation import workflow
from real2sim.navigation.config import (
    COLLISION_CONTRACT,
    CYLINDER_SIDES,
    SOLE_CLEARANCE_M,
    validate,
)


class NavigationTests(unittest.TestCase):
    def config(self):
        return engine.read(engine.REPO / "examples/navigation.json")

    def test_route_and_cli(self):
        route = tools.route("create", "scene", reference="posed", simulator="habitat")
        self.assertIn(".agents/skills/r2s-calibrated/SKILL.md", route)
        self.assertIn(".agents/skills/r2s-navigation/SKILL.md", route)
        for skill in route:
            self.assertTrue((engine.REPO / skill).is_file())
        with self.assertRaises(ValueError):
            tools.route("create", "trajectory", simulator="habitat")
        self.assertIn(
            ".agents/skills/r2s-physics/SKILL.md", tools.route("create", "scene")
        )
        args = parser().parse_args(
            ["navigation", "build", "master", "config", "--output", "out"]
        )
        self.assertEqual(args.action, "build")
        self.assertEqual(args.source, Path("master"))

    def test_config(self):
        self.assertEqual(validate(self.config()), self.config())
        for changes in (
            {"agent_radius_m": 0},
            {"sensor_height_m": 2},
            {"resolution": [480, 0]},
            {"routes": []},
            {"routes": [{"start": [0, 0, 0], "goal": [0, 0, 0]}]},
            {"agent_height_m": float("nan")},
            {"navmesh_clearance_margin_m": -0.01},
            {"extra": 1},
            {"allowed_overlaps": [{"objects": ["a", "a"], "reason": "joint"}]},
            {"allowed_overlaps": [{"objects": ["a", "b"], "reason": ""}]},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(dict(self.config(), **changes))

    @unittest.skipUnless(
        os.environ.get("R2S_HABITAT_PY"), "Habitat runtime not configured"
    )
    def test_runtime_preserves_uniform_rgb(self):
        python = Path(os.environ["R2S_HABITAT_PY"])
        self.assertTrue(python.is_absolute() and python.is_file())
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "wall.png"
            subprocess.run(
                [
                    str(python),
                    "-c",
                    """import sys
from pathlib import Path
import numpy as np
from PIL import Image
from real2sim.backends.habitat.runtime import save_rgb

rgb = np.full((20, 24, 4), [30, 60, 90, 255], dtype=np.uint8)
output = Path(sys.argv[1])
save_rgb({'rgb': rgb}, output, {'resolution': [20, 24]})
with Image.open(output) as image:
    assert np.array_equal(np.asarray(image), rgb[:, :, :3])
try:
    save_rgb({'rgb': rgb.astype(float)}, output, {'resolution': [20, 24]})
except ValueError:
    pass
else:
    raise AssertionError('Malformed RGB accepted')
""",
                    str(output),
                ],
                cwd=engine.REPO / "src",
                env=dict(os.environ, PYTHONPATH=str(engine.REPO / "src")),
                check=True,
                capture_output=True,
                timeout=60,
            )

    def test_diagnostic_cannot_be_reviewed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            engine.write(folder / "navigation.json", {"mode": "diagnostic"})
            engine.write(folder / "status.json", {"stage": "diagnostic"})
            with self.assertRaises(ValueError):
                visual.form(folder)
            with self.assertRaises(ValueError):
                visual.sign(folder, "accept", "test", None)
            with self.assertRaises(ValueError):
                visual.verify(folder)

    def test_release_invalidates_changed_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = {"master": tmp, "artist": "author", "requirements": ["door"]}
            config = dict(
                self.config(), routes=[{"start": [0, 0, 0], "goal": [0.25, 0, 0]}]
            )
            start = {"position": [0, 0, 0]}
            goal = {"position": [0.25, 0, 0]}
            engine.write(
                folder / "navigation.json",
                {
                    "mode": "master",
                    "master": tmp,
                    "source": source,
                    "collision_contract": COLLISION_CONTRACT,
                },
            )
            engine.write(folder / "config.json", config)
            engine.write(folder / "status.json", {"stage": "review_required"})
            (folder / "rgb").mkdir()
            images = [f"route_000_{name}.png" for name in ("start", "step", "goal")]
            engine.write(
                folder / "navigation_checks.json",
                {
                    "passed": True,
                    "navmesh_settings": {
                        "agent_radius": config["agent_radius_m"]
                        + config["navmesh_clearance_margin_m"]
                    },
                    "navmesh_geometry": {"vertices": 3, "triangles": 1},
                    "routes": [
                        {
                            "requested": config["routes"][0],
                            "images": images,
                            "collided": False,
                            "path": [start["position"], goal["position"]],
                            "start": start,
                            "goal": goal,
                            "goal_error_m": 0.0,
                            "replay_passed": True,
                            "replay": [
                                {
                                    "action": "move_forward",
                                    "amount": 0.25,
                                    "before": start,
                                    "after": goal,
                                    "collided": False,
                                }
                            ],
                        }
                    ],
                },
            )
            np.savez_compressed(
                folder / "navmesh_geometry.npz",
                vertices=[[0, 0, 0], [1, 0, 0], [0, 0, 1]],
                triangles=[[0, 1, 2]],
            )
            engine.write(
                folder / "collision_checks.json",
                {
                    "contract": COLLISION_CONTRACT,
                    "passed": True,
                    "static": {
                        "passed": True,
                        "mesh_nodes": [{"name": "floor"}],
                        "intersections": [],
                    },
                    "navmesh": {
                        "passed": True,
                        "triangles_checked": 1,
                        "intersections": [],
                    },
                    "swept": {
                        "passed": True,
                        "body": {
                            "radius_m": config["agent_radius_m"],
                            "height_m": config["agent_height_m"],
                            "sole_clearance_m": SOLE_CLEARANCE_M,
                            "circumscribed_polygon_sides": CYLINDER_SIDES,
                        },
                        "routes": [
                            {
                                "route": 0,
                                "passed": True,
                                "planned_segments_checked": 1,
                                "executed_segments_checked": 1,
                                "intersections": [],
                            }
                        ],
                    },
                },
            )
            for name in [
                "scene.glb",
                "scene.stage_config.json",
                "scene.navmesh",
                *("rgb/" + n for n in images),
            ]:
                (folder / name).write_bytes(b"fixture")
            engine.write(
                folder / "checks.json", engine.digest(folder, workflow.files(folder))
            )
            # The source master review is exercised by the existing visual harness tests.
            with patch.object(workflow, "source", return_value=source):
                critique = visual.form(folder)
                critique["reviewer"] = "reviewer"
                critique["limitations"] = "test fixture"
                for group in ("views", "requirements", "inspection"):
                    for row in critique[group].values():
                        row.update(finding="test", **{"pass": True})
                        if group == "requirements":
                            row["view"] = images[0]
                critique_path = folder / "critique.json"
                engine.write(critique_path, critique)
                result = visual.sign(folder, "accept", "test", critique_path)
                self.assertTrue(result["navigation_verified"])
                self.assertTrue(result["collision_verified"])
                self.assertFalse(result["task_verified"])
                checks = engine.read(folder / "collision_checks.json")
                engine.write(
                    folder / "collision_checks.json", dict(checks, changed=True)
                )
                with self.assertRaisesRegex(
                    ValueError, "Changed navigation scene evidence"
                ):
                    visual.verify(folder)
                engine.write(folder / "collision_checks.json", checks)
                (folder / "scene.navmesh").write_bytes(b"changed")
                with self.assertRaisesRegex(
                    ValueError, "Changed navigation scene evidence"
                ):
                    visual.verify(folder)

    def test_legacy_scene_needs_collision_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            engine.write(folder / "navigation.json", {"mode": "master"})
            with self.assertRaisesRegex(
                ValueError, "lacks the current collision audit"
            ):
                workflow.files(folder)


@unittest.skipUnless(
    all(
        importlib.util.find_spec(name)
        for name in ("trimesh", "fcl", "rtree", "manifold3d")
    ),
    "Navigation geometry dependencies not installed",
)
class CollisionTests(unittest.TestCase):
    def test_touch_overlap_and_containment(self):
        import trimesh
        from real2sim.navigation.collision import SceneGeometry

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.glb"
            for offset, size, expected in (
                (1.0, 1.0, True),
                (0.9, 1.0, False),
                (0.1, 0.1, False),
            ):
                scene = trimesh.Scene()
                a = trimesh.creation.box()
                b = trimesh.creation.box(extents=[size] * 3)
                b.apply_translation([offset, 0, 0])
                rotation = trimesh.transformations.rotation_matrix(np.pi / 4, [0, 0, 1])
                a.apply_transform(rotation)
                b.apply_transform(rotation)
                scene.add_geometry(a, node_name="A")
                scene.add_geometry(b, node_name="B")
                scene.export(path)
                geometry = SceneGeometry(path)
                report = geometry.static_audit({})
                self.assertEqual(report["passed"], expected)
                if not expected:
                    hit = report["intersections"][0]
                    self.assertGreater(hit["intersection_volume_m3"], 0)
                    if size < 1:
                        self.assertEqual(hit["kind"], "solid_containment")
                    self.assertTrue(
                        geometry.static_audit(
                            {
                                "allowed_overlaps": [
                                    {"objects": ["A", "B"], "reason": "test joint"}
                                ]
                            }
                        )["passed"]
                    )

    def test_continuous_sweep_and_navmesh_triangle(self):
        import trimesh
        from real2sim.navigation.collision import SceneGeometry

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.glb"
            scene = trimesh.Scene()
            floor = trimesh.creation.box(extents=[6, 0.2, 6])
            floor.apply_translation([0, -0.1, 0])
            scene.add_geometry(floor, node_name="Floor")
            post = trimesh.creation.box(extents=[0.01, 0.1, 0.02])
            post.apply_translation([0, 1.4, 0])
            scene.add_geometry(post, node_name="ThinObstacle")
            ceiling = trimesh.creation.box(extents=[6, 0.1, 6])
            ceiling.apply_translation([0, 2.0, 0])
            scene.add_geometry(ceiling, node_name="Ceiling")
            scene.export(path)
            geometry = SceneGeometry(path)
            config = {"agent_radius_m": 0.18, "agent_height_m": 1.5}
            self.assertTrue(geometry.static_audit({})["passed"])
            start, end = [-1, 0, 0], [1, 0, 0]
            for point in (start, end):
                self.assertEqual(geometry.sweep(point, point, config), [])
            self.assertEqual(
                [hit["object"] for hit in geometry.sweep(start, end, config)],
                ["ThinObstacle"],
            )
            self.assertEqual(geometry.sweep([-1, 0, 1], [1, 0, 1], config), [])
            report = geometry.navmesh_audit(
                np.array([start, end, [0, 0, 1]]), np.array([[0, 1, 2]]), config
            )
            self.assertFalse(report["passed"])
            self.assertEqual(report["triangles_checked"], 1)
            self.assertEqual(report["intersections"][0]["object"], "ThinObstacle")
