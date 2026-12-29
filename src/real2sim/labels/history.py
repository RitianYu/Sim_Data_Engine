"""Disambiguate a repeated number only when a measured historical claim supports it."""

import math
import re

NUMBER = re.compile(
    r"(?<![\w.])(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>cm|rad(?:ians?)?|centimeters?)\b",
    re.I,
)
DIRECTIONS = {
    "x": (r"advanced|forward(?:s)?", r"retreated|back(?:wards?)?"),
    "y": (r"left(?:ward)?", r"right(?:ward)?"),
    "z": (
        r"rose|raised|lifted|up(?:ward)?|ascended",
        r"descended|lowered|dropped|down(?:ward)?",
    ),
}
PAST = r"previous|last|earlier|measured|moved|travelled|shifted|descended|lowered|advanced|rose|ascended|raised|lifted|retreated|dropped|increased|decreased|narrowed|widened"
PLAN = r"next|will|should|would|must|now move|need|plan|propose|then|to move|to shift|to lift|to raise|to lower|check whether|if|move|lower|raise|lift|advance|descend|shift|rotate|increase|decrease"


def measured(text, hit, previous, current, *, include_gap=False):
    if not previous or not current:
        return False
    prefix = re.split(r"[.!?;]\s+|\n", text[: hit.start()].lower())[-1]
    suffix = text[hit.end() :].lower()
    prefix = re.sub(r"\b(previous|last|earlier) move\b", r"\1 motion", prefix)
    if include_gap:
        prefix = re.sub(
            r"\b(previous|last|earlier) (?:lift|raise|shift|descent)\b",
            r"\1 motion",
            prefix,
        )
    if not re.search(r"\b(?:" + PAST + r")\b", prefix) or re.search(
        r"\b(?:" + PLAN + r")\b", prefix
    ):
        return False
    arms = set(
        re.findall(r"\b(left|right) (?:arm|wrist|gripper|hand|fingers)\b", prefix)
    )
    if len(arms) != 1:
        return False
    arm = arms.pop()
    value = float(hit["num"])
    unit = hit["unit"].lower()
    # Scope the verb to this number, ignoring earlier clauses and other quantities.
    local = re.split(r"[,;]|\b(?:while|and|as|with|then)\b", prefix)[-1]
    local = re.sub(r"\b(?:left|right) (?:arm|wrist|gripper|hand|fingers)\b", "", local)
    if include_gap and not unit.startswith("rad"):
        stable = re.search(
            r"\b(?:maintaining|maintained|preserving|kept) (?:a |the )?$", local
        ) and re.match(r"\s+(?:gripper |finger )?(?:gap|opening|width)\b", suffix)
        stable = stable or re.search(
            r"\b(?:gap|width|opening) (?:was |remained )?unchanged at\s*$", local
        )
        if stable:
            return all(
                math.isclose(v[arm + "_gripper"]["width"], value, abs_tol=1e-6)
                for v in (previous, current)
            )
    candidates = []
    if unit.startswith("rad"):
        for axis in ("roll", "pitch", "yaw"):
            if re.search(r"\b" + axis + r"\b", local):
                if re.search(r"\bincreased\b", local):
                    candidates.append((axis, 1))
                if re.search(r"\bdecreased\b", local):
                    candidates.append((axis, -1))
    else:
        for axis, directions in DIRECTIONS.items():
            for sign, pattern in zip((1, -1), directions, strict=True):
                if re.search(r"\b(?:" + pattern + r")\b", local):
                    candidates.append((axis, sign))
        if re.match(r"\s+descent\b", suffix):
            candidates.append(("z", -1))
        if re.match(r"\s+ascent\b", suffix):
            candidates.append(("z", 1))
        if re.search(r"\b(?:gripper|gap|width)\b", prefix) and re.search(
            r"\b(?:narrowed|widened|increased|decreased)\b.*\bto\s*$", prefix
        ):
            return not candidates and math.isclose(
                current[arm + "_gripper"]["width"], value, abs_tol=1e-6
            )
    if len(candidates) != 1:
        return False
    axis, sign = candidates[0]
    measured_delta = current[arm + "_arm"][axis] - previous[arm + "_arm"][axis]
    if unit.startswith("rad"):
        measured_delta = math.remainder(measured_delta, 2 * math.pi)
    return math.isclose(measured_delta, sign * value, abs_tol=1e-6)
