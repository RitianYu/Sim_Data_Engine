"""Compute attempt, target and scene metrics without inflating the denominator."""

import time
from collections import Counter
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, write

from .batch import cohort
from .certify import require
from .release import tab


def summary(root, batches, output, final=False):
    output.mkdir(parents=True)
    source = read(root / "input.json")
    lib = Path(read(root / "destination.json")["root"])
    expected = cohort(source)
    assets = {}
    trials = []
    evidence = []
    for k, m in source.items():
        f = lib / "scenes" / Path(m["source"]).name
        b = read(f / "build.json")
        for o, info in b["objects"].items():
            row = {
                "scene": k,
                "object": o,
                "title": m["title"],
                "candidate": m["expected"][o],
                "version": info["version"],
                "method": info["method"],
                "support": read(f / "pick_inventory.json")["objects"][o]["support"],
                "mass_kg": info["mass_kg"],
                "mass_source": info["sources"]["mass_kg"],
                "attempts": 0,
                "first": "",
                "passed": 0,
                "proof": "",
            }
            assets[k, o] = row
            proof = lib / "proofs" / k / o / "proof.json"
            if proof.is_file():
                data = read(proof)
                score = data["score"]
                row["proof"] = str(proof.relative_to(lib))
                evidence.append(
                    {
                        "scene": k,
                        "object": o,
                        "arm": score["arm"],
                        "peak_mm": score["peak"],
                        "postroll": score["rate"],
                        "shift_mm": score["relative_mm"],
                        "turn_deg": score["relative_deg"],
                        "lift_mm": data["timeline"][-1]["lift_mm"],
                        "steps": score["steps"],
                        "images": len(data["timeline"]) * 3,
                        "ticks": data["windows"]["all"]["samples"],
                        "source": data["raw"],
                    }
                )
    for b in batches:
        for j in read(root / b["jobs"]):
            name = j["id"]
            d = root / b["batch"] / name
            out = d / "outcome.json"
            raw = read(out) if out.is_file() else {"status": "pending"}
            k, o = j["scene"], j["object"]
            recorded = assets[k, o]
            scene = lib / "scenes" / Path(source[k]["source"]).name
            status = raw["status"]
            if j["path"] != read(scene / "source.json")["build"]:
                status = "superseded"
            elif status == "plan_failed":
                log = d / "run/work/plan/log"
                msg = raw.get("error", "")
                if "non-zero exit status" in msg and (
                    not log.exists()
                    or not any(
                        x in log.read_text(errors="replace")
                        for x in ("no IK ", "cuRobo failed to plan")
                    )
                ):
                    status = "error"
            score = read(d / "score.json") if (d / "score.json").is_file() else {}
            trials.append(
                {
                    "scene": k,
                    "object": o,
                    "batch": b["batch"],
                    "id": name,
                    "host": raw.get("host"),
                    "status": status,
                    "steps": score.get("steps"),
                    "arm": raw.get("arm"),
                    "physical": score.get("physical"),
                    "extended": score.get("extended"),
                    "peak_mm": score.get("peak"),
                    "stopped": score.get("stopped"),
                    "wall_s": raw.get("elapsed"),
                    "raw": str(d),
                }
            )
            if status in ("failed", "passed", "motion_review", "plan_failed"):
                if not recorded["attempts"]:
                    recorded["first"] = status
                recorded["attempts"] += 1
                recorded["passed"] += int(status == "passed")
    counts = Counter(x["status"] for x in trials)
    picks = [r for r in assets.values() if r["candidate"]]
    physical = [
        t for t in trials if t["status"] in ("failed", "motion_review", "passed")
    ]
    report = {
        "scenes": len(source),
        "instances": len(assets),
        "candidates": len(picks),
        "versions": len({r["version"] for r in assets.values()}),
        "rebuilt": sum(r["method"] != "retained" for r in assets.values()),
        "targets_verified": len(evidence),
        "scenes_with_pick": len({r["scene"] for r in evidence}),
        "scenes_complete": sum(
            all(assets[k, o]["proof"] for o, c in m["expected"].items() if c)
            for k, m in source.items()
        ),
        "statuses": dict(counts),
        "first": dict(Counter(r["first"] for r in picks)),
        "attempts": len(trials),
        "physical_runs": len(physical),
        "physx_both": sum(bool(t["physical"] and t["extended"]) for t in physical),
        "arms": dict(Counter(r["arm"] for r in evidence)),
        "max_peak_mm": max(r["peak_mm"] for r in evidence),
        "min_contact": min(r["postroll"] for r in evidence),
        "max_shift_mm": max(r["shift_mm"] for r in evidence),
        "max_turn_deg": max(r["turn_deg"] for r in evidence),
        "min_lift_mm": min(r["lift_mm"] for r in evidence),
        "images": sum(r["images"] for r in evidence),
        "ticks": sum(r["ticks"] for r in evidence),
        "seconds_to_last_trial": max(
            (Path(r["raw"]) / "outcome.json").stat().st_mtime
            for r in trials
            if (Path(r["raw"]) / "outcome.json").exists()
        )
        - (root / "input.json").stat().st_mtime,
        "time": time.time(),
        "physical_worker_hours": sum(r["wall_s"] or 0.0 for r in trials) / 3600,
        "retries": sum(r["attempts"] > 1 for r in picks),
        "median_attempts": float(np.median([r["attempts"] for r in picks])),
    }
    tab(output / "assets.tsv", list(assets.values()))
    tab(output / "attempts.tsv", trials)
    tab(output / "verified.tsv", evidence)
    write(output / "summary.json", report, exclusive=True)
    if final:
        require(
            not counts["pending"]
            and report["scenes_complete"] == expected["scenes"]
            and len(assets) == expected["objects"]
            and len(picks) == len(evidence) == expected["targets"]
            and all(r["passed"] and r["proof"] for r in picks),
            "unresolved coverage",
        )
    return report
