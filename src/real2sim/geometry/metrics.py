"""Aggregate read-only measurements without rewriting the frozen inventory."""

from collections import Counter


def hands(obj):
    return [r for r in obj["regions"] if r["source"] != "geometry"]


def options(obj):
    if not obj["eligible"] or obj["defects"] or obj["base"]["status"] != "near":
        return []
    return [r["source"] for r in hands(obj) if r["grade"] in ("A", "B")]


def panel_review(panel):
    return (
        panel["p95_mm"] is None
        or panel["p95_mm"] > 1
        or not panel["exposed"]
        or panel["missing"] > 0.05 * panel["exposed"]
    )


def primary(obj):
    return bool(
        obj["defects"]
        or obj["base"]["status"] != "near"
        or (obj["eligible"] and obj["endpoint"]["grade"] in ("C", "D", "U"))
    )


def structural(s):
    return bool(
        s["defects"]
        or any(not r["same_source"] for r in s["rig"].values())
        or any(x["intersects"] for x in s["pairs"])
    )


def extra_review(s, obj):
    return structural(s) or panel_review(s["panels"][obj["panel"]])


def kind(obj):
    vals = [d for r in hands(obj) for d in r.get("pads_mm", ())]
    a, b = any(x > 1 for x in vals), any(x < -1 for x in vals)
    return (
        "mixed"
        if a and b
        else "gap"
        if a
        else "intrusion"
        if b
        else "within"
        if vals
        else "untested"
    )


def stats(scenes):
    all_objects = [(s, o) for s in scenes for o in s["objects"].values()]
    objects = [o for _, o in all_objects]
    candidates = [o for o in objects if o["eligible"]]
    endpoints = [v for o in candidates for v in hands(o)]
    panels = [p for s in scenes for p in s["panels"].values()]
    structure = [p for s in scenes for p in s["structure"].values()]
    choices = [(s, o) for s, o in all_objects if options(o)]
    strict = [(s, o) for s, o in choices if not extra_review(s, o)]

    def nsc(pred):
        return sum(any(pred(o) for o in s["objects"].values()) for s in scenes)

    def nset(items):
        return len({s["id"] for s, _ in items})

    def exceeds(o):
        return o["eligible"] and o["endpoint"]["grade"] in ("C", "D")

    def top(o):
        return o["nominal"]["grade"] in ("C", "D")

    def by(items):
        return dict(Counter(items))

    def above(row, level):
        return (row["p95_mm"] or 0) > level

    return {
        "scenes": len(scenes),
        "objects": len(objects),
        "geometries": len({o["geometry"] for o in objects}),
        "candidates": len(candidates),
        "non_candidates": len(objects) - len(candidates),
        "endpoint_grades": by(o["endpoint"]["grade"] for o in candidates),
        "endpoints": len(endpoints),
        "by_arm": by(r["source"] for r in endpoints),
        "flagged_endpoints": sum(r["grade"] in ("C", "D") for r in endpoints),
        "flagged_objects": sum(map(exceeds, objects)),
        "flagged_scenes": nsc(exceeds),
        "flagged_meshes": len({o["geometry"] for o in objects if exceeds(o)}),
        "severe_scenes": nsc(lambda o: o["eligible"] and o["endpoint"]["grade"] == "D"),
        "all_arms_exceed": sum((o["endpoint"]["best_mm"] or 0) > 1 for o in candidates),
        "kind": by(kind(o) for o in candidates),
        "gap_scenes": nsc(lambda o: kind(o) in ("gap", "mixed")),
        "intrusion_scenes": nsc(lambda o: kind(o) in ("intrusion", "mixed")),
        "probes": sum(o["nominal"]["count"] for o in objects),
        "probe_grades": by(o["nominal"]["grade"] for o in objects),
        "probe_exceeds": sum(map(top, objects)),
        "probe_scenes": nsc(top),
        "base": by(o["base"]["status"] for o in objects),
        "base_offset_scenes": nsc(
            lambda o: o["base"]["status"] in ("suspended", "intrusion")
        ),
        "defective": sum(bool(o["defects"]) for o in objects),
        "defect_scenes": nsc(lambda o: bool(o["defects"])),
        "environment_mesh_issues": sum(len(s["defects"]) for s in scenes),
        "primary_objects": sum(map(primary, objects)),
        "primary_scenes": nsc(primary),
        "primary_meshes": len({o["geometry"] for o in objects if primary(o)}),
        "primary_or_probe": sum(primary(o) or top(o) for o in objects),
        "primary_or_probe_scenes": nsc(lambda o: primary(o) or top(o)),
        "shortlist": len(choices),
        "shortlist_scenes": nset(choices),
        "shortlist_arms": sum(len(options(o)) for _, o in choices),
        "conservative": len(strict),
        "conservative_scenes": nset(strict),
        "empty": [
            s["id"] for s in scenes if not any(map(options, s["objects"].values()))
        ],
        "panels": len(panels),
        "panel_gt1": sum(above(p, 1) for p in panels),
        "panel_gt3": sum(above(p, 3) for p in panels),
        "panel_gt1_scenes": sum(
            any(above(p, 1) for p in s["panels"].values()) for s in scenes
        ),
        "panel_gt3_scenes": sum(
            any(above(p, 3) for p in s["panels"].values()) for s in scenes
        ),
        "panel_review": sum(map(panel_review, panels)),
        "panel_review_scenes": sum(
            any(map(panel_review, s["panels"].values())) for s in scenes
        ),
        "panels_with_missing": sum(p["missing"] > 0 for p in panels),
        "frame_parts": len(structure),
        "frame_unmeasured": sum(p["p95_mm"] is None for p in structure),
        "frame_gt3": sum(above(p, 3) for p in structure),
        "primary_or_panel_scenes": sum(
            any(map(primary, s["objects"].values()))
            or structural(s)
            or any(map(panel_review, s["panels"].values()))
            for s in scenes
        ),
        "pairs": sum(len(s["objects"]) * (len(s["objects"]) - 1) // 2 for s in scenes),
        "narrow_pairs": sum(len(s["pairs"]) for s in scenes),
        "intersections": sum(r["intersects"] for s in scenes for r in s["pairs"]),
        "fingers": sum(len(s["rig"]) for s in scenes),
        "rig_mismatch": sum(
            not v["same_source"] for s in scenes for v in s["rig"].values()
        ),
    }
