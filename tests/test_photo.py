"""Independent visual experiment contract tests. No GPU needed."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from real2sim.commands.photo import execute, printed_stock, validate_profile
from real2sim.engine import read, write
from real2sim.harness.photo import CRITERIA, check_x5, groups, rating


class StudyTests(TestCase):
    def test_review(self):
        self.assertIsNone(rating({})["score"])
        review = {
            "scores": {k: 9 for k in CRITERIA},
            "evidence": ["paired"],
            "independent": True,
            "blockers": [],
        }
        self.assertEqual(rating(review), {"score": 90.0, "status": "pass"})
        self.assertEqual(
            rating(dict(review, blockers=["reflection"]))["status"], "review"
        )
        self.assertEqual(rating(dict(review, independent=False))["status"], "review")
        review["scores"]["consistency"] = 7
        self.assertEqual(rating(review)["status"], "review")
        with self.assertRaises(ValueError):
            rating({"scores": {"camera": 10}})

    def test_bad_component(self):
        validate_profile({"micro": {"bottle": "dew"}}, ["bottle"], "detail")
        for bad in (
            {},
            {"views": {"../other": []}},
            {"micro": {"absent": "foam"}},
            {"labels": [{"target": "unknown"}]},
            {"shade": "sash", "strength": 8},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_profile(bad, ["bottle"], "detail")

    def test_outside_output(self):
        with self.assertRaises(ValueError):
            execute(SimpleNamespace(output=Path("/tmp/wrong")))

    def test_artwork(self):
        with TemporaryDirectory() as folder:
            dest = Path(folder)
            printed_stock([{"lines": ["Order 12", "Tea"]}], dest)
            self.assertGreater((dest / "print0.png").stat().st_size, 1000)

    @patch("real2sim.harness.photo.root", return_value=Path("/library"))
    @patch(
        "real2sim.harness.photo.catalog",
        return_value={"S016": {"id": "S016", "source": "test"}},
    )
    def test_matching(self, lookup, root):
        with TemporaryDirectory() as folder:
            args = SimpleNamespace(scenes=["S016"])
            for tag in ("base", "surface", "detail"):
                parent = Path(folder, tag)
                setattr(args, tag, parent)
                study = parent / "S016"
                study.mkdir(parents=True)
                write(
                    study / "study.json",
                    {
                        "id": "S016",
                        "source": "test",
                        "variant": tag,
                        "width": 1600,
                        "samples": 96,
                        "profile": {},
                    },
                )
                write(
                    study / "capture.json",
                    {"centers": {"a": [0, 1, 2]}, "views": {"wide": 1, "close": 2}},
                )
            self.assertEqual(len(groups(args)["S016"]), 3)
            with self.assertRaisesRegex(ValueError, "Incomplete X5"):
                check_x5(study, ["rear"])
            shot = read(study / "capture.json")
            shot["views"]["close"] = 3
            write(study / "capture.json", shot)
            with self.assertRaisesRegex(ValueError, "mismatch"):
                groups(args)
            args.scenes.append("S016")
            with self.assertRaisesRegex(ValueError, "distinct"):
                groups(args)

    def test_missing_or_changed_print(self):
        from real2sim.harness.photo import check_finishes

        with TemporaryDirectory() as folder:
            d = Path(folder)
            cfg = {"expected": {"cup": True}, "profile": {"labels": [{}]}}
            record = {"finishes": {"ink": "paper"}, "extras": {"cup": 1}}
            (d / "study.blend").touch()
            (d / "finish_cup.usdc").touch()
            (d / "textures").mkdir()
            (d / "print0.png").write_bytes(b"original")
            texture = d / "textures" / "print0.png"
            for value in (None, b"other"):
                if value:
                    texture.write_bytes(value)
                with self.assertRaisesRegex(ValueError, "texture"):
                    check_finishes(d, cfg, record)
            texture.write_bytes(b"original")
            check_finishes(d, cfg, record)
            (d / "finish_cup.usdc").unlink()
            with self.assertRaisesRegex(ValueError, "USD finish"):
                check_finishes(d, cfg, record)

    def test_wrong_inspection_pose(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            worker = path / "work" / "x5"
            worker.mkdir(parents=True)
            (worker / "exit").write_text("0")
            write(worker / "complete.json", {"poses": ["registered"]})
            with self.assertRaisesRegex(ValueError, "coverage"):
                check_x5(path, ["registered"])
