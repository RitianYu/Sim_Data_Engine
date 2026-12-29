"""Expert workflow. The remote side owns the evidence, validation and phase boundaries."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from real2sim.labels import author, intent, jury, review
from real2sim.motion import protocol
from real2sim.motion.io import read, write
from real2sim.motion.verify import check

PHASES = ("predict", "reconcile", "judge", "feedback", "sequence")
ROUTE = {"predict": "source", "reconcile": "final"}
JUDGE = """Act as an independent reviewer of two public action descriptions. Check observations first. Robot Base is +x forward, +y left, +z up. Width is gap in cm and positive delta opens the gripper. Read rotation literally. Distinguish things visible in cameras, measured history and unverified interpretations. After reading previous/current images, states and prior action, grade the two annotations and compare their intended move with the supplied current operation. A gripper enclosing an object in projection alone cannot establish contact or stable grasp. Reject invented necessity, post-action evidence, speculation presented as fact, invented clearance, privileged hints, and retrospective justifications. No hidden reasoning. Return one JSON object with exactly compact, detailed, hvp, basis, avoid, note.
compact and detailed are each three-digit STRINGS. Digit 1 scores visible evidence (0 unsupported or contradicted, 1 compatible, 2 specific), digit 2 scores intended action (0 wrong, 1 incomplete, 2 correct principal motion and gripper), digit 3 is 1 if a concrete comparison, correction, probe or check guides this decision, else 0.
hvp is a three-character string scoring detailed historical feedback, current visibility, task progress with 0 wrong/unsupported, 1 partial, 2 specific. The first character MUST be x at t=0, a digit later. basis is two letters, compact then detailed: G grounded, U unsupported, C contradicted, A invented explanation to fit action. avoid is a JSON boolean to exclude an unsafe or poor demonstration regardless of text. note is one short factual audit sentence in English."""
FEEDBACK = """Post-action feedback audit only. Compare the supplied observable expectation at each numbered decision to the measured state and images immediately after it. Give M for observed, N if not as expected, U if uncertain. Return only a JSON object with field ratings, an ordered array of one letter for every decision. Never revise annotations."""
SEQUENCE = """As a separate whole-episode reviewer, assess the temporal coherence of compact and detailed public annotations independently. Check consistency with each recorded command, the task and adjacent steps. Reject inconsistencies, unsupported claims of secure grasp, success or knowledge of future results. Do not infer missing facts or rewrite any descriptions. Return exactly two JSON keys compact and detailed, each with coherent (boolean) and note (brief English audit evidence). No private reasoning."""


def emit(x):
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def put(p, data):
    write(p, data, exclusive=True)


def pictures(blocks, name, views):
    if not views:
        return
    check(
        len(views) == 3
        and all(img.startswith("data:image/jpeg;base64,") for img in views),
        "three RGB views",
    )
    for cam, img in zip(protocol.CAMERAS, views, strict=True):
        blocks += [
            dict(type="text", text=name + " [" + cam + "]"),
            dict(type="image_url", image_url=dict(url=img)),
        ]


def packet(job, b, phase, i):
    if phase in ROUTE:
        root = job / ROUTE[phase]
        idx = author.index(root)
        check(
            idx["policy"] == phase and Path(idx["source"]) == Path(b["source"]),
            "wrong trajectory",
        )
        msgs = author.checked_packet(root, idx, i)
        check(
            ("\n## TASK\n\n" + b["instruction"] + "\n") in msgs[0]["content"],
            "incorrect instruction",
        )
        check(
            len(msgs) == 2 * i + 2
            and all(
                m["role"] == r
                for m, r in zip(
                    msgs, ["system", "user"] + ["assistant", "user"] * i, strict=True
                )
            ),
            "history cutoff",
        )
        payload = json.loads(msgs[-1]["content"][-1]["text"])
        fields = {"previous_feedback"}
        if phase == "reconcile":
            fields |= {"observer", "current_base_delta", "intent", "comparison"}
        check(set(payload) == fields, "evidence scope")
        for j, m in enumerate(msgs[1::2]):
            body = m["content"]
            check(isinstance(body, list) == (j in protocol.retained(i)), "image cutoff")
            if isinstance(body, list):
                check(
                    len(body) == 7 + int(i == j)
                    and [body[1 + 2 * d]["text"] for d in range(3)]
                    == ["[head]", "[left_wrist]", "[right_wrist]"],
                    "triplet",
                )
        return msgs
    rt = job / "review"
    blocks = [dict(type="text", text="Task: " + b["instruction"])]
    if phase == "judge":
        prompt = JUDGE
        obs = read(rt / f"observations/{i:04}.json")
        row = read(rt / f"labels/{i:04}.json")
        check(obs["t"] == row["t"] == i, "step pairing")
        blocks.append(
            dict(
                type="text",
                text=emit(
                    {
                        k: obs[k]
                        for k in ("t", "initial", "previous", "state", "last_action")
                    }
                ),
            )
        )
        pictures(blocks, "previous", obs["last_images"])
        pictures(blocks, "now", obs["images"])
        blocks.append(dict(type="text", text=emit(row)))
    elif phase == "feedback":
        prompt = FEEDBACK
        for j in range(b["turns"]):
            post = read(rt / f"feedback/{j:04}.json")
            check(post["t"] == j, "feedback order")
            blocks.append(
                dict(
                    type="text",
                    text=emit(
                        {k: post[k] for k in ("t", "expected_feedback", "after")}
                    ),
                )
            )
            pictures(blocks, "after operation", post["images"])
    else:
        check(phase == "sequence", "unknown phase")
        prompt = SEQUENCE
        sequence = read(rt / "sequence.json")
        if sequence:
            prompt += " Each row shows the actual measured state and three RGB views BEFORE command t. Command components are signed changes in cm and radians (+x forward, +y left, +z up). Gripper width in a command is an increment to the drive target. The measured gap may still change due to lag or contact. Check observed changes against measured states, and proposed moves against commands separately. Use evidence through t only to evaluate each description. No future image may justify an earlier claim."
            check(len(sequence) == b["turns"], "sequence length")
            for j, row in enumerate(sequence):
                obs = read(rt / f"observations/{j:04}.json")
                check(
                    row["t"] == obs["t"] == j
                    and row == read(rt / f"labels/{j:04}.json"),
                    "sequence alignment",
                )
                check(
                    obs["state"]
                    == read(
                        Path(b["source"]) / "run" / "turns" / f"{j:04}" / "obs.json"
                    )["state"],
                    "measurement drift",
                )
                blocks.append(
                    dict(type="text", text=emit({"measured": obs["state"], **row}))
                )
                pictures(blocks, "current", obs["images"])
        else:
            raise ValueError("empty sequence")
    return [dict(role="system", content=prompt), dict(role="user", content=blocks)]


def validate(phase, answer, i, n):
    check(isinstance(answer, dict), "expected JSON object")
    if phase in ROUTE:
        author.validate(answer, phase)
        if phase == "reconcile":
            check(
                len(answer["compact"]) < len(answer["detailed"]),
                "compact should be shorter",
            )
            for key in ("compact", "detailed"):
                check(
                    not re.search(
                        r"\b(?:expert|annotation|observer|given action|command(?:ed)?|setpoint|next frame shows|ground truth)\b",
                        answer[key],
                        re.IGNORECASE,
                    ),
                    "privileged phrasing",
                )
    elif phase == "judge":
        check(
            set(answer) == {"compact", "detailed", "basis", "avoid", "hvp", "note"}
            and type(answer["avoid"]) is bool
            and isinstance(answer["note"], str)
            and answer["note"].strip()
            and "\n" not in answer["note"],
            "review fields",
        )
        for mode in author.STYLES:
            review.summarize(answer[mode], "reached")
        check(
            re.fullmatch(r"[GUCA]{2}", answer["basis"])
            and re.fullmatch(("x" if i == 0 else "[0-2]") + r"[0-2]{2}", answer["hvp"]),
            "factual basis and HVP",
        )
    elif phase == "feedback":
        check(
            set(answer) == {"ratings"}
            and type(answer["ratings"]) == list
            and len(answer["ratings"]) == n
            and all(v in ("M", "N", "U") for v in answer["ratings"]),
            "feedback",
        )
    elif phase == "sequence":
        check(
            set(answer) == set(author.STYLES)
            and all(
                set(v) == {"coherent", "note"}
                and type(v["coherent"]) is bool
                and isinstance(v["note"], str)
                and v["note"].strip()
                for v in answer.values()
            ),
            "coherence",
        )
    else:
        raise ValueError(phase)


def rating(j, g, i):
    return (
        f"{i} {j['compact']} {j['detailed']} {g} {int(j['avoid'])} "
        f"HVP={j['hvp']} BASIS={j['basis']} {j['note']}"
    )


def prepare(job, source, instruction=None, *, episode_id=None):
    cfg = read(source / "run/session.json")
    check(
        cfg["mode"] == "expert" and cfg["planner"] == "curobo", "verified cuRobo only"
    )
    task = protocol.public_task(cfg, instruction)
    intent.prepare_expert(source, job / "source", task=task, episode_id=episode_id)
    idx = author.index(job / "source")
    put(
        job / "binding.json",
        dict(source=str(source), instruction=task, turns=len(idx["inputs"])),
    )


def publish_bundle(source, dest, build):
    """Expose a derived input bundle only after all files are complete."""
    with TemporaryDirectory(dir=dest.parent, prefix=".preparing-") as stage:
        part = Path(stage) / dest.name
        build(source, part)
        check(not dest.exists(), "existing derived inputs")
        part.rename(dest)


def finish(job, phase, answers, actor, judge, *, verify_only=False):
    if phase in ROUTE:
        root = job / ROUTE[phase]
        for i, ans in enumerate(answers):
            pair = root / f"pairs/{i:04}.json"
            if verify_only or pair.exists():
                check(read(pair) == ans, "stale pair")
            else:
                author.submit(root, i, emit(ans))
        if not verify_only and not (root / "seal.json").exists():
            author.seal(root, actor)
        check(
            author.frozen(root)[1] == answers
            and read(root / "seal.json")["author"] == actor,
            "actor or label drift",
        )
        if phase == "predict":
            if verify_only or (job / "final").exists():
                check(
                    Path(author.index(job / "final")["predictions"]) == root.resolve(),
                    "wrong prediction folder",
                )
            else:
                publish_bundle(root, job / "final", intent.reconcile)
        elif verify_only or (job / "review").exists():
            jury.prepare(root, job / "review", verify_only=True)
        else:
            publish_bundle(root, job / "review", jury.prepare)
    elif phase == "feedback":
        judge_name, grades = judge
        lines = "\n".join(
            rating(x, g, i)
            for i, (x, g) in enumerate(zip(grades, answers[0]["ratings"], strict=True))
        )
        if not verify_only and not (job / "final/review.json").exists():
            review.review(job / "final", judge_name, lines)
        check(
            review.assess(job / "final", judge_name, review.parse(lines))
            == read(job / "final/review.json"),
            "review recovery",
        )
    elif phase == "sequence":
        if not verify_only and not (job / "final/episode.json").exists():
            review.episode(job / "final", actor, answers[0])
        verdict = review.checked_episode(job / "final")
        check(
            verdict["reviewer"] == actor and verdict["verdicts"] == answers[0],
            "verdict recovery",
        )
        if verify_only:
            check(
                read(job / "alignment.json") == intent.report(job / "final"),
                "alignment report changed",
            )
        elif not (job / "alignment.json").exists():
            put(job / "alignment.json", intent.report(job / "final"))
        return verdict["passed"]
