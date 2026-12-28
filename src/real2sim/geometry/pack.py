"""Package an independent, unpublished collection. Reopen the moved USD and redo the audit."""

import json
import os
import shutil
import sys
from pathlib import Path

from real2sim.motion.io import read, write
from real2sim.pick_library import root as library_root

from .batch import source_state, validate_inputs
from .collection import digest


def start(root, folder):
    from real2sim.scenes.support_batch import verify_parent

    root = root.resolve(strict=True)
    folder = folder.resolve()
    src = library_root()
    if (
        folder.parent != src.parent
        or folder.is_relative_to(src)
        or folder.exists()
        or (root / "destination.json").exists()
    ):
        raise ValueError("require a fresh collection outside current library")
    validate_inputs(src, read(root / "input.json"))
    folder.mkdir(parents=True)
    shutil.copytree(root / "library/rig", folder / "rig", copy_function=shutil.copyfile)
    x = folder / "rig/x5.json"
    write(x, json.loads(x.read_text().replace(str(root / "library"), str(folder))))
    verify_parent(folder / "rig/parent", read(x))
    write(root / "destination.json", {"root": str(folder)}, exclusive=True)
    write(
        folder / "building.json",
        {"run": str(root), "stage": "candidate"},
        exclusive=True,
    )


def stage(root, scan, d):
    from pxr import Sdf, UsdUtils

    from .scene import run_scene

    row = read(scan / "origin.json")
    old = Path(row["path"])
    settle = Path(row["settle"])
    meta = read(root / "input.json")[row["scene"]]
    orig = Path(meta["source"])
    src = read(Path(meta["record"]))
    report = read(scan / "report.json")
    lib = Path(read(root / "destination.json")["root"])
    target = lib / "scenes" / orig.name
    build = read(old / "build.json")
    if (
        read(lib / "building.json")["run"] != str(root)
        or (lib / "RELEASE.json").exists()
        or meta["id"] != build["id"]
        or orig.name != build["source_id"]
        or src["inputs"] != source_state(orig)
        or report["summary"]["status"] != "static_ok"
        or read(settle / "outcome.json")["status"] != "settled"
        or read(settle / "session.json")["scene"] != str(old)
    ):
        raise ValueError("unverified source")
    # Stage under a unique sibling. A failed attempt never occupies a final name.
    s = target.with_name("." + orig.name + "-" + d.parent.name)
    if target.exists():
        raise FileExistsError(target)
    shutil.copytree(old, s, copy_function=shutil.copyfile)
    write(
        s / "support.json",
        dict(read(s / "support.json"), parent=str(lib / "rig/parent")),
    )
    shutil.copyfile(settle / "settle/states.npz", s / "scene/settle/raw.npz")
    for f in ("contacts.json", "check.json"):
        shutil.copyfile(settle / "settle" / f, s / "scene/settle" / f)
    new = s / "scene/ready.usdc"
    layer = Sdf.Layer.FindOrOpen(str(new))
    parents = list(layer.subLayerPaths)
    if (
        len(parents) != 1
        or (old / "scene" / parents[0]).resolve()
        != (root / "library/rig/parent/scene/ready.usdc").resolve()
    ):
        raise ValueError("unexpected X5 layer")
    layer.subLayerPaths = [
        os.path.relpath(lib / "rig/parent/scene/ready.usdc", new.parent)
    ]
    layer.Save()
    check = run_scene(s, probe_assets=read(orig / "scene/physics_spec.json")["assets"])
    before = dict(report["audit"])
    for a in (check, before):
        a.pop("seconds")
    if digest(check) != digest(before):
        raise ValueError(
            "composition changed " + str([k for k in check if check[k] != before[k]])
        )
    layers, files, missing = UsdUtils.ComputeAllDependencies(str(new))
    deps = [Path(x.realPath).resolve() for x in layers if x.realPath] + [
        Path(str(x)).resolve() for x in files
    ]
    if (
        sorted(map(str, missing)) != sorted(report["runtime_mdl"])
        or len(deps) != report["dependencies"]
        or any(
            x.is_relative_to(orig.parent.parent)
            or x.is_relative_to(root)
            or not x.is_file()
            for x in deps
        )
    ):
        raise ValueError("missing, legacy or work dependencies")
    shared = sorted(str(x) for x in deps if not x.is_relative_to(lib))
    if any("exp_output" in Path(x).parts for x in shared):
        raise ValueError("experiment dependency")
    write(s / "inspection.json", check)
    static = {
        "summary": report["summary"],
        "support": report["support"],
        "runtime_mdl": report["runtime_mdl"],
        "dependencies": len(deps),
        "external_assets": shared,
        "settle": read(settle / "outcome.json"),
        "reopened": True,
    }
    write(s / "static.json", static, exclusive=True)
    write(
        s / "source.json",
        {
            "id": meta["id"],
            "title": meta["title"],
            "collection": meta["collection"],
            "build": str(old),
            "settle": str(settle),
            "scan": str(scan),
        },
        exclusive=True,
    )
    s.rename(target)
    write(
        d / "package.json",
        {"status": "reopened", "id": meta["id"], "folder": str(target)},
        exclusive=True,
    )


if __name__ == "__main__":
    stage(*map(Path, sys.argv[1:]))
