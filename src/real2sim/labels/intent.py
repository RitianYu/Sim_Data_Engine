"""Freeze a prediction before revealing one current expert command."""

import json
import re
from pathlib import Path

from real2sim.motion.io import read, turn, write
from real2sim.motion.protocol import SIDES, quantities
from real2sim.motion.replay import verify
from real2sim.motion.verify import check

from .author import digest, frozen, validate, verify_inputs
from .stages import FIELDS, LITERAL_ROTATION, motion, observation_packet

PREDICT_FIELDS = (*FIELDS, "left_intent", "right_intent", "proposal")
PREDICT = """You are the robot's independent visual policy. Pick ONE immediate next operation, not a multi-step plan. The current action is unknown. Use just these public observations. No numeric action prediction. Return a JSON object with exactly ten short nonempty English strings. visual: name a view and the visible cue. change: compare current and previous images, account for camera motion. feedback: what happened after the last action from measurements and images. Initially use 'No prior observation' for change and feedback. progress: established task progress. uncertainty: what cannot be observed. subgoal: remaining objective. constraints: a limit to respect. Keep these seven descriptions separate from your proposed action. proposal: a single public sentence describing your chosen next operation. left_intent and right_intent: for each arm give a space-separated list using only the tokens forward backward left right upward downward rotate open close hold. Choose only the principal directions you intend for this one step. Include rotate for a deliberate wrist turn, open or close only to change the gripper, omit them to preserve the gap. Use hold alone if that arm does nothing. Use robot Base directions. If finished, hold both arms. Do not list alternatives. No private reasoning, hidden distances, future outcomes, speculative claims of stability or contact. Keep it concise."""

RECONCILE = (
    """Produce public action annotations in English for one step. Frozen observer notes include an independent tentative proposal. The last block also contains the actual current Base operation and a qualitative comparison. Verify the notes against camera images and measured states. Describe the actual operation, not the proposal if it differs. Do not assume that the actual operation is better or necessary. Preserve uncertainties, even on disagreement. Do not add observations to justify an action, infer hidden clearance, secure contact, motion, stability or progress from a command, or report future outcomes. A planned change is not past execution. If the images cannot explain a change, describe it neutrally. Never refer to labels, plans, the disagreement or commands in compact or detailed. Do not reproduce present command numbers. No private reasoning.
Return exactly four short English strings in JSON. compact: one sentence with a visual cue and principal operation including gripper status. detailed: 3 to 5 concise sentences with a named camera cue, feedback from the previous move (except first), progress and remaining uncertainty, current operation including arm, principal directions, significant rotation and gripper event, and an observable check. expected_feedback: an independent conditional check. alignment_note: audit-only factual comparison between the two intentions and any limitation of direct visual support. Do not assert completion.
"""
    + LITERAL_ROTATION
)

AXES = (("forward", "backward"), ("left", "right"), ("upward", "downward"))
DIRECTIONS = {d for axis in AXES for d in axis}
EVENTS = {"open", "close"}
TOKENS = DIRECTIONS | EVENTS | {"rotate", "hold"}


def tokens(value):
    words = value.split()
    result = set(words)
    check(
        result
        and result <= TOKENS
        and len(result) == len(words)
        and ("hold" not in result or len(result) == 1)
        and not any(set(axis) <= result for axis in (*AXES, EVENTS)),
        "ambiguous intent",
    )
    return result


def score(notes, command):
    """Primary operation, not exact numeric agreement. Also report a stricter sensitivity."""
    sides = {}
    for s in SIDES:
        pred = tokens(notes[s + "_intent"])
        arm = command[s + "_arm"]
        values = {
            axis[0 if arm[k] > 0 else 1]: abs(arm[k])
            for axis, k in zip(AXES, "xyz", strict=True)
            if arm[k]
        }
        peak = max(values.values(), default=0)
        major = {d for d, v in values.items() if v >= 0.25 * peak}
        top = {d for d, v in values.items() if v == peak}
        rotation = any(abs(arm[k]) >= 0.08 for k in ("roll", "pitch", "yaw"))
        width = command[s + "_gripper"]["width"]
        event = {"open" if width > 0 else "close"} if width else set()
        planned = pred & DIRECTIONS
        errors = []
        if (pred & EVENTS) != event:
            errors.append("gripper")
        if (top and not planned & top) or not planned <= set(values):
            errors.append("translation")
        if not values and ("rotate" in pred) != rotation:
            errors.append("rotation")
        if ("hold" in pred) != (not values and not rotation and not event):
            errors.append("activity")
        exact = not errors and major <= planned and ("rotate" in pred) == rotation
        sides[s] = dict(
            predicted=sorted(pred),
            dominant=sorted(top),
            major=sorted(major),
            rotate=rotation,
            gripper=next(iter(event), "maintain"),
            conflicts=errors,
            strict=exact,
        )
    return dict(
        match=all(not r["conflicts"] for r in sides.values()),
        strict=all(r["strict"] for r in sides.values()),
        arms=sides,
    )


