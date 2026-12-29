"""Review frozen descriptions against images, command semantics and feedback separately."""

import re
from pathlib import Path

from real2sim.motion.io import read, turn, write
from real2sim.motion.verify import check

from .author import STYLES, digest, frozen

RUBRIC = """Two digits per style: visible evidence (0 contradicted or ungrounded, 1 compatible, 2 discriminative cue) and intended action (0 conflicts, 1 too vague or incomplete, 2 consistent with main arm, direction and gripper event). A third binary digit is whether the description identifies a concrete ambiguity, correction, comparison or probe that guides this decision. Feedback M=observed, N=not as expected, U=uncertain. Eligibility requires evidence>=1, intent=2 and reached. Any explicit poor demonstration is excluded in addition."""


def summarize(code, status, bad_action=False):
    check(
        isinstance(code, str)
        and len(code) == 3
        and code[0] in "012"
        and code[1] in "012"
        and code[2] in "01",
        "review rubric",
    )
    e, a, c = map(int, code)
    ok = e > 0 and a == 2
    return dict(
        evidence=e,
        intent=a,
        context=c,
        consistent=ok,
        supervise=ok and status == "reached" and not bad_action,
    )


def privileged_hint(text, command, *, measured_states=None, include_gap=False):
    """Conservative filter. Semantic review is still required for factual claims."""
    if re.search(r"\b(?:commands?|commanded|issued|setpoint|instructed)\b", text, re.I):
        return "explicit command reference"
    if measured_states is not None:
        from .history import NUMBER, measured

        for hit in NUMBER.finditer(text):
            axes = (
                {"roll", "pitch", "yaw"}
                if hit["unit"].lower().startswith("rad")
                else {"x", "y", "z"}
            )
            same = any(
                v and abs(v) == float(hit["num"])
                for name, a in command.items()
                if name.endswith("_arm")
                for k, v in a.items()
                if k in axes
            )
            if same and not measured(
                text, hit, *measured_states, include_gap=include_gap
            ):
                return "possible copied delta"
        return None
    values = {
        abs(v)
        for k, a in command.items()
        if k.endswith("_arm")
        for v in a.values()
        if v
    }
    for token in re.findall(
        r"(?<!\w)\d+(?:\.\d+)?(?=\s*(?:cm|rad(?:ians?)?|centimeters?)\b)", text, re.I
    ):
        if float(token) in values:
            return "possible copied delta"
    return None


def narrative(hvp, i):
    check(
        isinstance(hvp, str)
        and re.fullmatch("[012x]{3}", hvp)
        and (i > 0 or hvp[0] == "x"),
        "history/vision/progress score",
    )
    h, v, p = hvp
    return dict(
        history=h,
        visual=v,
        progress=p,
        grounded=h != "0" and v in "12" and p in "12",
        feedback_covered=i == 0 or h in "12",
    )


def assess(out, reviewer, rows):
    idx, pairs = frozen(out)
    check(
        idx["mode"] == "teacher" or idx["policy"] == "reconcile",
        "observations are not policy explanations",
    )
    root = Path(idx["source"]) / "run"
    check(
        len(rows) == len(pairs)
        and reviewer
        and reviewer != read(out / "seal.json")["author"],
        "independent review",
    )
    results = []
    for i, row in enumerate(rows):
        check(
            i == row["turn"]
            and row["note"].strip()
            and row["feedback"] in ("M", "N", "U")
            and type(row["avoid"]) is bool,
            "review order",
        )
        path = turn(root, i)
        result = read(path / "result.json")
        status = result["outcome"]
        check(
            result["end"] == read(turn(root, i + 1) / "obs.json")["step"],
            "feedback timing",
        )
        scores = {s: summarize(row[s], status, row["avoid"]) for s in STYLES}
        if idx["mode"] == "expert":
            command = read(path / "decision.json")["action"]
            states = None
            if idx.get("numeric_review") in (
                "measured_history",
                "measured_pose_and_gap",
            ):
                states = (
                    read(turn(root, i - 1) / "obs.json")["state"] if i else None,
                    read(path / "obs.json")["state"],
                )
            for style in STYLES:
                issue = privileged_hint(
                    pairs[i][style],
                    command,
                    measured_states=states,
                    include_gap=idx.get("numeric_review") == "measured_pose_and_gap",
                )
                scores[style]["exposure"] = issue
                if issue:
                    scores[style]["supervise"] = False
        if "hvp" in row or idx["mode"] == "expert":
            facts = narrative(row.get("hvp"), i)
            scores["detailed"]["narrative"] = facts
            if not facts["grounded"]:
                scores["detailed"]["supervise"] = False
        if "basis" in row or idx["mode"] == "expert":
            basis = row.get("basis")
            check(
                isinstance(basis, str) and re.fullmatch("[GUCA]{2}", basis),
                "missing visual support review",
            )
            for style, code in zip(STYLES, basis, strict=True):
                scores[style]["basis"] = code
                if code != "G":
                    scores[style]["supervise"] = False
        results.append(
            dict(
                **row,
                scores=scores,
                status=status,
                start=result["start"],
                end=result["end"],
            )
        )
    return dict(
        reviewer=reviewer,
        rubric=RUBRIC,
        seal=digest(read(out / "seal.json")),
        rows=results,
    )


