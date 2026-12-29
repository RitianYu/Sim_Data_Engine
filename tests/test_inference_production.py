import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from real2sim.inference.archive import _archive
from real2sim.inference.production import pair_groups
from real2sim.labels.export import episode_key
from real2sim.labels.review import privileged_hint


class Production(unittest.TestCase):
    def test_measurements(self):
        old = {
            "right_arm": {"x": 3, "y": 0, "z": 3.8},
            "left_arm": {"x": 0, "y": 0, "z": 3},
        }
        new = {
            "right_arm": {"x": 3.4, "y": 0, "z": 3.6},
            "left_arm": {"x": 0, "y": 0, "z": 3},
        }
        cmd = {"right_arm": {"x": -0.4, "y": 0.2, "z": 7.9}}

        def check(text):
            return privileged_hint(text, cmd, measured_states=(old, new))

        self.assertIsNone(check("The previous move took the right arm forward 0.4 cm."))
        self.assertIsNone(check("The right wrist descended 0.2 cm."))
        for text in (
            "Move the right arm back 0.4 cm.",
            "The right wrist rose 0.2 cm.",
            "The left wrist descended 0.2 cm.",
            "The right wrist moved forward 0.2 cm.",
            "The right wrist descended 0.2 cm. Now shift it left 0.2 cm.",
            "The right wrist descended 0.2 cm and should move 0.4 cm.",
        ):
            self.assertTrue(check(text), text)
        self.assertTrue(privileged_hint("The right wrist descended 0.2 cm.", cmd))
        self.assertTrue(
            privileged_hint(
                "The right wrist descended 0.2 cm.", cmd, measured_states=(None, new)
            )
        )

    def test_verified_cache(self):
        with TemporaryDirectory() as d:
            path = Path(d) / "batch"
            cache = Path(d) / "archive"
            cache.mkdir()
            original = path / "jobs/k/source/packets/0000.json"
            original.parent.mkdir(parents=True)
            original.write_text('{"observation":42}')
            keep = path / "jobs/k/receipt.json"
            keep.write_text("{}")
            report = _archive(path, cache)
            self.assertEqual(report["files"], 1)
            self.assertFalse(original.exists())
            self.assertTrue(keep.exists())
            self.assertEqual(report, _archive(path, cache, True))
            self.assertEqual(original.read_text(), '{"observation":42}')
            original.write_text("changed")
            with self.assertRaises(ValueError):
                _archive(path, cache)
            self.assertEqual(original.read_text(), "changed")

    def test_pairing(self):
        rows = [
            dict(episode=str(i), arm="left" if i % 2 else "right", steps=i % 3 + 6)
            for i in range(53)
        ]
        groups = pair_groups(rows, 10, 31)
        self.assertEqual(
            sorted(int(r["episode"]) for g in groups for r in g), list(range(53))
        )
        self.assertEqual([r["arm"] for r in groups[0]], [r["arm"] for r in groups[1]])
        self.assertEqual(
            [r["steps"] for r in groups[0]], [r["steps"] for r in groups[1]]
        )
        self.assertEqual(episode_key(None, dict(bound_episode_id="E0003")), "E0003")
        with self.assertRaises(ValueError):
            episode_key(None, dict(bound_episode_id="../test"))
