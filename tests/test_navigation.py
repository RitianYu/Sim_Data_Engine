"""Navigation routing, strict configuration and diagnostic release boundary."""

import os
import subprocess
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
