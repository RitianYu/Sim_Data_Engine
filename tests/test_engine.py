"""Fast contract tests for inputs, gates, sharding and kinematics."""

import json
import tempfile
import unittest
from pathlib import Path

import imageio_ffmpeg as ff
import numpy as np
from PIL import Image

from real2sim.dataset import images
from real2sim.engine import ranges
from real2sim.inputs.request import INPUT_MODES, load_request
from real2sim.robots.kinematics import forward
from real2sim.tasks import plugin
from real2sim.tasks.kitchen import recipe
from real2sim.tasks.kitchen.feedback import gate


class Contracts(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory()
        self.p = Path(self.sandbox.name)
        self.raw = dict(
            version=2,
            input_mode="prompt",
            task="tomato_in_bowl",
            prompt="番茄放入碗中",
            mode="create",
        )

    def tearDown(self):
        self.sandbox.cleanup()

    def request(self, **fields):
        f = self.p / "input.json"
        f.write_text(json.dumps({**self.raw, **fields}))
        return load_request(f)

    def test_media(self):
        im = Image.new("RGB", (32, 32), "red")
        im.save(self.p / "ref.png")
        out = ff.write_frames(
            str(self.p / "demo.mp4"), (32, 32), fps=25, codec="libx264"
        )
        out.send(None)
        try:
            for _ in range(3):
                out.send(im.tobytes())
        finally:
            out.close()
        np.savez(self.p / "eef.npz", pose=np.zeros((3, 2, 7)))
        self.assertEqual(
            recipe.resolve(self.request()).spec["provider"], "kitchen_template"
        )
        self.assertEqual(INPUT_MODES, ("prompt", "demonstration"))
        for mode, extra in [
            ("prompt", {}),
            (
                "demonstration",
                {"demonstrator": "human", "annotations": {"hands": "eef.npz"}},
            ),
            (
                "demonstration",
                {"demonstrator": "robot", "annotations": {"eef": "eef.npz"}},
            ),
        ]:
            fields = dict(
                input_mode=mode, images=["ref.png"], videos=["demo.mp4"], **extra
            )
            req = self.request(**fields)
            for media in ("images", "videos"):
                self.assertEqual(req["media_info"][media][0]["size_wh"], [32, 32])
            with self.assertRaises(NotImplementedError):
                recipe.resolve(req)
            (self.p / "obs.json").write_text(
                json.dumps(
                    dict(
                        source="demo.mp4",
                        frame="world_xy_m",
                        objects={"tomato_A": [0.168, -0.113], "bowl": [-0.067, -0.18]},
                    )
                )
            )
            bundle = recipe.resolve(self.request(**fields, scene_evidence="obs.json"))
            self.assertEqual(
                bundle.instances["tomato_A"]["position_m"][:2], [0.168, -0.113]
            )
            if mode == "demonstration":
                self.assertEqual(bundle.spec["demonstration_policy"], "motion_guided")
                recipe.prepare(bundle, self.p)
                with self.assertRaisesRegex(NotImplementedError, "TCP"):
                    recipe.commands(bundle, self.p, self.p)
        rgb = self.request(
            input_mode="demonstration", demonstrator="robot", videos=["demo.mp4"]
        )
        self.assertEqual(rgb["annotations"], {})
        self.assertNotIn("motion_reference", rgb)
        with self.assertRaises(ValueError):
            self.request(input_mode="demonstration", demonstrator="robot")
        with self.assertRaises(ValueError):
            self.request(annotations={"eef": "eef.npz"})
        with self.assertRaises(NotImplementedError):
            self.request(
                images=["ref.png"], reference_generation={"enabled": True, "count": 2}
            )

    def test_rejections(self):
        for bad in (
            dict(mode="lidar"),
            dict(input_mode="lidar"),
            dict(prompt=" "),
            dict(media="x"),
            dict(input_mode="image"),
            dict(other=3),
            dict(version=1),
        ):
            with self.assertRaises(ValueError):
                self.request(**bad)
        with self.assertRaises(ValueError):
            plugin("../other", "recipe")
        with self.assertRaises(ValueError):
            recipe.resolve(self.request(prompt="把杯子放到桌上"))
        with self.assertRaises(FileNotFoundError):
            self.request(videos=["missing"])
        (self.p / "bad.png").write_text("bad")
        with self.assertRaises(OSError):
            self.request(images=["bad.png"])

    def test_recipe_and_fk(self):
        spec = recipe.resolve(self.request())
        recipe.prepare(spec, self.p)
        recipe.commands(spec, self.p, self.p)
        config = json.loads((self.p / "calibration.json").read_text())
        with np.load(self.p / "commands.npz") as data:
            self.assertEqual(data["ctrl"].shape, (4001, 16))
            _, tcp = forward(data["ctrl"], config["T_base_arm_mount"])
            self.assertEqual(tcp.shape, (4001, 2, 4, 4))
            np.testing.assert_allclose(
                (np.asarray(config["T_world_base"]) @ tcp[0])[:, :3, 3],
                [[-0.252, -0.222, 0.925], [0.253, -0.218, 0.929]],
                atol=1e-6,
            )

    def test_abort(self):
        names = ["tomato_A", "bowl"]
        initial = np.zeros((2, 7))
        pose = initial.copy()
        contacts = {
            name + "|tomato_A": np.ones(1751) for name in ["right_link7", "right_link8"]
        }
        self.assertFalse(gate(1750, names, pose, initial, contacts)["allow"])
        pose[1, 0] = 0.084
        self.assertTrue(gate(1750, names, pose, initial, contacts)["allow"])
        self.assertFalse(gate(1750, names, pose, initial, {})["allow"])
        self.assertIsNone(gate(1749, names, pose, initial, contacts))

    def test_shards(self):
        for n in (1, 2, 3, 4, 8):
            self.assertEqual(
                [i for a, b in ranges(201, n) for i in range(a, b)], list(range(201))
            )
        with self.assertRaises(ValueError):
            ranges(2, 3)

    def test_missing_render(self):
        (self.p / "render.json").write_text('{"jobs":[],"results":[]}')
        with self.assertRaisesRegex(ValueError, "coverage"):
            images(self.p, {"t": [0]})


if __name__ == "__main__":
    unittest.main()
