"""Read-only reproduction of pre-VTT review receipts. Never used to accept a candidate."""

from real2sim.assets.factory import checksum
from real2sim.engine import read
from real2sim.schemas.scene import check, number

from .realism import VIEWS, review_views, subjects, text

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
