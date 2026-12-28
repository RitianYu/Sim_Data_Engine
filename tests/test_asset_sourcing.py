"""Asset selection, validation and read-only reuse without external services."""

import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from real2sim.assets import cache, factory, sources
from real2sim.engine import REPO, read, write
from real2sim.harness import sourcing, workflow


def catalogs(url):
    if url == sources.NVIDIA:
        raise OSError("provider unavailable")
    if url.startswith(sources.GSO):
        return {"assets": {}}
    if url.startswith(sources.ACG):
        return {"foundAssets": []}
    if url.endswith("=models"):
        return {"apple": {"name": "Red Apple", "tags": ["fruit"]}}
    return {"oak": {"name": "Oak", "tags": ["wood"]}}


class Sourcing(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = p = Path(temp.name).resolve()
        override = patch.dict(os.environ, REAL2SIM_ASSETS=str(p))
        override.start()
        self.addCleanup(override.stop)
        self.look = p / "look"
        self.out = p / "sourcing.json"
        write(p / "needs.json", {
            "object/apple": dict(model=["apple"], material="fruit"),
            "support/slab": dict(model=["shelf"], material="oak"),
        })
        with patch.object(sources, "api", side_effect=catalogs):
            sourcing.search(p / "needs.json", self.look)
        self.report = read(self.look / "search.json")
        self.choices = read(self.look / "choices.json")
        self.choices["object/apple"].update(model="polyhaven:apple", reason="Skin detail")
        self.choices["support/slab"].update(
            material="polyhaven-pbr:oak", reason="Match grain", skip_models="Custom slot size"
        )
        write(self.look / "choices.json", self.choices)
        self.req = dict(
            evidence={}, surface="fixture",
            objects={"apple": dict(kind="box", color=[0, 1, 0], mass_kg=0.12, skin=True,
                                   pose=[0, 0, 0], size_m=[0.05, 0.05, 0.05])},
        )
        self.panels = factory.designs()["live_edge"]

    @staticmethod
    def fetch(folder, provider, name, res):
        for channel in ("Diffuse", "nor_gl", "Rough"):
            Image.new("RGB", (8, 8)).save(folder / (channel + ".jpg"))
        if provider == "polyhaven":
            (folder / "apple.gltf").write_text("fixture")
            return "apple.gltf"
        return "Diffuse.jpg"

    def acquire(self):
        with patch.object(sources, "fetch", side_effect=self.fetch) as fetch:
            sourcing.acquire(self.look, self.out, "2k")
            self.assertEqual(fetch.call_count, 2)
        return read(self.out)

    def test_choices_and_failures(self):
        self.assertEqual(self.report["providers"]["nvidia"]["status"], "error")
        self.assertEqual(len(sourcing.decisions(self.report, self.choices)), 2)
        for change in (
            {"material": None}, {"skip_models": ""}, {"reason": " "},
            {"model": "polyhaven:apple"}, {"material": "polyhaven-pbr:missing"},
        ):
            decisions = copy.deepcopy(self.choices)
            decisions["support/slab"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                sourcing.decisions(self.report, decisions)
        self.choices["support/slab"].update(material=None, skip_pbr="Need clear glass")
        self.assertEqual(len(sourcing.decisions(self.report, self.choices)), 1)
        for provider in ("gso", "polyhaven"):
            self.report["providers"][provider]["status"] = "error"
        with self.assertRaisesRegex(ValueError, "No online model"):
            sourcing.decisions(self.report, self.choices)

    def test_material_outage_and_higher_priority(self):
        apple = self.report["candidates"]["polyhaven:apple"]
        local = dict(apple, id="prior", verified=True)
        self.report["candidates"]["polyhaven:prior"] = local
        self.report["matches"]["object/apple"]["library"].append("polyhaven:prior")
        with self.assertRaisesRegex(ValueError, "rejected models"):
            sourcing.decisions(self.report, self.choices)
        self.choices["object/apple"]["skip_models"] = "Bruised fruit mismatches reference"
        self.assertEqual(len(sourcing.decisions(self.report, self.choices)), 2)
        self.report["matches"]["support/slab"]["polyhaven-pbr"] = []
        self.choices["support/slab"].update(material=None, skip_pbr="No suitable surface")
        for name in ("polyhaven-pbr", "ambientcg:oak"):
            self.report["providers"][name]["status"] = "error"
        with self.assertRaisesRegex(ValueError, "No online PBR"):
            sourcing.decisions(self.report, self.choices)

    def test_cache_receipt_and_registration(self):
        data = self.acquire()
        with patch.object(sources, "fetch", side_effect=AssertionError("download on hit")):
            sourcing.acquire(self.look, self.root / "reuse.json", "2k")
        self.assertEqual(data, read(self.root / "reuse.json"))
        self.assertFalse(list(cache.inventory()))
        summary = sourcing.bind(self.out, self.req, self.panels)
        self.assertEqual(summary["subjects"], ["object/apple", "support/slab"])
        self.assertEqual(self.req["evidence"][str(self.out)]["kind"], "asset_sourcing")
        with patch.object(workflow, "verify", side_effect=ValueError("not signed")):
            with self.assertRaisesRegex(ValueError, "not signed"):
                sourcing.register(self.root)
        self.assertFalse(list(cache.inventory()))
        write(self.root / "release.json", {"fixture": True})
        with patch.object(workflow, "verify", return_value={"asset_sourcing": summary}) as verify:
            self.assertEqual(len(sourcing.register(self.root)["verified_packages"]), 2)
            verify.assert_called_once_with(self.root, require_baseline=True)
        self.assertEqual(len(list(cache.inventory())), 2)
        with patch.object(sources, "api", side_effect=catalogs):
            found = sourcing.search(self.root / "needs.json", self.root / "second")
        self.assertIn("polyhaven:apple", found["matches"]["object/apple"]["library"])

    def test_coverage_and_corruption(self):
        data = self.acquire()
        req = copy.deepcopy(self.req)
        req["objects"]["pear"] = req["objects"]["apple"]
        with self.assertRaisesRegex(ValueError, "subjects"):
            sourcing.bind(self.out, req, self.panels)
        with self.assertRaisesRegex(ValueError, "subjects"):
            sourcing.bind(self.out, self.req, [dict(self.panels[0], id="other")])
        row = data["packages"]["polyhaven:apple"]
        (Path(row["directory"]) / row["entry"]).write_text("changed")
        with self.assertRaisesRegex(ValueError, "Changed visual asset"):
            sourcing.bind(self.out, self.req, self.panels)
        with self.assertRaisesRegex(ValueError, "Changed visual asset"):
            sourcing.acquire(self.look, self.root / "bad.json", "2k")

    def test_download_boundaries_and_failed_publication(self):
        for url in ("http://api.polyhaven.com", "https://unlisted.example"):
            with self.assertRaises(ValueError):
                sources.allowed(url)
        with self.assertRaises(ValueError):
            sources.save(self.root, "../asset.png", b"x")
        with patch.object(sources, "fetch", side_effect=OSError("incomplete")):
            with self.assertRaises(OSError):
                sourcing.acquire(self.look, self.out, "2k")
        self.assertFalse(self.out.exists())
        self.assertFalse(list((cache.root() / "packages").iterdir()))

    def test_workflow_preflight(self):
        self.acquire()
        source = self.root / "request.json"
        recipe = read(REPO / "examples/studio.json")
        recipe.pop("task")
        recipe.pop("target")
        recipe.pop("container")
        recipe.update(purpose="pick", objects=self.req["objects"], surface="fixture",
                      fixture={"panels": {"slab": [-.4, .4, -.1, .4, .78, .02]}, "walls": []},
                      visual_manifest="visual.json", world="author.py")
        write(source, recipe)
        (self.root / "author.py").write_text("# fixture")
        write(self.root / "visual.json", {"sourcing": "sourcing.json"})
        with patch.object(workflow.realism, "collect", return_value=read(self.root / "visual.json")), \
             patch.object(workflow, "reference", return_value=("x", "y")):
            resolved = workflow.resolve(source)
        self.assertEqual(resolved["sourcing"]["receipt"], str(self.out))
