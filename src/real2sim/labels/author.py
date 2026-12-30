"""Prepare annotations from verified motion and seal each step before independent review."""

import hashlib
import json
import re
from pathlib import Path

from real2sim.motion.io import read, turn, write
from real2sim.motion.protocol import NOTES, strict_loads
from real2sim.motion.replay import verify
from real2sim.motion.verify import check

STYLES = ("compact", "detailed")
EXPERT_STEPS = ("predict", "reconcile")


def index(out):
    idx = read(out / "index.json")
    if idx.get("mode") == "expert":
        check(
            idx.get("policy") in EXPERT_STEPS,
            "expected independent prediction or expert annotation",
        )
        check(not idx.get("diagnostic_only"), "diagnostics cannot be used for training")
    else:
        check(
            idx.get("mode") == "teacher" and idx.get("policy", "online") == "online",
            "expected original online decisions",
        )
    return idx


def digest(data):
    return hashlib.sha256(
        json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def validate(pair, step):
    if step == "predict":
        from .intent import PREDICT_FIELDS, tokens

        validate_fields(pair, PREDICT_FIELDS)
        for side in ("left_intent", "right_intent"):
            tokens(pair[side])
    else:
        check(step in ("online", "reconcile"), "unsupported annotation step")
        fields = (*STYLES, "expected_feedback")
        if step == "reconcile":
            fields += ("alignment_note",)
        validate_fields(pair, fields)
        check(pair["compact"] != pair["detailed"], "duplicate styles")
    return pair


def validate_fields(pair, fields):
    check(
        isinstance(pair, dict) and set(pair) == set(fields),
        "annotation fields",
    )
    for v in pair.values():
        check(
            type(v) is str and v == v.strip() and 4 <= len(v) <= 1500, "annotation text"
        )
        check(
            not re.search(
                r"query_depth|T_(?:base|world|link6)_|\b(?:GT|intrinsics?|extrinsics?|reward|ground.truth|object_pose|depth.map|curobo|physx)\b|内参|外参|真值|深度图|/home/|[{}]|<\||</?think>|\x60\x60\x60",
                v,
                re.IGNORECASE,
            ),
            "untrusted annotation",
        )

    return pair


def online(root, i):
    # Keep the original visible six fields fixed. Never interpolate executed commands.
    data = read(turn(root, i) / "decision.json")
    original = {k: data[k] for k in NOTES}
    detail = " ".join(
        original[k].strip()
        for k in ("visual_evidence", "uncertainty", "intent")
        if original[k].strip()
    )
    return original, validate(
        dict(
            compact=original["decision_summary"],
            detailed=detail,
            expected_feedback=original["expected_feedback"],
        ),
        "online",
    )


def prepare(folder, out, *, dense=None):
    """Select the only valid annotation workflow from the recorded decision source."""
    folder = folder.resolve()
    root = folder / "run"
    mode = read(root / "session.json")["mode"]
    if mode == "expert":
        from .intent import prepare_expert

        prepare_expert(folder, out, dense=dense)
        return "predict"
    check(dense is None, "online labels must retain the original policy inputs")
    check(
        mode == "teacher", "only verified expert or online trajectories can be labeled"
    )
    replay = verify(root, folder / "replay")
    check(replay["task_verified"], "unverified trajectory")
    out.mkdir(parents=True)
    keys = []
    for i in range(replay["turns"]):
        inputs, pair = online(root, i)
        write(out / "pairs" / f"{i:04}.json", pair, exclusive=True)
        keys.append(digest(inputs))
    write(
        out / "index.json",
        dict(source=str(folder), mode=mode, inputs=keys, policy="online"),
        exclusive=True,
    )
    return "online"


def checked_packet(out, idx, i):
    """Reject an unknown turn or changed input before sending it to a model."""
    check(
        idx["mode"] == "expert"
        and idx.get("policy") in EXPERT_STEPS
        and 0 <= i < len(idx["inputs"]),
        "turn",
    )
    data = read(out / "packets" / f"{i:04}.json")
    check(digest(data) == idx["inputs"][i], "packet changed")
    return data


def submit(out, i, text):
    idx = index(out)
    checked_packet(out, idx, i)
    pair = validate(strict_loads(text), idx["policy"])
    write(out / "pairs" / f"{i:04}.json", pair, exclusive=True)


def verify_inputs(out):
    idx = index(out)
    root = Path(idx["source"]) / "run"
    check(
        idx["mode"] == read(root / "session.json")["mode"]
        and len(idx["inputs"]) == read(root / "cursor.json")["turn"],
        "wrong mode or partial episode",
    )
    from .dense import check_dense
    from .rendered import bound

    dense = bound(idx)
    if dense is not None:
        check_dense(dense, root, len(idx["inputs"]))
    comparisons = []
    if idx["mode"] == "expert":
        from .intent import intent_packet, predictions

        notes = predictions(idx)
    pairs = []
    for i, key in enumerate(idx["inputs"]):
        pair = validate(
            read(out / "pairs" / f"{i:04}.json"), idx.get("policy", "online")
        )
        if idx["mode"] == "expert":
            generated = intent_packet(
                root,
                i,
                None if notes is None else notes[i],
                task=idx.get("instruction"),
                dense=dense,
            )
            if notes is not None:
                comparisons.append(
                    json.loads(generated[-1]["content"][-1]["text"])["comparison"]
                )
            check(
                digest(generated)
                == key
                == digest(read(out / "packets" / f"{i:04}.json")),
                "input mismatch",
            )
        else:
            data, orig = online(root, i)
            check(digest(data) == key and pair == orig, "original annotation changed")
        pairs.append(pair)
    if comparisons:
        check(comparisons == read(out / "comparison.json"), "stale intent comparison")
    check(len(list((out / "pairs").iterdir())) == len(pairs), "unexpected annotation")
    return idx, pairs


def seal(out, author):
    check(isinstance(author, str) and author.strip(), "author")
    idx, pairs = verify_inputs(out)
    write(
        out / "seal.json",
        dict(author=author, index=digest(idx), pairs=digest(pairs)),
        exclusive=True,
    )


def frozen(out):
    idx = index(out)
    receipt = read(out / "seal.json")
    pairs = [
        validate(read(out / "pairs" / f"{i:04}.json"), idx.get("policy", "online"))
        for i in range(len(idx["inputs"]))
    ]
    check(
        receipt["index"] == digest(idx) and receipt["pairs"] == digest(pairs),
        "stale annotation",
    )
    return idx, pairs
