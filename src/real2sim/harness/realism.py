"""Evidence for reference-led Blender authoring and independent Isaac image review."""

from pathlib import Path

from real2sim.assets.factory import checksum
from real2sim.engine import REPO, read
from real2sim.inputs.request import inspect_media
from real2sim.schemas.scene import check, number, vector

WEIGHTS = {
    "geometry": 20,
    "materials": 25,
    "lighting": 20,
    "layout": 15,
    "detail": 10,
    "imaging": 10,
}
PHOTO_TARGET = 85
MIN_SCORE = 8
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
        and set(doc) - {"sourcing"} == {"references", "assets", "artist", "critic", "rounds"},
        "Invalid visual brief fields",
    )
    check(
        text(doc["artist"])
        and text(doc["critic"])
        and doc["artist"].strip() != doc["critic"].strip(),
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


def form(p):
    """Bind a blank, intentionally incomplete critique to unmodified view bytes."""
    report = {
        "reviewer": "",
        "views": {
            v: {"sha256": checksum(p / "preview" / (v + ".png")), "finding": ""}
            for v in review_views(p)
        },
        "scores": {k: None for k in WEIGHTS},
        "limitations": "",
        "blockers": [],
    }

    if (p / "request.json").exists():
        req = read(p / "request.json")
        if req.get("mode") == "create" and "art" in req:
            report["baseline"] = {
                key: {
                    "view": key if key == "cam_head" else "",
                    "photo": None,
                    "comparison": "",
                    "score": None,
                }
                for key in subjects(p, req)
            }
    return report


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


def baseline(p, report, points):
    """Assess a production base independently of a valid static scene receipt."""
    req = read(p / "request.json")
    issues = []
    if req.get("mode") != "create" or "art" not in req:
        return {"passed": False, "reasons": ["Requires a reference-led create scene"]}
    if points < PHOTO_TARGET:
        issues.append(f"Photo score {points} < {PHOTO_TARGET}")
    if report.get("blockers"):
        issues.append("Unresolved visual blockers")
    for key, score in report.get("scores", {}).items():
        if score < MIN_SCORE:
            issues.append(f"{key} {score} < {MIN_SCORE}")
    pairs = report.get("baseline")
    if pairs is None:
        return {"passed": False, "reasons": issues + ["Missing per-subject review"]}
    check(
        isinstance(pairs, dict) and set(pairs) == set(subjects(p, req)),
        "Review every subject and camera",
    )
    check(
        report["reviewer"].strip().casefold()
        != req["art"]["artist"].strip().casefold(),
        "Independent baseline reviewer required",
    )
    photos = {
        i for i, ref in enumerate(req["art"]["references"], 1) if ref["role"] == "photo"
    }
    details = set()
    for key, item in pairs.items():
        check(
            isinstance(item, dict)
            and set(item) == {"photo", "view", "comparison", "score"},
            "Invalid comparison for " + key,
        )
        ref, view, score = item["photo"], item["view"], item["score"]
        check(
            text(item["comparison"]) and text(view) and view in report["views"],
            "Missing comparison or unknown view for " + key,
        )
        sensor = view.split("/")[-1]
        check(
            sensor in VIEWS[2:] and (key not in VIEWS[2:] or sensor == key),
            "Wrong sensor for " + key,
        )
        check(
            type(ref) is int and ref in photos, "Expected real photo index for " + key
        )
        if key.startswith(("object/", "support/")):
            details.add(ref)
        check(
            score is None or (number(score) and 0 <= score <= 10),
            "Invalid subject score for " + key,
        )
        if key not in ("lighting", "cam_head") and not (
            view.startswith("inspection/") and sensor in VIEWS[3:]
        ):
            issues.append(key + " lacks wrist close-up")
        if score is None:
            issues.append(key + " unassessed")
        elif score < MIN_SCORE:
            issues.append(f"{key} {score} < {MIN_SCORE}")
    if not details.difference({pairs["cam_head"]["photo"]}):
        issues.append("Need distinct real context and detail references")
    if not any(k.startswith("object/") for k in pairs):
        issues.append("No manipulation subjects")
    return {"passed": not issues, "reasons": issues}


def critique(p, report):
    """Check evidence coverage. A photo score does not imply a physics result."""
    check(
        set(report) - {"baseline"}
        == {"reviewer", "views", "scores", "limitations", "blockers"},
        "Unexpected critique fields",
    )
    check(
        text(report["reviewer"]) and text(report["limitations"]),
        "Reviewer and limitations required",
    )
    check(set(report["views"]) == set(review_views(p)), "Review every requested view")
    for view, item in report["views"].items():
        check(
            text(item["finding"])
            and item["sha256"] == checksum(p / "preview" / (view + ".png")),
            "Stale or missing image review for " + view,
        )
    values = report["scores"]
    check(
        set(values) == set(WEIGHTS)
        and all(number(x) and 0 <= x <= 10 for x in values.values()),
        "Require six scores between zero and ten",
    )
    check(
        isinstance(report["blockers"], list)
        and all(text(x) for x in report["blockers"]),
        "List blocking defects",
    )
    total = round(sum(WEIGHTS[k] * v for k, v in values.items()) / 10, 2)
    quality = {
        "points": total,
        "photo_target": total >= PHOTO_TARGET and not report["blockers"],
    }
    return quality
