"""A synthetic test pair exercises the input contract without remote photo assets."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from real2sim.engine import read, write
from real2sim.inputs.request import load_request
from real2sim.tasks import plugin
from real2sim.viewer.comparison import matched_settings


class ReferenceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.text = Path(__file__).resolve().parents[1] / "tests/fixtures/recipes/lounge.json"
        self.raw = read(self.text)
        self.recipe = plugin(self.raw["task"], "recipe")
        for file, color in [
            ("source.png", (66, 77, 90)),
            ("edit.png", (120, 135, 150)),
        ]:
            Image.new("RGB", (1100, 720), color).save(self.root / file)
        (self.root / "edit.txt").write_text("fixture")
        digests = {
            name: sha256((self.root / name).read_bytes()).hexdigest()
            for name in ["edit.txt", "source.png", "edit.png"]
        }
        write(
            self.root / "ref.json",
            dict(
                kind="authored_visual_reference",
                design="sunroom",
                photograph="source.png",
                source="edit.png",
                generation_prompt="edit.txt",
                sha256=digests,
                generator="GPT Image",
                page="https://example.org/test",
            ),
        )
        self.raw.update(images=["source.png", "edit.png"], scene_evidence="ref.json")
        write(self.root / "r.json", self.raw)
        self.request = load_request(self.root / "r.json")

    def test_appearance_only(self):
        plain = self.recipe.resolve(load_request(self.text))
        pair = self.recipe.resolve(self.request)
        self.assertNotIn("style_reference", plain.spec)
        self.assertEqual(plain.instances, pair.instances)
        self.assertEqual(plain.spec["instruction"], pair.spec["instruction"])
        self.assertEqual(
            pair.spec["style_reference"]["samples_srgb"]["wall"],
            [[66, 77, 90], [120, 135, 150]],
        )

    def test_unregistered_and_swapped_images(self):
        request = deepcopy(self.request)
        del request["scene_evidence"]
        with self.assertRaises(NotImplementedError):
            self.recipe.resolve(request)
        self.request["images"].reverse()
        with self.assertRaisesRegex(ValueError, "in order"):
            self.recipe.resolve(self.request)

    def test_changed_input(self):
        for name in ("source.png", "edit.png", "edit.txt"):
            with self.subTest(name=name):
                file = self.root / name
                original = file.read_bytes()
                file.write_bytes(b"modified")
                with self.assertRaisesRegex(ValueError, "Changed reference"):
                    self.recipe.resolve(self.request)
                file.write_bytes(original)

    def test_controlled_view(self):
        view = dict(
            role="sensor",
            lens_mm=24,
            spp_limit=48,
            size_wh=[640, 480],
            world_from_camera_gl=[1],
            visibility={"grid": [160, 120]},
            seconds=1,
        )
        a = dict(quality="final", images=dict(cam_head=view))
        b = deepcopy(a)
        b["images"]["cam_head"]["seconds"] = 4
        matched_settings(a, b)
        for key in (
            "world_from_camera_gl",
            "spp_limit",
            "lens_mm",
            "size_wh",
            "visibility",
        ):
            other = deepcopy(b)
            other["images"]["cam_head"][key] = None
            with self.assertRaisesRegex(ValueError, "Changed"):
                matched_settings(a, other)
        with self.assertRaises(ValueError):
            matched_settings(a, dict(b, quality="draft"))
