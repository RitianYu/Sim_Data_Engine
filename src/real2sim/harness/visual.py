"""Versioned visual sign-off. Scoring, physics and blind voting are separate concerns."""

from pathlib import Path

from real2sim import engine
from real2sim.assets.factory import checksum
from real2sim.schemas.scene import check

from . import realism, study

DIMENSIONS = (
    "geometry",
    "materials",
    "lighting",
    "layout",
    "detail",
    "imaging",
    "background",
)


def master(p):
    return (p / "visual.json").is_file()


def movie(p):
    return (p / "fit.json").is_file()


def navigation(p):
    return (p / "navigation.json").is_file()


def receipt(p):
    if movie(p):
        return checksum(p / "fit.json")
    return checksum(p / ("visual.json" if master(p) else "checks.json"))


def authored_views(spec):
    """Manual create orders attach the final Cycles pair to the same sign-off."""
    if "art" not in spec:
        return {}
    refs = [
        Path(f) for f, e in spec["evidence"].items() if e["kind"] == "visual_manifest"
    ]
    check(len(refs) == 1, "Missing manual visual manifest")
    latest = spec["art"]["rounds"][-1]
    return {
        "cycles:novel_" + k: (refs[0].parent / latest[k]).resolve(strict=True)
        for k in ("wide", "detail")
    }


def form(p):
    """Generate from live outputs. The caller cannot choose which views are mandatory."""
    if movie(p):
        from .demo_fit import review_views

        images, required = review_views(p)
        stage = "replay"
    elif master(p):
        spec = study.validate(p)
        check(not spec["draft"], "Draft renders cannot be signed")
        plan = engine.read(p / "plan.json")
        design = engine.read(p / "design.json")
        required = design["must_have"]
        images = {
            f["key"]: p / "work" / f"{i}.png" for i, f in enumerate(plan["frames"])
        }
        check(
            {"novel_wide", "novel_detail"} <= images.keys(),
            "Missing context/detail views",
        )
        stage = "master"
    elif navigation(p):
        from real2sim.navigation.workflow import validate

        source, report = validate(p)
        images = {
            name: p / "rgb" / name
            for route in report["routes"]
            for name in route["images"]
        }
        required = source["requirements"]
        stage = "habitat"
    else:
        spec = engine.read(p / "request.json")
        images = {v: p / "preview" / (v + ".png") for v in realism.review_views(p)}
        images.update(authored_views(spec))
        required = (
            list(realism.subjects(p, spec))
            if "objects" in spec
            else [*realism.VIEWS[2:], "lighting", "manipulation area"]
        )
        stage = "isaac"
    return {
        "standard": study.STANDARD,
        "stage": stage,
        "receipt": receipt(p),
        "reviewer": "",
        "views": {
            v: {"sha256": checksum(file), "finding": "", "pass": None}
            for v, file in images.items()
        },
        "requirements": {
            x: {"view": "", "finding": "", "pass": None} for x in required
        },
        "inspection": {k: {"finding": "", "pass": None} for k in DIMENSIONS},
        "limitations": "",
        "blockers": [],
    }


def assess(p, report):
    expected = form(p)
    check(
        isinstance(report, dict) and set(report) == set(expected),
        "Incomplete VTT critique",
    )
    for k in ("standard", "stage", "receipt"):
        check(report[k] == expected[k], "Stale or mismatched " + k)
    name = "fit.json" if movie(p) else ("visual.json" if master(p) else "request.json")
    if navigation(p):
        name = "navigation.json"
    spec = engine.read(p / name)
    artist = (
        spec["source"]["artist"] if navigation(p)
        else spec.get("artist") or spec.get("art", {}).get("artist")
    )
    check(realism.text(artist), "Record the actual author before requesting review")
    check(
        realism.text(report["reviewer"])
        and report["reviewer"].strip().casefold() != artist.strip().casefold(),
        "Independent reviewer required",
    )
    check(
        realism.text(report["limitations"]), "Record limitations and inferred details"
    )
    check(
        isinstance(report["blockers"], list)
        and all(realism.text(x) for x in report["blockers"]),
        "List visual defects",
    )
    issues = list(report["blockers"])
    for group in ("views", "requirements", "inspection"):
        rows = report[group]
        check(
            isinstance(rows, dict) and rows.keys() == expected[group].keys(),
            "Review all " + group,
        )
        for key, item in rows.items():
            template = expected[group][key]
            check(
                isinstance(item, dict)
                and set(item) == set(template)
                and realism.text(item["finding"])
                and type(item["pass"]) is bool,
                "Missing visual finding: " + key,
            )
            if not item["pass"]:
                issues.append(key + " · " + item["finding"])
            if group == "views":
                check(template["sha256"] == item["sha256"], "Changed image " + key)
            if group == "requirements":
                view = item["view"]
                check(view in report["views"], "Missing view for " + key)
                if expected["stage"] == "isaac":
                    sensor = view.split("/")[-1]
                    if key in realism.VIEWS[2:]:
                        check(sensor == key, "Wrong sensor for " + key)
                    if key.startswith(("object/", "support/")):
                        check(
                            sensor in realism.VIEWS[3:],
                            "Show an actual wrist close-up for " + key,
                        )
    return {
        "standard": study.STANDARD,
        "stage": expected["stage"],
        "passed": not issues,
        "issues": issues,
        "views": len(report["views"]),
    }


