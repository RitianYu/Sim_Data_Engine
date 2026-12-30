"""Navigation routing, strict configuration and diagnostic release boundary."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from real2sim import engine
from real2sim.__main__ import parser
from real2sim.harness import tools, visual
from real2sim.navigation import workflow
from real2sim.navigation.config import validate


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
            {"extra": 1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate(dict(self.config(), **changes))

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
            engine.write(
                folder / "navigation.json",
                {"mode": "master", "master": tmp, "source": source},
            )
            engine.write(folder / "config.json", self.config())
            engine.write(folder / "status.json", {"stage": "review_required"})
            (folder / "rgb").mkdir()
            images = [f"route_000_{name}.png" for name in ("start", "step", "goal")]
            engine.write(
                folder / "navigation_checks.json",
                {
                    "passed": True,
                    "routes": [
                        {
                            "requested": self.config()["routes"][0],
                            "images": images,
                            "collided": False,
                        }
                    ],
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
                self.assertFalse(result["task_verified"])
                (folder / "scene.navmesh").write_bytes(b"changed")
                with self.assertRaisesRegex(
                    ValueError, "Changed navigation scene evidence"
                ):
                    visual.verify(folder)
