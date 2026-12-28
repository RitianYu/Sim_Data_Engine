"""Immutable visual packages. A download is not an approval for reuse."""

import hashlib
import json
import os
import tempfile
from pathlib import Path

from PIL import Image

from real2sim.assets import factory, sources
from real2sim.engine import read, write
from real2sim.scenes import library
from real2sim.schemas.scene import check


def root():
    return Path(os.environ["REAL2SIM_ASSETS"]) / "visual"


def key(row, resolution):
    spec = [row["provider"], row["id"], row.get("revision"), resolution]
    return hashlib.sha256(json.dumps(spec).encode()).hexdigest()


def validate(folder, package):
    check(package["entry"] in package["files"], "Missing asset entry")
    for name, expected in package["files"].items():
        path = (folder / name).resolve(strict=True)
        check(folder.resolve() in path.parents and factory.checksum(path) == expected,
              "Changed visual asset " + name)


def package(row, resolution):
    """Return the exact package, resolving native library records by their own checks."""
    provider, name = row["provider"], row["id"]
    if provider == "supports":
        folder = factory.resolve(name, row["revision"])
        return folder, dict(entry="visual.usdc", files=factory.inspect(folder)["files"])
    if provider == "nvidia":
        usd = library.lookup(name, row["category"])
        return library.root(), dict(entry=usd["path"], files=usd["sha256"])
    version = key(row, resolution)
    folder = root() / "packages" / version
    if not folder.exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        # Stage on the same filesystem. Concurrent workers can publish only complete packages.
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            stage = Path(tmp)
            entry = sources.fetch(stage, provider, name, resolution)
            maps = []
            for f in stage.rglob("*"):
                if f.suffix.lower() in (".jpg", ".png"):
                    with Image.open(f) as im:
                        maps.append({"map": f.name, "pixels": list(im.size)})
                        im.verify()
            check(maps, "No texture maps supplied")
            files = {str(f.relative_to(stage)): factory.checksum(f)
                     for f in stage.rglob("*") if f.is_file()}
            stored = {k: v for k, v in row.items() if k != "verified"}
            write(stage / "package.json", dict(asset=stored, resolution=resolution,
                                               entry=entry, files=files, maps=maps))
            try:
                stage.rename(folder)
            except OSError:
                if not folder.is_dir():
                    raise
    data = read(folder / "package.json")
    check(key(data["asset"], data["resolution"]) == version
          and data["asset"]["source"] == row["source"]
          and data["asset"]["license"] == row["license"], "Asset cache identity changed")
    validate(folder, data)
    return folder, data


def inventory():
    for row in factory.catalogue():
        if row["status"]["state"] == "scene_verified" and row["id"] != "x5_stand":
            yield dict(provider="supports", id=row["id"], revision=row["revision"],
                       source=str(factory.root() / row["id"] / row["revision"]),
                       name=row["id"], tags=[p["finish"] for p in row["recipe"]["panels"]],
                       license="Real2Sim internal", verified=True)
    if (library.root() / "registry.json").is_file():
        # Only the index is needed for ranking. lookup() checks every selected USD dependency.
        for name, usd in read(library.root() / "registry.json").items():
            dims = [round(b - a, 6) for a, b in zip(*usd["bounds_m"], strict=True)]
            yield dict(id=name, name=name, provider="nvidia", revision=library.REVISION,
                       category=usd["category"], tags=[usd["category"]], size_xyz_m=dims,
                       license=usd["license"], source=usd["source"])
    for marker in sorted((root() / "verified").glob("*.json")):
        directory = root() / "packages" / marker.stem
        record = read(marker)
        check(factory.checksum(directory / "package.json") == record["package_sha256"],
              "Verified package metadata changed")
        data = read(directory / "package.json")
        yield dict(data["asset"], verified=True, verified_resolution=data["resolution"],
                   accepted_scene=record["scene"])


def promote(run, sourcing):
    """Called only after baseline verification. Never mutate the scene or native library."""
    approved = []
    for item in sourcing["packages"].values():
        path = Path(item["directory"]) / "package.json"
        if path.parent.parent != root() / "packages":
            continue
        package_id = path.parent.name
        marker = root() / "verified" / (package_id + ".json")
        marker.parent.mkdir(parents=True, exist_ok=True)
        if not marker.exists():
            with tempfile.TemporaryDirectory(dir=marker.parent) as tmp:
                new = Path(tmp) / marker.name
                write(new, dict(scene=str(run), package_sha256=factory.checksum(path),
                                release_sha256=factory.checksum(run / "release.json")))
                try:
                    os.link(new, marker)
                except FileExistsError:
                    pass
        approved.append(package_id)
    return approved