def parse(lines):
    result = []
    for item in lines.splitlines():
        i, a, b, f, avoid, note = item.split(maxsplit=5)
        check(avoid in ("0", "1"), "avoid flag")
        extra = {}
        if note.startswith("HVP="):
            tag, note = note.split(maxsplit=1)
            extra["hvp"] = tag[4:]
        if note.startswith("BASIS="):
            tag, note = note.split(maxsplit=1)
            extra["basis"] = tag[6:]
        result.append(
            dict(
                **extra,
                turn=int(i),
                compact=a,
                detailed=b,
                feedback=f,
                avoid=avoid == "1",
                note=note,
            )
        )
    return result


def review(out, reviewer, lines):
    report = assess(out, reviewer, parse(lines))
    write(out / "review.json", report, exclusive=True)


def checked(out):
    data = read(out / "review.json")
    rows = [
        {
            k: r[k]
            for k in (
                "turn",
                "compact",
                "detailed",
                "feedback",
                "avoid",
                "note",
                "hvp",
                "basis",
            )
            if k in r
        }
        for r in data["rows"]
    ]
    check(data == assess(out, data["reviewer"], rows), "stale review")
    return data["rows"]


def sequence_report(out, reviewer, verdicts):
    idx, pairs = frozen(out)
    check(
        idx.get("policy") == "reconcile" and idx["mode"] == "expert",
        "conditioned expert only",
    )
    check(
        isinstance(reviewer, str)
        and reviewer.strip()
        and reviewer != read(out / "seal.json")["author"],
        "independent sequence review",
    )
    rows = checked(out)
    check(set(verdicts) == set(STYLES), "review exactly compact and detailed")
    passed = dict(
        fast=bool(rows)
        and all(r["status"] == "reached" and not r["avoid"] for r in rows)
    )
    gaps = {}
    for name in STYLES:
        record = verdicts[name]
        check(
            set(record) == {"coherent", "note"}
            and type(record["coherent"]) is bool
            and isinstance(record["note"], str)
            and record["note"].strip(),
            "sequence verdict",
        )
        gaps[name] = [r["turn"] for r in rows if not r["scores"][name]["supervise"]]
        passed[name] = passed["fast"] and not gaps[name] and record["coherent"]
    coverage = {}
    if all("hvp" in r for r in rows):
        gaps_h = [
            r["turn"]
            for r in rows
            if not r["scores"]["detailed"]["narrative"]["feedback_covered"]
        ]
        coverage = dict(
            feedback_gaps=gaps_h,
            complete_detailed_feedback=passed["detailed"] and not gaps_h,
        )
    return dict(
        **coverage,
        reviewer=reviewer,
        review=digest(read(out / "review.json")),
        turns=len(pairs),
        verdicts=verdicts,
        gaps=gaps,
        passed=passed,
    )


def episode(out, reviewer, verdicts):
    report = sequence_report(out, reviewer, verdicts)
    write(out / "episode.json", report, exclusive=True)
    return report


def checked_episode(out):
    report = read(out / "episode.json")
    check(
        report == sequence_report(out, report["reviewer"], report["verdicts"]),
        "stale episode verdict",
    )
    return report
