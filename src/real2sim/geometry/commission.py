"""Validate the assembled scene against a fresh free-body settle and the frozen rig."""

import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, write
from real2sim.pick_library import root as library_root

from . import usd
from .collection import digest
from .scene import run_scene


def rescan(s, run, d):
    from pxr import UsdUtils

    b = read(s / "build.json")
    if (
        read(run / "session.json")["scene"] != str(s)
        or read(run / "outcome.json")["status"] != "settled"
    ):
        raise ValueError("expected settled scene")
    orig = library_root() / "scenes" / b["source_id"]
    spec = read(s / "scene_spec.json")
    observed = run_scene(
        s,
        probe_assets=read(orig / "scene/physics_spec.json")["assets"],
        measured=run / "settle/states.npz",
    )
    stage = usd.open_stage(s / "scene/ready.usdc")
    layers, assets, missing = UsdUtils.ComputeAllDependencies(
        str(s / "scene/ready.usdc")
    )
    paths = [Path(x.realPath).resolve() for x in layers if x.realPath] + [
        Path(str(x)).resolve() for x in assets
    ]
    parent = orig.parent.parent
    external = [str(x) for x in paths if x.is_relative_to(parent)]
    blocks = []
    if external:
        blocks.append("old_library_dependency")
    kit = Path(sys.prefix) / "lib/python3.11/site-packages/isaacsim/kit/mdl/core"
    mdl = {
        "OmniPBR.mdl": kit / "Base/OmniPBR.mdl",
        "gltf/pbr.mdl": kit / "mdl/gltf/pbr.mdl",
    }
    unresolved = [
        str(x) for x in missing if str(x) not in mdl or not mdl[str(x)].is_file()
    ]
    if unresolved:
        blocks.append("unresolved_dependency")
    if observed["rig"] != read(s / "inspection.json")["rig"] or read(
        s / "scene/calibration.json"
    ) != read(orig / "scene/calibration.json"):
        blocks.append("rig or camera")
    if observed["defects"]:
        blocks.append("environment geometry")
    if any(v["intersects"] for v in observed["pairs"]):
        blocks.append("visual intersections")
    hits = defaultdict(set)
    for i, a, c, n in read(run / "settle/contacts.json"):
        if i > 1375 and n:
            hits[a].add(c)
            hits[c].add(a)
    physical = read(s / "scene/physics_spec.json")["assets"]
    for k, o in observed["objects"].items():
        info = b["objects"][k]
        body = physical[spec["instances"][k]["asset_id"]]
        if (
            info["issues"]
            or o["defects"]
            or info["version"] != digest([o["geometry"], body])
        ):
            blocks.append(k + " metadata")
        if o["base"]["status"] != "near":
            blocks.append(k + " " + o["base"]["status"])
        if not hits[k]:
            blocks.append(k + " unsupported")
        if "table" not in hits[k] and not hits[k].intersection(observed["objects"]):
            blocks.append(k + " invalid support")
        prim = stage.GetPrimAtPath("/Props/" + k)
        if not np.isclose(
            prim.GetAttribute("physics:mass").Get(), body["mass_kg"], rtol=1e-5
        ):
            blocks.append(k + " mass")
    write(
        d / "report.json",
        {
            "summary": {
                "status": "review" if blocks else "static_ok",
                "issues": blocks,
                "panels": len(observed["panels"]),
                "objects": len(observed["objects"]),
            },
            "dependencies": len(paths),
            "missing": unresolved,
            "runtime_mdl": [str(x) for x in missing if str(x) not in unresolved],
            "external": external,
            "support": {k: sorted(v) for k, v in hits.items()},
            "audit": observed,
        },
    )


if __name__ == "__main__":
    rescan(*map(Path, sys.argv[1:]))
