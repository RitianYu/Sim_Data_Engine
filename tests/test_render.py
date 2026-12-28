"""Only complete, successful and contiguous PT shards may form an index."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from real2sim.engine import collect_render


class RenderIndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        check = patch("real2sim.engine.checked_scene")
        self.check_scene = check.start()
        self.addCleanup(check.stop)
        self.first = self.slot("first", 0, 2, [0, 1])

    def slot(self, name, begin, end, indices, code=0):
        label = "pt-" + name
        work = self.root / "work" / label
        work.mkdir(parents=True)
        (work / "exit").write_text(str(code))
        (work / "complete.json").write_text(
            json.dumps({"frames": [{"index": i} for i in indices]})
        )
        return dict(begin=begin, end=end, label=label)

    def test_refuse_incomplete_or_overlapping(self):
        cases = [
            self.slot("gap", 3, 4, [3]),
            self.slot("overlap", 1, 4, [1, 2, 3]),
            self.slot("short", 2, 4, [2]),
            self.slot("duplicate", 2, 4, [2, 2]),
            self.slot("partial", 2, 3, [2]),
            self.slot("crash", 2, 4, [2, 3], 139),
        ]
        for job in cases:
            with self.subTest(job=job), self.assertRaises(ValueError):
                collect_render(self.root, [self.first, job], 4)
            self.assertFalse((self.root / "render.json").exists())

    def test_retry_and_no_overwrite(self):
        self.slot("crashed", 2, 4, [], 139)
        jobs = [self.first, self.slot("retry", 2, 4, [2, 3])]
        with patch("builtins.print"):
            collect_render(self.root, jobs, 4)
        self.check_scene.assert_called_once_with(self.root, trajectory=True)
        data = json.loads((self.root / "render.json").read_text())
        self.assertEqual(data["jobs"], jobs)
        with self.assertRaises(FileExistsError):
            collect_render(self.root, jobs, 4)
