"""Resolve the published Pick library once per command, independently of its build ID."""

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

# On-disk format of signed scene receipts, not a selectable library version.
FORMAT = "real2sim-pick-v2"
COLLECTION = "pick"
ENTRIES = ("scenes", "rig", "collections", "proofs", "grasps.json", "RELEASE.json")


def public_root():
    assets = os.environ.get("REAL2SIM_ASSETS")
    if not assets or not (Path(assets) / "library").is_dir():
        raise ValueError(
            "A published library is required. Configure REAL2SIM_ASSETS in configs/environment.local.env. See docs/library.md"
        )
    return (Path(assets) / "library").resolve(strict=True)


def check_build(public, build):
    if (
        build.parent != public / "builds"
        or (public / "builds").is_symlink()
        or build.resolve(strict=True) != build
    ):
        raise ValueError("Expected an independent build under library/builds")
    for key in ENTRIES:
        entry = build / key
        if entry.is_symlink() or not (
            entry.is_file() if key.endswith(".json") else entry.is_dir()
        ):
            raise ValueError(f"Invalid library entry: {key}")
    release = json.loads((build / "RELEASE.json").read_text())
    if (
        release.get("status") != "released"
        or release.get("format") != FORMAT
        or release.get("collection") != COLLECTION
    ):
        raise ValueError("Expected a released Pick library")
    catalog = build / "collections" / COLLECTION / "catalog.json"
    for path, key in [
        (catalog, "catalog_sha256"),
        (build / "grasps.json", "grasp_sha256"),
    ]:
        if path.resolve(strict=True) != path or hashlib.sha256(
            path.read_bytes()
        ).hexdigest() != release.get(key):
            raise ValueError(f"Invalid library index: {path.name}")
    return build


def current(public):
    pointer = public / ".current"
    if not pointer.is_symlink():
        raise ValueError("Missing published library pointer")
    for key in ENTRIES:
        entry = public / key
        if not entry.is_symlink() or entry.readlink() != Path(".current") / key:
            raise ValueError(f"Inconsistent library entry: {key}")
    build = pointer.resolve(strict=True)
    if pointer.readlink() != Path("builds") / build.name:
        raise ValueError("Invalid library pointer")
    return check_build(public, build)


@lru_cache(maxsize=1)
def _pin(public):
    return current(public)


def resolve_library(path):
    """Accept the public directory or a concrete directory for offline verification."""
    path = path.resolve(strict=True)
    if (path / ".current").is_symlink() or (path / "builds").is_dir():
        return _pin(path)
    return path


def root():
    public = public_root()
    if Path(os.environ["R2S_LIBRARY"]).resolve(strict=True) != public:
        raise ValueError("Stale library selection. Source env.sh again.")
    return _pin(public)


def promote(public, expected, build):
    """Compare under a shared filesystem lock before replacing the sole release pointer."""
    import fcntl
    from uuid import uuid4

    with (public / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if current(public) != expected or build == expected:
            raise ValueError("The production source has changed")
        check_build(public, build)
        temp = public / (".promote-" + uuid4().hex)
        temp.symlink_to(build.relative_to(public), target_is_directory=True)
        try:
            os.replace(temp, public / ".current")
        finally:
            temp.unlink(missing_ok=True)
        _pin.cache_clear()
