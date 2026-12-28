"""Fast visual contract tests. No Blender, Kit or GPU needed."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from real2sim import engine, visual
from real2sim.inputs.request import load_request
from real2sim.robots.x5 import CAMERAS
from real2sim.tasks import plugin


class LoungeDesign(unittest.TestCase):
    def setUp(self):
        self.request = load_request(Path(__file__).parents[1] / "tests/fixtures/recipes/lounge.json")
        self.recipe = plugin(self.request["task"], "recipe")
        self.bundle = self.recipe.resolve(self.request)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        engine.write(self.folder / "request.json", self.request)

    def test_inventory(self):
        b = self.bundle
        self.assertEqual(b.geometry("table")["size_m"][:2], [1.5, 1])
        self.assertEqual(b.spec["target"], "apple")
        self.assertEqual(b.spec["container"], "empty_bowl")
        for k in ("empty_bowl", "fruit_bowl"):
            self.assertEqual(b.geometry(k)["diameter_m"], 0.2)
        contents = lambda k: sorted(
            n for n, o in b.instances.items() if o["support"] == k
        )
        self.assertEqual(contents("fruit_bowl"), ["apple", "pear"])
        self.assertEqual(contents("empty_bowl"), [])
        self.assertEqual(contents("pencil_cup"), ["pencil_1", "pencil_2", "pencil_3"])

    def test_visual_endpoint_isolated(self):
        with (
            patch.object(engine, "model") as build,
            patch.object(engine, "validate_scene") as physics,
            patch.object(visual, "preview") as render,
        ):
            for endpoint in ("trajectory", "dataset"):
                with self.assertRaises(NotImplementedError):
                    engine.advance(self.folder, [1], endpoint, resume=False)
            build.assert_not_called()
            engine.advance(
                self.folder, [2], "visual", resume=False, preview_quality="draft"
            )
            render.assert_called_once_with(self.folder, 2, "draft")
            physics.assert_not_called()
            engine.advance(self.folder, [2], "scene", resume=False)
            physics.assert_called_once_with(self.folder, 2)

    def test_no_implicit_media_template(self):
        with self.assertRaises(NotImplementedError):
            self.recipe.resolve(dict(self.request, videos=["unregistered.mp4"]))
        with self.assertRaises(ValueError):
            self.recipe.resolve(dict(self.request, prompt="书房场景"))

    def evidence(self):
        (self.folder / "work").mkdir()
        (self.folder / "work/visual.json").write_text("{}")
        p = self.folder / "preview"
        p.mkdir()
        images = {}
        for name in ("review_room", *CAMERAS):
            frame = Image.new("RGB", (640, 480), "gray")
            frame.paste("navy", (0, 0, 200, 200))
            frame.save(p / (name + ".png"))
            images[name] = {
                "role": "sensor" if name in CAMERAS else "design",
                "size_wh": [640, 480],
                "visibility": {"first_hits": {"apple": 30, "empty_bowl": 40}},
            }
        engine.write(
            p / "settings.json", dict(engine="CYCLES", quality="draft", images=images)
        )
        engine.write(self.folder / "status.json", {"stage": "visual_review"})
        patcher = patch.object(visual, "checked_scene", return_value=self.bundle)
        self.addCleanup(patcher.stop)
        patcher.start()
        hook = patch.object(self.recipe, "inspect_visual", return_value={})
        self.addCleanup(hook.stop)
        hook.start()
        engine.write(p / "checks.json", visual.validate_preview(self.folder))
        return p

    def test_review_detects_change(self):
        p = self.evidence()
        with patch("builtins.print"):
            visual.review(self.folder, "accept", "Visible from the head camera")
        self.assertEqual(visual.verify_visual(self.folder)["decision"], "accept")
        self.assertFalse((self.folder / "manifest.json").exists())
        (p / "cam_head.png").write_bytes(b"stale")
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            visual.verify_visual(self.folder)

    def test_revision_cannot_be_published_or_relabelled(self):
        self.evidence()
        with patch("builtins.print"):
            visual.review(self.folder, "revise", "Occluded fruit")
        with self.assertRaisesRegex(ValueError, "No visual acceptance"):
            visual.verify_visual(self.folder)
        with self.assertRaisesRegex(ValueError, "pending review"):
            visual.review(self.folder, "accept", "unchanged")

    def test_missing_camera_and_occluded_target(self):
        p = self.evidence()
        settings = json.loads((p / "settings.json").read_text())
        head = settings["images"]["cam_head"]
        head["visibility"]["first_hits"]["apple"] = 0
        engine.write(p / "settings.json", settings)
        with self.assertRaisesRegex(ValueError, "not visible"):
            visual.validate_preview(self.folder)
        del settings["images"]["cam_left_wrist"]
        engine.write(p / "settings.json", settings)
        with self.assertRaisesRegex(ValueError, "Missing review"):
            visual.validate_preview(self.folder)
