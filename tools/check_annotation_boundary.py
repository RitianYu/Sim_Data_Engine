"""Counterfactual canaries exercise all real decision packets in a separate fixture."""

import argparse
import os
import tempfile
from pathlib import Path

from real2sim.labels.author import digest
from real2sim.labels.author import index as read_index
from real2sim.labels.intent import intent_packet, predictions
from real2sim.motion.io import read, turn, write
from real2sim.motion.protocol import CAMERAS, retained
from real2sim.motion.verify import check


def counter(root, out):
    index = read_index(out)
    policy = index["policy"]
    check(index["mode"] == "expert", "only expert packets require this check")
    report = []
    current = policy == "reconcile"
    notes = predictions(index)

    def make(root, i):
        return intent_packet(root, i, None if notes is None else notes[i])

    with tempfile.TemporaryDirectory(dir=out) as scratch:
        tmp = Path(scratch)
        write(
            tmp / "session.json",
            dict(read(root / "session.json"), scene="HIDDEN_SCENE"),
        )
        write(tmp / "cursor.json", read(root / "cursor.json"))
        for i, expected in enumerate(index["inputs"]):
            d = turn(tmp, i)
            obs = read(turn(root, i) / "obs.json")
            write(d / "obs.json", dict(obs, depth="PRIVATE"))
            for name in CAMERAS:
                file = "cam_" + name + ".png"
                os.symlink(turn(root, i) / file, d / file)
            for name in ("decision", "result", "command", "internal", "review"):
                (d / (name + ".json")).write_text("UNREADABLE")
            nxt = turn(tmp, i + 1)
            nxt.mkdir()
            for name in ("obs.json", "decision.json", "snapshot.npz"):
                (nxt / name).write_text("UNREADABLE")
            if current:
                action = read(turn(root, i) / "decision.json")["action"]
                write(
                    d / "decision.json",
                    dict(
                        action=action,
                        phase="PRIVATE",
                        outcome="FUTURE",
                        target="HIDDEN",
                    ),
                )
                original = make(tmp, i)
                check(digest(original) == expected, "private decision metadata exposed")
                action["left_arm"]["x"] += 0.5
                write(d / "decision.json", dict(action=action))
                changed = make(tmp, i)
                check(
                    digest(changed) != expected
                    and changed[:-1] == original[:-1]
                    and changed[-1]["content"][:-1] == original[-1]["content"][:-1],
                    "unexpected action exposure",
                )
                write(d / "decision.json", read(turn(root, i) / "decision.json"))
            inputs = make(tmp, i)
            check(digest(inputs) == expected, "counterfactual prefix")
            check(
                len(inputs) == 2 * i + 2
                and inputs[-1]["role"] == "user"
                and all("reasoning_content" not in m for m in inputs),
                "roles",
            )
            check(
                {
                    j
                    for j, m in enumerate(inputs[1::2])
                    if isinstance(m["content"], list)
                }
                == retained(i),
                "retained frames",
            )
            packet = read(out / f"packets/{i:04}.json")
            check(
                digest(packet) == expected, "saved packet differs from verified prefix"
            )
            for name in ("receipts", "reads"):
                if (out / name).exists():
                    check(
                        read(out / f"{name}/{i:04}.json")["input_digest"] == expected,
                        "observed packet",
                    )
            obs["state"]["left_arm"]["x"] += 0.1
            write(d / "obs.json", obs)
            check(
                digest(make(tmp, i)) != expected,
                "current measurement ignored",
            )
            write(d / "obs.json", read(turn(root, i) / "obs.json"))
            write(d / "decision.json", read(turn(root, i) / "decision.json"))
            report.append(
                dict(
                    turn=i,
                    policy=policy,
                    hidden_unchanged=True,
                    public_changed=True,
                    current_command=current,
                )
            )
    write(out / "causal_check.json", report, exclusive=True)
    print(len(report), "causal packets verified")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    a = p.parse_args()
    counter(Path(read(a.out / "index.json")["source"]) / "run", a.out)
