"""Negative probes and source checks for standalone scene delivery."""

import unittest, copy, json, tempfile
from pathlib import Path
from unittest.mock import patch
from real2sim.scenes import library, settle
from real2sim.tasks.lounge.recipe import resolve
from real2sim.inputs.request import load_request


class SceneDelivery(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).parents[1]
        self.request = load_request(root / "tests/fixtures/recipes/lounge.json")
        self.bundle = resolve(self.request)

    def test_bad_support_and_cavity(self):
        b = self.bundle
        b.instances["apple"]["support"] = "pear"
        b.instances["pear"]["support"] = "apple"
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            b.validate()
        b.instances["apple"]["support"] = "garbage"
        with self.assertRaisesRegex(ValueError, "Unknown support"):
            b.validate()

    def test_sealed_leaking_and_stuck(self):
        spec = self.bundle.spec
        valid = dict(
            joints={
                k: dict(travel_rad=0.024, return_error_rad=0) for k in ("left", "right")
            },
            cavities={
                k: dict(
                    radius_m=0.016,
                    bottom_m=c["floor_m"],
                    drop_m=0.15,
                    tail_range_m=0,
                    side_m=0,
                )
                for k, c in spec["cavities"].items()
            },
        )
        settle.validate_probes(spec, valid)
        for z in (-1, 0.064):
            bad = copy.deepcopy(valid)
            bad["cavities"]["empty_bowl"]["bottom_m"] = z
            with self.assertRaisesRegex(ValueError, "cavity"):
                settle.validate_probes(spec, bad)
        valid["joints"]["right"]["travel_rad"] = 0
        with self.assertRaisesRegex(ValueError, "Joint"):
            settle.validate_probes(spec, valid)

    def test_unsupported_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "req.json"
            for fields in [
                dict(usd_assets={"a": "apple"}),
                dict(asset_source="hybrid", usd_assets={"a": "../bad"}),
            ]:
                file.write_text(
                    json.dumps(
                        dict(
                            prompt="test",
                            task="apple_transfer",
                            mode="create",
                            version=2,
                            input_mode="prompt",
                            **fields,
                        )
                    )
                )
                with self.assertRaises(ValueError):
                    load_request(file)

    def test_catalog_rejection(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(library, "root", return_value=Path(tmp)),
        ):
            p = Path(tmp)
            (p / "pear").mkdir()
            (p / "pear/x.usd").write_bytes(b"changed")
            (p / "registry.json").write_text(
                json.dumps(
                    {
                        "pear": dict(
                            category="pear",
                            axis="Z",
                            meters_per_unit=1,
                            materials=["foo"],
                            resources=[],
                            path="pear/x.usd",
                            sha256={"pear/x.usd": "0" * 64},
                        )
                    }
                )
            )
            with self.assertRaisesRegex(ValueError, "incompatible"):
                library.lookup("pear", "apple")
            with self.assertRaisesRegex(ValueError, "Changed library"):
                library.lookup("pear", "pear")

    def test_side_lying_pear_is_centered_after_registration(self):
        from real2sim.tasks.lounge.replacements import replace
        import numpy as np
        from scipy.spatial.transform import Rotation

        b = self.bundle
        record = dict(
            bounds_m=[[-0.03, -0.067, 0], [0.03, 0.067, 0.062]],
            meters_per_unit=1.0,
            physics={
                "/Body": {
                    "physics:mass": "0.19",
                    "physics:dynamicFriction": "0.3",
                    "physics:staticFriction": "0.4",
                    "physics:restitution": "0.2",
                }
            },
            id="pear_01",
        )
        with patch("real2sim.tasks.lounge.replacements.lookup", return_value=record):
            replace(dict(usd_assets={"pear": "pear_01"}), b.spec, b.assets, b.physics)
        b.validate()
        reg = b.assets["pear"]["registration"]
        center = (
            Rotation.from_quat(reg["rotation_xyzw"]).apply(
                np.mean(record["bounds_m"], 0)
            )
            + reg["translate_m"]
        )
        np.testing.assert_allclose(center[:2], [0.0, 0.0], atol=1e-7)
        self.assertAlmostEqual(b.physics["pear"]["mass_kg"], 0.19)

    def test_invalid_bakes_and_catalog(self):
        from real2sim.scenes.checks import visual_files

        self.bundle.spec["bakes"] = {"map": "../escape.png"}
        with self.assertRaisesRegex(ValueError, "bake"):
            visual_files(self.bundle)
        with self.assertRaisesRegex(ValueError, "version"):
            library.index(dict(revision="other"), 0)
