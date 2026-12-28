"""Versioned support packages. Track generation and scene acceptance separately."""

from pathlib import Path
import os, json, shutil, time, hashlib, tempfile
from real2sim.engine import read, write, blender, BASE
from real2sim.schemas.scene import check, identifier
from .designs import designs


def root():
    return Path(os.environ["REAL2SIM_ASSETS"]) / "supports"


def checksum(f):
    with f.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def inspect(path):
    data = read(path / "asset.json")
    check(data["schema"] == 1 and identifier(data["id"]), "Unknown package")
    for name, expected in data["files"].items():
        file = (path / name).resolve()
        check(
            path.resolve() in file.parents and checksum(file) == expected,
            "Damaged support " + name,
        )
    check(
        {"visual.usdc", "design.blend", "recipe.json"} <= data["files"].keys(),
        "Incomplete package",
    )
    recipe = read(path / "recipe.json")
    check(data["recipe"] == recipe and data["id"] == recipe["key"], "Stale recipe")
    check(
        "parts.json" in data["files"] and data["parts"] == read(path / "parts.json"),
        "Stale collision parts",
    )
    check(data["files"].get("furniture.py") == recipe["generator"], "Changed generator")
    revision = (
        "r"
        + hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()[:14]
    )
    check(data["revision"] == revision, "Unpinned asset metadata")
    return data


def resolve(key, revision):
    check(identifier(key) and identifier(revision), "Unsafe support ID")
    path = root() / key / revision
    data = inspect(path)
    check(data["id"] == key and data["revision"] == revision, "Incompatible record")
    return path


def catalogue():
    return [
        dict(inspect(f.parent), status=read(f.parent / "status.json"))
        for f in sorted(root().glob("*/*/asset.json"))
    ]


def build(folder, key):
    start = time.monotonic()
    check(key in designs(), "Unknown furniture design")
    spec = designs()[key]
    generator = BASE / "backends/blender/furniture.py"
    recipe = dict(
        key=key, panels=spec, units="metres", up="Z", generator=checksum(generator)
    )
    if key in ["live_edge", "corner_desk", "split_level"]:
        source = (
            Path(os.environ["REAL2SIM_ASSETS"])
            / "textures"
            / ("oak_veneer_03.jpg" if key == "live_edge" else "white_maple_veneer.jpg")
        )
        recipe["texture"] = dict(name=source.name, sha256=checksum(source))
    rev = (
        "r"
        + hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()[:14]
    )
    final = root() / key / rev
    if final.is_dir():
        path = resolve(key, rev)
        check(inspect(path)["recipe"] == recipe, "Recipe mismatch")
        hit = True
    else:
        path = folder / "assets" / key
        path.mkdir(parents=True)
        write(path / "recipe.json", recipe)
        shutil.copyfile(generator, path / "furniture.py")
        blender(folder, key, "--python", path / "furniture.py", "--", path)
        elapsed = time.monotonic() - start
        files = {
            str(f.relative_to(path)): checksum(f)
            for f in path.rglob("*")
            if f.is_file()
        }
        write(
            path / "asset.json",
            dict(
                schema=1,
                id=key,
                revision=rev,
                recipe=recipe,
                files=files,
                source="Blender bpy",
                seconds=elapsed,
                physics="designed static proxies, estimated friction",
                parts=read(path / "parts.json"),
            ),
        )
        inspect(path)
        hit = False
    return dict(
        id=key, path=str(path), revision=rev, hit=hit, seconds=time.monotonic() - start
    )


def install(row):
    src = Path(row["path"])
    data = inspect(src)
    dest = root() / data["id"] / data["revision"]
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            pending = Path(tmp) / "package"
            shutil.copytree(src, pending)
            write(pending / "status.json", dict(state="built"))
            inspect(pending)
            pending.rename(dest)
    return resolve(data["id"], data["revision"])
