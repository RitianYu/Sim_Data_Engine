"""Install a verified native X5 parent and its local USD layer chain into an empty library."""

import hashlib
import json
from pathlib import Path
import shutil
import sys

from pxr import Sdf, UsdUtils


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inspect(root):
    layers, assets, missing = UsdUtils.ComputeAllDependencies(str(root))
    # Kit resolves the two built-in shader modules at render time.
    if set(missing) - {"OmniPBR.mdl", "gltf/pbr.mdl"}:
        raise ValueError(missing)
    return {Path(x.realPath) for x in layers} | set(map(Path, assets))


def package(source, output):
    doc = json.loads(source.read_text())
    if doc["profile"] != "robodojo_dual_x5":
        raise ValueError("Expected a verified RoboDojo X5 manifest")
    src = Path(doc["selected"]["v01"])
    files = [
        "scene/" + name
        for name in (
            "ready.usdc",
            "initial.npz",
            "bodies.json",
            "calibration.json",
            "assets.json",
            "physics_spec.json",
        )
    ]
    files += ["real/config.json", "scene_spec.json"]
    for rel in files:
        if doc["files"][str(src / rel)] != checksum(src / rel):
            raise ValueError("Source receipt mismatch " + rel)
    dependencies = inspect(src / "scene/ready.usdc")
    out = output / "parent"
    output.mkdir(parents=True)
    for rel in files[1:]:
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src / rel, out / rel)

    def install(path, dest, ancestors):
        if path in ancestors:
            raise ValueError("Cyclic USD layer chain")
        layer = Sdf.Layer.FindOrOpen(str(path))
        copy = Sdf.Layer.CreateNew(str(dest))
        copy.TransferContent(layer)
        children = []
        for i, child in enumerate(layer.subLayerPaths):
            actual = (path.parent / child).resolve(strict=True)
            target = dest.parent / f"{dest.stem}_{i}.usdc"
            install(actual, target, ancestors | {path})
            children.append("./" + target.name)
        copy.subLayerPaths = children
        local = {
            str(f): "./" + f.name
            for f in dependencies
            if f.parent == path.parent
            and f.suffix.lower() in (".png", ".jpeg", ".jpg", ".exr")
        }
        UsdUtils.ModifyAssetPaths(copy, lambda name: local.get(name, name))
        copy.Save()
        for f in dependencies:
            if f.parent == path.parent and f.suffix.lower() in (
                ".png",
                ".jpeg",
                ".jpg",
                ".exr",
            ):
                target = dest.parent / f.name
                if target.exists() and checksum(target) != checksum(f):
                    raise ValueError("Conflicting textures")
                shutil.copyfile(f, target)

    install(src / files[0], out / files[0], set())
    refs = inspect(out / files[0])
    if any("exp_output" in f.parts for f in refs):
        raise ValueError("Output still uses temporary assets")
    receipt = dict(
        profile=doc["profile"],
        selected={"v01": str(out)},
        origin_sha256=checksum(source),
        files={str(f): checksum(f) for f in out.rglob("*") if f.is_file()},
    )
    (output / "x5.json").write_text(json.dumps(receipt, indent=2))
    print(len(refs), "resolved USD files and assets", output)


if __name__ == "__main__":
    package(*(Path(s).resolve() for s in sys.argv[1:]))
