"""Published asset bindings shared by scene and trajectory requests."""

import os
from pathlib import Path

from real2sim.pick_library import root
from real2sim.schemas.scene import check, identifier


def scene(value, parent):
    check(
        isinstance(value, str) and value.strip(), "Expected a scene path or library:ID"
    )
    if not value.startswith("library:"):
        return (parent / value).resolve(strict=True)
    name = value.removeprefix("library:")
    check(identifier(name) and "/" not in name, "Invalid library scene ID")
    path = root() / "scenes" / name
    check(
        path.is_dir() and path.resolve() == path,
        f"Missing independent library scene {name}",
    )
    return path


def inventory():
    from real2sim.engine import read

    from .workflow import reference, verify

    manifest, parent = reference()
    scenes = {}

    lib = root()
    published = read(lib / "RELEASE.json")["scenes"]
    check(
        set(published) == {p.name for p in (lib / "scenes").iterdir()},
        "Inconsistent scene manifest",
    )
    for name in sorted(published):
        key = "library:" + name
        scenes[key] = verify(scene(key, lib))
    return {"manifest": str(manifest), "parent": str(parent), "scenes": scenes}


def doctor():
    """Fast preflight only. No GPU allocation, downloads or simulator startup."""
    import sys
    from importlib.metadata import version

    from real2sim.engine import REPO

    required = (
        "SIM_PY",
        "BLENDER",
        "ISAAC_CACHE",
        "R2S_SIM_HOME",
        "R2S_BUNDLE",
        "R2S_LAB_HOME",
        "REAL2SIM_ASSETS",
    )
    missing = [key for key in required if not os.getenv(key)]
    check(not missing, "Check configs/environment.local.env: " + ", ".join(missing))
    cache = Path(os.environ["ISAAC_CACHE"])
    luminis = Path(os.environ["R2S_SIM_HOME"])
    paths = [
        Path(os.environ["BLENDER"]),
        Path(os.environ["SIM_PY"]),
        luminis / "bin/python",
    ]
    for path in paths:
        check(
            path.is_file() and os.access(path, os.X_OK),
            "Missing executable " + str(path),
        )
    for path in [
        cache / "ready",
        Path(os.environ["R2S_BUNDLE"]) / "system/env.sh",
        Path(os.environ["R2S_LAB_HOME"])
        / "third_party/curobo/curobo/motion_planner.py",
        REPO / "configs/lounge_supports.json",
    ]:
        check(path.is_file(), "Missing runtime input " + str(path))
    check(Path(sys.executable).samefile(paths[1]), "Wrong host interpreter")
    return {
        "python": sys.executable,
        "packages": {
            k: version(k) for k in ("numpy", "scipy", "pillow", "imageio-ffmpeg")
        },
        "blender": str(paths[0]),
        "simulator": str(paths[2]),
        "library": inventory(),
    }


def publish(source, name, output):
    """Publish a self-contained native scene. Never alter a release or replace a name."""
    import shutil
    from tempfile import TemporaryDirectory

    from real2sim.engine import read

    from .workflow import reference, verify

    check(identifier(name), "Invalid library scene ID")
    source = source.resolve(strict=True)
    verify(source)
    request = read(source / "request.json")
    manifest, parent = reference()
    check(
        request["x5"] == str(manifest)
        and request["reference"] == str(parent)
        and manifest == root() / "rig/x5.json"
        and parent == root() / "rig/parent",
        "Use the library's packaged X5",
    )
    check(
        not request["evidence"]
        and "world" not in request
        and request.get("base") == "lounge_sunroom_001",
        "Scene needs separate world, evidence or parent packaging",
    )
    check(
        read(source / "support.json")["parent"] == str(parent), "Unexpected USD parent"
    )
    home = output.resolve()
    check(
        not (home / name).is_relative_to(root())
        and not (home / name).is_relative_to(
            Path(os.environ["REAL2SIM_ASSETS"]).resolve()
        )
        and not (home / name).is_relative_to(source),
        "Export outside managed assets",
    )
    home.mkdir(parents=True, exist_ok=True)
    dest = home / name
    check(not dest.exists() and not dest.is_symlink(), "Scene ID already published")
    with TemporaryDirectory(dir=home) as stage:
        temp = Path(stage) / name
        checks = read(source / "checks.json")
        for rel in list(checks) + [
            "checks.json",
            "release.json",
            "review.json",
            "status.json",
            "history.jsonl",
        ]:
            if rel == "scene/candidate.usdc":
                rel = "scene/ready.usdc"
            path = source / rel
            check(
                source in path.resolve(strict=True).parents
                and ".." not in Path(rel).parts
                and not Path(rel).is_absolute(),
                "Nonlocal release file",
            )
            (temp / rel).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, temp / rel)
        verify(temp)
        temp.rename(dest)
    return verify(dest)
