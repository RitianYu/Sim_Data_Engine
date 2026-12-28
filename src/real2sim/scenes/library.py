"""Pinned local USD records, with content checks on every build and verification."""

from pathlib import Path
import hashlib, json, os
from real2sim.schemas.scene import check, identifier

REVISION = "c87614185fef57102b9c9dc1d44b5fa7a2a5d844"


def root():
    return Path(os.environ["REAL2SIM_ASSETS"]) / "simready/nvidia" / REVISION


def lookup(name, category):
    check(identifier(name), "Invalid library ID")
    data = json.loads((root() / "registry.json").read_text())
    check(
        name in data and data[name]["category"] == category,
        "Unavailable or incompatible asset " + name,
    )
    record = data[name]
    check(
        record["axis"] == "Z"
        and record["meters_per_unit"] > 0
        and record["materials"]
        and all(record["materials"]),
        "Unusable USD metadata",
    )
    check(
        record["path"] in record["sha256"]
        and set(record["resources"]) <= record["sha256"].keys(),
        "Missing USD dependencies",
    )
    validate_files(name, record["sha256"])
    return dict(record, id=name, revision=REVISION)


def validate_files(name, files):
    check(identifier(name) and files, "Invalid asset file set")
    for key, expected in files.items():
        path = (root() / key).resolve(strict=True)
        check(root() / name in path.parents, "External dependency")
        with path.open("rb") as f:
            check(
                hashlib.file_digest(f, "sha256").hexdigest() == expected,
                "Changed library file " + key,
            )


def verify(bundle):
    for item in bundle.assets.values():
        if item["source"] == "simready":
            usd = item["usd"]
            check(
                lookup(usd["id"], item["category"]) == usd, "Stale USD catalog record"
            )


def search(category=None):
    catalog = json.loads((root() / "registry.json").read_text())
    rows = []
    for name, v in sorted(catalog.items()):
        if category and v["category"] != category:
            continue
        r = lookup(name, v["category"])
        dims = [round(b - a, 6) for a, b in zip(*r["bounds_m"], strict=True)]
        rows.append(
            dict(id=name, category=r["category"], size_xyz_m=dims, license=r["license"])
        )
    return rows


def index(receipt, gpu):
    from real2sim import engine
    from uuid import uuid4

    check(receipt["revision"] == REVISION, "Unexpected library version")
    entries = receipt["assets"]
    check(
        entries and {p.name for p in root().iterdir() if p.is_dir()} == set(entries),
        "Cache inventory mismatch",
    )
    for name, row in entries.items():
        check(identifier(row["category"]), "Invalid category")
        validate_files(name, row["sha256"])
        check(
            set(row["sha256"])
            == {
                str(p.relative_to(root()))
                for p in (root() / name).rglob("*")
                if p.is_file()
            },
            "Unexpected files in " + name,
        )
    out = engine.OUTPUT / ("index-" + uuid4().hex[:12])
    (out / "work").mkdir(parents=True, exist_ok=False)
    print("INDEX", out, flush=True)
    engine.write(out / "receipt.json", receipt)
    data = engine.kit(out, "inspect", gpu, "index_usd.py", root())
    check(data.keys() == entries.keys(), "Missing SimReady USD")
    for name, item in data.items():
        row = entries[name]
        validate_files(name, row["sha256"])
        check(
            item["materials"]
            and all(item["materials"])
            and set(item["resources"]) <= row["sha256"].keys()
            and item["path"] in row["sha256"],
            "Invalid dependencies",
        )
        item.update(
            category=row["category"],
            sha256=row["sha256"],
            license="CC-BY-4.0",
            source="https://huggingface.co/datasets/nvidia/simready-assets/tree/"
            + REVISION
            + "/"
            + name,
        )
    engine.write(out / "registry.json", data)
    path = root() / "registry.json"
    if path.exists():
        check(engine.read(path) == data, "Local catalog differs from pinned records")
    else:
        engine.write(path, data)
