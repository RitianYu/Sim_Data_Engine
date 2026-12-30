"""Evidence for reference-led Blender authoring and independent Isaac image review."""

from pathlib import Path

from real2sim.assets.factory import checksum
from real2sim.engine import REPO, read
from real2sim.inputs.request import inspect_media
from real2sim.schemas.scene import check, number, vector

VIEWS = ("room", "top", "cam_head", "cam_left_wrist", "cam_right_wrist")


def brief():
    return (REPO / "docs" / "visual-brief.md").read_text()


def text(value):
    return isinstance(value, str) and bool(value.strip())


def lighting(config):
    keys = {"sun", "fill", "sky", "panels"}
    check(
        isinstance(config, dict) and set(config) == keys,
        "Specify sun, fill, sky, panels",
    )
    for key in keys - {"panels"}:
        check(
            number(config[key]) and 0 <= config[key] <= 10, "Invalid light multiplier"
        )
    check(isinstance(config["panels"], list), "Expected lighting panels")
    for lamp in config["panels"]:
        check(
            set(lamp) == {"xyz", "xyz_deg", "size_m", "rgb", "intensity"},
            "Light fields",
        )
        check(
            vector(lamp["xyz"], 3)
            and vector(lamp["xyz_deg"], 3)
            and vector(lamp["size_m"], 2)
            and min(lamp["size_m"]) > 0
            and vector(lamp["rgb"], 3)
            and 0 <= min(lamp["rgb"]) <= max(lamp["rgb"]) <= 1
            and number(lamp["intensity"])
            and lamp["intensity"] > 0,
            "Invalid panel",
        )
    return config


def collect(manifest, req):
    """Seal actual photos, labeled synthetic concepts, provenance and Cycles revisions."""
    doc = read(manifest)
    check(
        isinstance(doc, dict)
        and set(doc) - {"sourcing"}
        == {"references", "assets", "artist", "critic", "rounds"},
        "Invalid visual brief fields",
    )
    check(
        text(doc["artist"])
        and text(doc["critic"])
        and doc["artist"].strip().casefold() != doc["critic"].strip().casefold(),
        "Independent Blender critique required",
    )
    files = req["evidence"]

    def add(name, kind, image=False):
        path = (manifest.parent / name).resolve(strict=True)
        check(path.is_file() and path.stat().st_size, "Empty visual evidence")
        data = {"kind": kind, "sha256": checksum(path)}
        if image:
            data.update(inspect_media("images", path))
        check(
            str(path) not in files or files[str(path)] == data,
            "Conflicting evidence roles",
        )
        files[str(path)] = data
        return data["sha256"]

    add(manifest, "visual_manifest")
    ref_hashes = set()
    check(isinstance(doc["references"], list), "List visual references")
    for ref in doc["references"]:
        check(
            ref["role"] in ("photo", "concept")
            and text(ref["source"])
            and text(ref["license"]),
            "Label source, license and reference type",
        )
        if ref["role"] == "concept":
            check(
                req["input_mode"] == "prompt" and ref.get("opt_in") is True,
                "A synthetic concept requires opt-in prompt input",
            )
            add(ref["prompt"], "generation_prompt")
        sha = add(ref["file"], ref["role"], True)
        check(sha not in ref_hashes, "Repeated reference")
        ref_hashes.add(sha)
    check(any(r["role"] == "photo" for r in doc["references"]), "Missing real photo")
    check(isinstance(doc["assets"], list), "Expected visual asset sources")
    for asset in doc["assets"]:
        check(
            text(asset["source"]) and text(asset["license"]),
            "Missing asset attribution",
        )
        add(asset["file"], "asset")
    rounds = doc["rounds"]
    check(
        isinstance(rounds, list) and len(rounds) >= 2,
        "Render, critique, revise and rerender",
    )
    seen = set(ref_hashes)
    sources = []
    for r in rounds:
        check(
            text(r["findings"])
            and text(r["change"])
            and number(r["seconds"])
            and r["seconds"] > 0,
            "Need visual feedback, changes and measured render time",
        )
        for view in ("wide", "detail"):
            h = add(r[view], "cycles", True)
            check(h not in seen, "Reused reference or render")
            seen.add(h)
        source = add(r["world"], "art_source")
        check(
            not sources or sources[-1] != source,
            "Each revision needs its own reviewed author snapshot",
        )
        sources.append(source)
    check(
        sources[-1] == checksum(Path(req["world"])),
        "Final author does not match reviewed work",
    )
    return doc


def review_views(p):
    meta = p / "support.json"
    poses = read(meta).get("inspection_poses", {}) if meta.exists() else {}
    return (
        *VIEWS,
        *(f"inspection/{label}/{sensor}" for label in poses for sensor in VIEWS[2:]),
    )


def asset_subjects(req, panels):
    """Derive the close-up checklist from the authored bodies and actual support geometry."""
    from . import objects

    occupied = set()
    names = []
    for name, obj in req["objects"].items():
        if obj.get("role") == "clutter" and name not in (
            req.get("target"),
            req.get("container"),
        ):
            continue
        names.append("object/" + name)
        occupied.add(
            objects.choose_panel(obj, objects.item(obj)[0], panels, name)["id"]
        )
    return [*names, *("support/" + key for key in sorted(occupied))]


def subjects(p, req):
    panels = read(p / "support.json")["panels"]
    return [*VIEWS[2:], "lighting", *asset_subjects(req, panels)]