def review_status(p, stamp):
    """Show the recorded outcome and repair path without changing release state."""
    if stamp["stage"] == "rejected":
        record = p / (
            "assessment.json" if master(p) or movie(p) or navigation(p) else "review.json"
        )
        if not record.is_file():
            return stamp
        decision = engine.read(record)
        problems = decision.get("quality", {}).get("issues", [])
        if not problems:
            problems = decision.get("critique", {}).get("blockers", [])
        if master(p):
            action = "Correct the findings. Render a new directory with --previous " + str(p)
        elif movie(p):
            action = "Revise the source of the defect, rerender and submit a fresh replay."
        elif navigation(p):
            action = "Correct the findings and run navigation build in a new directory."
        else:
            action = "Correct the findings, rebuild and review a new scene."
        return dict(stamp, issues=problems or [decision.get("note", "Review rejected")], next=action)
    if stamp["stage"] == "review_required":
        return dict(stamp, next="Independent review: agent critique-form " + str(p))
    return stamp


def endpoint(p):
    if navigation(p):
        return "scene"
    return "replay" if movie(p) else "visual"


def sign(p, decision, note, critique_file):
    check(
        engine.read(p / "status.json")["stage"] == "review_required"
        and realism.text(note),
        "Expected pending master review",
    )
    check(decision in ("accept", "reject"), "Invalid review action")
    if decision == "accept":
        check(critique_file, "Use --critique with independent review")
    if movie(p):
        check(engine.read(p / "fit.json").get("master"), "Preview cannot be signed")
    data = {"decision": decision, "note": note}
    if critique_file:
        data["critique"] = engine.read(critique_file)
        data["quality"] = assess(p, data["critique"])
        check(
            decision == "reject" or data["quality"]["passed"],
            "Unresolved visual defects",
        )
    engine.write(p / "assessment.json", data)
    if decision == "reject":
        engine.status(p, "rejected", through=endpoint(p))
        return data
    engine.write(
        p / "release.json",
        {
            "through": endpoint(p),
            "standard": study.STANDARD,
            "visual": receipt(p),
            "assessment": checksum(p / "assessment.json"),
        },
    )
    engine.status(p, endpoint(p), through=endpoint(p))
    return verify(p)


def verify(p):
    check(engine.read(p / "status.json")["stage"] == endpoint(p), "Visual review is not approved")
    release = engine.read(p / "release.json")
    check(
        release
        == {
            "through": endpoint(p),
            "standard": study.STANDARD,
            "visual": receipt(p),
            "assessment": checksum(p / "assessment.json"),
        },
        "Changed master receipt",
    )
    data = engine.read(p / "assessment.json")
    result = assess(p, data["critique"])
    check(
        data["decision"] == "accept" and result["passed"] and result == data["quality"],
        "Invalid master assessment",
    )
    result = {
        "through": endpoint(p),
        "sft_eligible": False,
        "visual": result,
        "physics_verified": False,
        "task_verified": False,
    }
    if navigation(p):
        result.update(simulator="habitat", navigation_verified=True, collision_verified=True)
    return result


def bind(req, folder):
    """Attach reference, calibration, editable source, frozen geometry and independent review."""
    folder = Path(folder).resolve(strict=True)
    check(master(folder) and not movie(folder), "A scene requires an approved master")
    verify(folder)
    spec = engine.read(folder / "visual.json")
    req["master"] = str(folder)
    req["reference_kind"] = spec["kind"]
    req["artist"] = spec["artist"]
    files = study.snapshot(
        [folder / n for n in ("release.json", "visual.json", "assessment.json")]
    )
    for path, h in {**spec["inputs"], **spec["files"], **files}.items():
        req["evidence"][path] = {"kind": "visual_source", "sha256": h}
    req["master_version"] = files[str(folder / "release.json")]


def qualification(p, req, quality):
    """A visual receipt never attests to a grasp or a rollout."""
    issues = list(quality["issues"])
    if req["mode"] != "create":
        issues.append("Derivative scene, not a new base")
    if "master" not in req and "art" not in req:
        issues.append("Missing reference-led authoring evidence")
    if quality["stage"] != "isaac":
        issues.append("Missing native camera inspection")
    if not req.get("objects"):
        issues.append("No manipulation subjects")
    return {"passed": not issues, "reasons": issues, "standard": study.STANDARD}