def intent_packet(root, i, notes=None, *, task=None, dense=None):
    messages = observation_packet(
        root, i, PREDICT if notes is None else RECONCILE, task=task, dense=dense
    )
    if notes is not None:
        validate(notes, "predict")
        cmd = quantities(read(turn(root, i) / "decision.json")["action"])
        end = messages[-1]["content"][-1]
        payload = json.loads(end["text"])
        payload.update(
            observer=notes,
            current_base_delta=cmd,
            intent=motion(cmd),
            comparison=score(notes, cmd),
        )
        end["text"] = json.dumps(payload, allow_nan=False)
    return messages


def predictions(idx):
    if idx["policy"] == "predict":
        check(
            "predictions" not in idx and "prediction_seal" not in idx,
            "predict takes no predictions",
        )
        return None
    ref = Path(idx["predictions"])
    prior, rows = frozen(ref)
    check(
        idx["policy"] == "reconcile"
        and prior.get("policy") == "predict"
        and prior["source"] == idx["source"]
        and prior.get("instruction") == idx.get("instruction")
        and prior.get("episode_id") == idx.get("episode_id")
        and prior.get("dense") == idx.get("dense")
        and prior.get("dense_manifest") == idx.get("dense_manifest")
        and prior.get("numeric_review") == idx.get("numeric_review")
        and digest(read(ref / "seal.json")) == idx["prediction_seal"],
        "wrong prediction source",
    )
    verify_inputs(ref)
    return rows


def report(out):
    """Count both-arm agreement before reading any post-action review fields."""
    idx, _ = frozen(out)
    check(idx["policy"] == "reconcile", "expected expert annotations")
    verify_inputs(out)
    rows = read(out / "comparison.json")
    active = [
        i
        for i, r in enumerate(rows)
        if any(
            arm["dominant"] or arm["rotate"] or arm["gripper"] != "maintain"
            for arm in r["arms"].values()
        )
    ]

    def counts(indices):
        return dict(
            n=len(indices),
            matches=sum(rows[i]["match"] for i in indices),
            strict=sum(rows[i]["strict"] for i in indices),
        )

    result = dict(
        all=counts(range(len(rows))),
        active=counts(active),
        disagreements=[i for i, r in enumerate(rows) if not r["match"]],
        strict_only_misses=[
            i for i, r in enumerate(rows) if r["match"] and not r["strict"]
        ],
    )
    if (out / "episode.json").exists():
        from .review import checked, checked_episode

        verdict = checked_episode(out)
        reviewed = checked(out)
        check(len(reviewed) == len(rows), "incomplete review")
        result["episode"] = verdict["passed"]
        result["full_feedback"] = verdict["complete_detailed_feedback"]
        result["quality"] = {}
        for name, indices in (
            ("all", range(len(rows))),
            ("disagreements", result["disagreements"]),
        ):
            labels = [reviewed[i]["scores"]["detailed"] for i in indices]
            result["quality"][name] = dict(
                n=len(labels),
                accepted=sum(r["supervise"] for r in labels),
                grounded=sum(r["basis"] == "G" for r in labels),
                action_specific_unsupported=sum(r["basis"] == "A" for r in labels),
                action_match=sum(r["intent"] == 2 for r in labels),
            )
    return result


def reconcile(prior, out):
    """The sealed predictor determines the source. The caller cannot substitute a run."""
    idx, _ = frozen(prior)
    check(idx.get("policy") == "predict", "expected sealed independent predictions")
    from .rendered import bound

    prepare_expert(
        Path(idx["source"]),
        dense=bound(idx),
        out=out,
        prior=prior,
        task=idx.get("instruction"),
        episode_id=idx.get("episode_id"),
    )


def prepare_expert(folder, out, prior=None, *, task=None, episode_id=None, dense=None):
    folder = folder.resolve()
    root = folder / "run"
    replay = verify(root, folder / "replay")
    check(
        replay["task_verified"] and read(root / "session.json")["mode"] == "expert",
        "verified expert only",
    )
    idx = dict(source=str(folder), mode="expert", policy="predict", inputs=[])
    from .rendered import bind, selected

    if dense is None and prior is None:
        dense = selected(folder)
    dense = bind(idx, dense, replay["turns"])
    if episode_id is not None:
        check(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", episode_id), "episode ID"
        )
        idx["episode_id"] = episode_id
        idx["numeric_review"] = (
            frozen(prior)[0]["numeric_review"]
            if prior is not None
            else "measured_pose_and_gap"
        )
    if task is not None:
        idx["instruction"] = task
    if prior is not None:
        idx.update(
            policy="reconcile",
            predictions=str(prior.resolve()),
            prediction_seal=digest(read(prior / "seal.json")),
        )
    rows = predictions(idx)
    check(rows is None or len(rows) == replay["turns"], "prediction count")
    out.mkdir(parents=True)
    comparisons = []
    for i in range(replay["turns"]):
        packet = intent_packet(
            root, i, None if rows is None else rows[i], task=task, dense=dense
        )
        write(out / f"packets/{i:04}.json", packet, exclusive=True)
        idx["inputs"].append(digest(packet))
        if rows is not None:
            comparisons.append(
                json.loads(packet[-1]["content"][-1]["text"])["comparison"]
            )
    if comparisons:
        write(out / "comparison.json", comparisons, exclusive=True)
    write(out / "index.json", idx, exclusive=True)
