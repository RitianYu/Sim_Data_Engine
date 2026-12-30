"""The user-facing surface must work without any prior run directories."""

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from real2sim.assets.factory import checksum
from real2sim.engine import REPO, read
from real2sim.harness import library, workflow
from real2sim.scenes.support_batch import verify_parent


class ReleaseTests(unittest.TestCase):
    def test_documentation(self):
        paths = [
            *REPO.glob("*.md"),
            *(p for p in (REPO / "docs").rglob("*.md") if "development" not in p.parts),
            *(REPO / ".agents").rglob("SKILL.md"),
        ]
        for path in paths:
            content = path.read_text()
            self.assertEqual(content.count("```") % 2, 0, str(path))
            for target in re.findall(r"\]\(([^) ]+)\)", content):
                if "://" not in target:
                    self.assertTrue(
                        (path.parent / target.split("#")[0]).exists(), (path, target)
                    )
            for target in re.findall(
                r"\b(?:docs|configs|examples)/[\w./-]+\.(?:md|json|py)\b", content
            ):
                self.assertTrue((REPO / target).is_file(), (path, target))

    def test_stable_references(self):
        self.assertNotIn("exp_output", (REPO / "env.sh").read_text())
        for path in (REPO / "examples").glob("*.json"):
            self.assertNotIn("exp_output", path.read_text())
        self.assertEqual(
            read(REPO / "examples/trajectory.json")["scene"], "library:pick100_S011"
        )
        with patch.object(workflow, "reference", return_value=("x5", "parent")):
            request = workflow.resolve(REPO / "examples/sunroom.json")
            self.assertEqual(request["poses"]["blue_mug"][:2], [0.56, 0.125])

    def test_library_names(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(library, "root", return_value=Path(d).resolve()),
        ):
            base = Path(d).resolve()
            (base / "scenes/safe").mkdir(parents=True)
            (base / "scenes/linked").symlink_to(base)
            self.assertEqual(library.scene("library:safe", base), base / "scenes/safe")
            self.assertEqual(library.scene("scenes/safe", base), base / "scenes/safe")
            for value in [
                "library:",
                "library:../safe",
                "library:linked",
                "library:missing",
                None,
            ]:
                with self.assertRaises(ValueError):
                    library.scene(value, base)

    def test_texture_change(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            p = base / "texture.png"
            p.write_bytes(b"before")
            doc = {
                "origin_sha256": "receipt",
                "selected": {"v01": d},
                "files": {str(p): checksum(p)},
            }
            p.write_bytes(b"after")
            with self.assertRaisesRegex(ValueError, "texture changed"):
                verify_parent(base, doc)

    def test_publish_invalid_id_and_missing_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError, "Invalid library"):
                library.publish(Path(d), "../outside", Path(d).parent)
            with self.assertRaises(FileNotFoundError):
                library.publish(Path(d), "unverified", Path(d).parent)


class CommandTests(unittest.TestCase):
    def test_registered_groups(self):
        from real2sim.__main__ import GROUPS, parser

        cli = parser()
        requests = {
            "agent": "route create scene",
            "library": "supports",
            "diagnose": "probe-joints",
            "recipe": "inspect tests/fixtures/recipes/lounge.json",
            "photo": "cycles S041 study --variant base --gpu 0",
            "scan": "select catalog.zip output --count 4",
            "motion": "verify candidate",
            "labels": "verify dataset",
            "inference": "status queue",
            "navigation": "build master config.json --output output",
        }
        self.assertEqual(set(requests), set(GROUPS))
        for group, cmd in requests.items():
            parsed = cli.parse_args([group, *cmd.split()])
            self.assertEqual(parsed.group, group)

    def test_flat_recipe_is_retired(self):
        import contextlib
        import io

        from real2sim.__main__ import parser

        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser().parse_args(["run", "example.json"])

    def test_packaged_scene_requires_valid_name(self):
        # A planned scene may use a registered ID but must resolve it at execution.
        from real2sim.harness import trajectory

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(library, "root", return_value=Path(d).resolve()),
        ):
            req = read(REPO / "examples/trajectory.json")
            with self.assertRaisesRegex(
                ValueError, "Missing independent library scene"
            ):
                trajectory.resolve_request(req, Path(d))

    def test_failed_install_leaves_no_published_scene(self):
        from real2sim.engine import write

        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, REAL2SIM_ASSETS=str(Path(d) / "assets")),
            patch.object(library, "root", return_value=Path(d).resolve() / "lib"),
        ):
            base = Path(d).resolve() / "lib"
            base.mkdir()
            src = base / "source"
            src.mkdir()
            rig = base / "rig"
            write(
                src / "request.json",
                {
                    "base": "lounge_sunroom_001",
                    "x5": str(rig / "x5.json"),
                    "reference": str(rig / "parent"),
                    "evidence": {},
                },
            )
            write(src / "support.json", {"parent": str(rig / "parent")})
            write(src / "checks.json", {"missing.json": "absent"})
            with (
                patch.object(workflow, "verify"),
                patch.object(
                    workflow,
                    "reference",
                    return_value=(rig / "x5.json", rig / "parent"),
                ),
            ):
                with self.assertRaisesRegex(ValueError, "outside managed assets"):
                    library.publish(src, "blocked", Path(d) / "assets/archive")
                with self.assertRaises(FileNotFoundError):
                    library.publish(src, "incomplete", Path(d) / "output")
            self.assertEqual(list((Path(d) / "output").iterdir()), [])
