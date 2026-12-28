"""Production entry points must never select a historical or incomplete build."""

import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from real2sim.engine import REPO
from real2sim.pick_library import COLLECTION, ENTRIES, FORMAT, current, promote, root


class PickLibraryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.assets = Path(folder.name).resolve()
        self.public = self.assets / "library"
        self.public.mkdir()
        self.first = self.build("first")
        self.pointer = self.public / ".current"
        self.pointer.symlink_to("builds/first")
        for key in ENTRIES:
            (self.public / key).symlink_to(Path(".current") / key)
        self.enterContext(
            patch.dict(
                os.environ,
                REAL2SIM_ASSETS=str(self.assets),
                R2S_LIBRARY=str(self.public),
            )
        )

    def build(self, name, status="released"):
        path = self.public / "builds" / name
        for key in ("scenes", "proofs", "rig", "collections/" + COLLECTION):
            (path / key).mkdir(parents=True)
        (path / "grasps.json").write_text("{}")
        (path / "collections" / COLLECTION / "catalog.json").write_text("{}")
        digest = hashlib.sha256(b"{}").hexdigest()
        (path / "RELEASE.json").write_text(
            json.dumps(
                {
                    "format": FORMAT,
                    "status": status,
                    "collection": COLLECTION,
                    "catalog_sha256": digest,
                    "grasp_sha256": digest,
                }
            )
        )
        return path

    def test_missing_pointer_rejects_even_with_build_and_archive(self):
        (self.assets / "archive").mkdir()
        self.pointer.unlink()
        with self.assertRaisesRegex(ValueError, "pointer"):
            root()

    def test_rejects_inconsistent_rig_or_index(self):
        (self.public / "rig").unlink()
        (self.public / "rig").symlink_to(self.build("other") / "rig")
        with self.assertRaisesRegex(ValueError, "rig"):
            current(self.public)
        (self.public / "rig").unlink()
        (self.public / "rig").symlink_to(".current/rig")
        (self.first / "grasps.json").write_text("tampered")
        with self.assertRaisesRegex(ValueError, "index"):
            current(self.public)

    def test_rejects_unreleased_and_stale_promotions(self):
        second = self.build("second")
        incomplete = self.build("candidate", "checking")
        with self.assertRaisesRegex(ValueError, "released"):
            promote(self.public, self.first, incomplete)
        self.assertEqual(root(), self.first)
        promote(self.public, self.first, second)
        for key in ENTRIES:
            self.assertTrue((self.public / key).samefile(second / key))
        with self.assertRaisesRegex(ValueError, "changed"):
            promote(self.public, self.first, self.build("stale"))
        self.assertEqual(root(), second)

    def test_interrupted_switch_preserves_publication(self):
        with (
            patch(
                "real2sim.pick_library.os.replace", side_effect=OSError("interrupted")
            ),
            self.assertRaisesRegex(OSError, "interrupted"),
        ):
            promote(self.public, self.first, self.build("next"))
        self.assertEqual(current(self.public), self.first)
        self.assertFalse(list(self.public.glob(".promote-*")))

    def test_stale_shell_cannot_switch_library_or_rig(self):
        with patch.dict(
            os.environ, R2S_LIBRARY=str(self.first), R2S_X5_MANIFEST="/unused"
        ):
            with self.assertRaisesRegex(ValueError, "Stale"):
                root()
            command = 'source env.sh; printf "%s\\n" "$R2S_LIBRARY" "$R2S_X5_MANIFEST"'
            lines = subprocess.check_output(
                ["/bin/bash", "-ec", command], cwd=REPO, text=True
            ).splitlines()
            self.assertEqual(
                lines, [str(self.public), str(self.public / "rig/x5.json")]
            )
