"""A planner may have images and actions without a model prompt."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from real2sim.motion import report


class ReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.page = self.root / "page.html"
        for i in range(2):
            d = report.turn(self.root, i)
            d.mkdir(parents=True)
            (d / "obs.json").write_text(json.dumps({"step": 1500 + i}))
            (d / "internal.json").write_text('{"gates":{}}')
            for camera in report.CAMERAS:
                (d / f"cam_{camera}.png").write_bytes(b"picture")
        self.first = report.turn(self.root, 0)
        (self.first / "decision.json").write_text('{"action":{}}')
        (self.first / "result.json").write_text(
            '{"start":1500,"end":1501,"outcome":"reached"}'
        )

    def render(self, mode):
        with patch.object(report, "audit", return_value=dict(mode=mode, turns=1)):
            report.render([self.root], self.page)
        data = self.page.read_text().split("const runs=", 1)[1]
        return json.JSONDecoder().raw_decode(data)[0][0]["rows"]

    def test_expert_has_no_prompt(self):
        a, b = self.render("expert")
        self.assertNotIn("kept", a)
        self.assertEqual(len(a["images"]), 3)
        self.assertEqual(a["steps"], b["step"] - a["step"])
        self.assertNotIn("decision", b)

    def test_teacher_requires_prompt(self):
        with self.assertRaises(FileNotFoundError):
            self.render("teacher")
        (self.first / "request.json").write_text(
            '[{"content":[]},{"content":"action"},{"content":[]}]'
        )
        self.assertEqual(self.render("teacher")[0]["kept"], 6)
