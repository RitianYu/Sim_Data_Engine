"""Content-addressed handles to verified Real2Sim scenes. Never edit the parent."""

import hashlib, json, re
from pathlib import Path
from real2sim.engine import OUTPUT, REPO, read, write
from real2sim.schemas.scene import check
from .checks import checked_scene, verify_ready, digest

INDEX = REPO / "runtime/scene-catalog"


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def describe(folder):
    folder = folder.resolve(strict=True)
    check(OUTPUT in folder.parents, "Expect a registered episode under exp_output")
    scene = checked_scene(folder)
    verify_ready(folder, scene)
    record = digest(folder, ["work/scene.json", "work/visual.json"])
    assets = {k: fingerprint([v, scene.physics[k]]) for k, v in scene.assets.items()}
    revision = fingerprint([record, assets])
    key = scene.spec["base_scene_id"] + "-" + revision[:16]
    return scene, dict(
        id=key,
        episode=str(folder),
        revision=revision,
        assets=assets,
        receipts=record,
        task=scene.spec["task"],
        source=scene.spec["asset_source"],
    )


def register(folder):
    _, record = describe(folder)
    INDEX.mkdir(exist_ok=True, parents=True)
    dest = INDEX / (record["id"] + ".json")
    if dest.exists():
        check(read(dest) == record, "Version already registered elsewhere")
    else:
        write(dest, record)
    return record


def get(key):
    check(
        isinstance(key, str)
        and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*-[0-9a-f]{16}", key),
        "Invalid scene ID",
    )
    record = read(INDEX / (key + ".json"))
    scene, actual = describe(Path(record["episode"]))
    check(key == actual["id"] and record == actual, "Stale scene version")
    return scene, record
