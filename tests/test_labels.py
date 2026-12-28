import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from real2sim.labels.author import (
    frozen,
    prepare,
    seal,
    submit,
    validate,
    verify_inputs,
)
from real2sim.labels.export import PROFILES, stage
from real2sim.labels.intent import PREDICT_FIELDS, intent_packet, reconcile
from real2sim.labels.review import (
    checked,
    checked_episode,
    episode,
    privileged_hint,
    review,
    summarize,
)
from real2sim.motion.io import read, turn, write
from real2sim.motion.protocol import CAMERAS, PARTS


class Labels(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.h = Path(temp.name)
        self.src = self.h / "source"
        root = self.src / "run"
        self.root = root
        self.out = self.h / "notes"
        self.pair = dict(
            compact="Apple above fingers.",
            detailed="Apple above the fingertips. Approach with open fingers.",
            expected_feedback="Larger apple.",
        )
        write(
            root / "session.json",
            dict(mode="expert", planner="curobo", task="apple_transfer", hold_ticks=25),
        )
        write(root / "cursor.json", dict(turn=2, status="closed"))
        zeros = {k: {v: 0 for v in vals} for k, vals in PARTS.items()}
        for i in range(3):
            p = turn(root, i)
            write(p / "obs.json", dict(state=zeros, step=i * 10 + 1500))
            for cam in CAMERAS:
                Image.new("RGB", (640, 480), (1, 20 + i, 4)).save(p / f"cam_{cam}.png")
            if i < 2:
                write(p / "decision.json", dict(action=zeros))
                write(
                    p / "result.json",
                    dict(end=1510 + i * 10, start=1500 + i * 10, outcome="reached"),
                )
        self.first = self.h / "predictions"
        self.prediction = {k: "Observation only" for k in PREDICT_FIELDS} | dict(
            left_intent="hold", right_intent="hold"
        )
        with patch(
            "real2sim.labels.intent.verify",
            return_value=dict(task_verified=True, turns=2),
        ):
            self.assertEqual(prepare(self.src, self.first), "predict")
            for i in range(2):
                submit(self.first, i, json.dumps(self.prediction))
            seal(self.first, "predictor")
            reconcile(self.first, self.out)
        self.label = dict(self.pair, alignment_note="Audit only")
        for i in range(2):
            submit(self.out, i, json.dumps(self.label))
        seal(self.out, "annotator")
        self.votes = "0 220 221 M 0 adequate\n1 210 201 N 0 inconsistent"
        review(self.out, "reviewer", self.rated(self.votes))

    def rated(self, votes):
        return "\n".join(
            line.replace(" 0 ", f" 0 HVP={'222' if i else 'x22'} BASIS=GG ", 1)
            for i, line in enumerate(votes.splitlines())
        )

    def online(self):
        write(
            self.root / "session.json",
            dict(mode="teacher", planner="gpt", task="apple_transfer", hold_ticks=25),
        )
        for i in range(2):
            path = turn(self.root, i) / "decision.json"
            write(
                path,
                dict(
                    read(path),
                    phase="reach",
                    visual_evidence="Apple above the fingertips.",
                    uncertainty="Contact unclear.",
                    intent="Approach with open fingers.",
                    expected_feedback="Larger apple.",
                    decision_summary=self.pair["compact"],
                ),
            )
        out = self.h / "online"
        with patch(
            "real2sim.labels.author.verify",
            return_value=dict(task_verified=True, turns=2),
        ):
            self.assertEqual(prepare(self.src, out), "online")
        return out

    def test_online_is_immutable(self):
        out = self.online()
        self.assertFalse((out / "packets").exists())
        with self.assertRaises(ValueError):
            submit(out, 0, json.dumps(self.label))
        changed = read(out / "pairs/0000.json")
        changed["compact"] = "Edited after execution."
        write(out / "pairs/0000.json", changed)
        with self.assertRaisesRegex(ValueError, "original annotation changed"):
            seal(out, "teacher")

    def test_modes(self):
        out = self.online()
        seal(out, "teacher")
        review(out, "reviewer", self.votes)
        pairs = frozen(out)[1]
        for profile, num in [("think", 1), ("fast", 1), ("paired", 2)]:
            base = self.h / profile
            rows = stage([out], base, "detailed", profile, True, 288)
            self.assertEqual(len(rows), num)
            for r, mode in zip(rows, PROFILES[profile], strict=True):
                self.assertEqual(r["id"], "source#" + mode)
                self.assertEqual(r["meta"]["masked_turns"], [1])
                self.assertEqual(len(r["images"]), 6)
                self.assertEqual(
                    "reasoning_content" in r["messages"][2], mode == "think"
                )
                if mode == "think":
                    self.assertEqual(
                        r["messages"][2]["reasoning_content"], pairs[0]["detailed"]
                    )
                    self.assertEqual(r["messages"][4]["reasoning_content"], "")
            self.assertEqual(rows, stage([out], base, "detailed", profile, False, 288))
            (base / "train.jsonl").write_text("{}\n")
            with self.assertRaises(ValueError):
                stage([out], base, "detailed", profile, False, 288)

    def test_causality(self):
        before = intent_packet(self.root, 0)
        for name in ("command", "decision", "result", "review", "internal"):
            (turn(self.root, 0) / (name + ".json")).write_text("broken")
        (turn(self.root, 1) / "obs.json").write_text("future")
        self.assertEqual(intent_packet(self.root, 0), before)
        with self.assertRaises(ValueError):
            intent_packet(self.root, 2)

    def test_packet_mutation(self):
        from real2sim.labels.author import checked_packet

        idx = read(self.first / "index.json")
        self.assertEqual(
            checked_packet(self.first, idx, 0), intent_packet(self.root, 0)
        )
        write(self.first / "packets/0000.json", [])
        with self.assertRaises(ValueError):
            checked_packet(self.first, idx, 0)
        with self.assertRaises(ValueError):
            verify_inputs(self.first)

    def test_freeze(self):
        with self.assertRaises(FileExistsError):
            submit(self.out, 0, json.dumps(self.label))
        write(self.out / "pairs/0001.json", dict(self.label, compact="Other text"))
        with self.assertRaises(ValueError):
            frozen(self.out)

    def test_stale_review(self):
        data = read(self.out / "review.json")
        data["rows"][1]["scores"]["compact"]["supervise"] = True
        write(self.out / "review.json", data)
        with self.assertRaises(ValueError):
            checked(self.out)

    def test_reviewer_and_mask(self):
        with self.assertRaises(ValueError):
            review(self.out, "annotator", self.votes)
        self.assertFalse(summarize("221", "stopped")["supervise"])
        self.assertFalse(summarize("221", "reached", True)["supervise"])
        self.assertFalse(summarize("021", "reached")["supervise"])
        self.assertFalse(summarize("211", "reached")["supervise"])
        self.assertTrue(summarize("220", "reached")["supervise"])

    def test_rejected_missing_prediction_and_unrecognized_stages(self):
        for policy in (None, "retired", "online"):
            idx = read(self.first / "index.json")
            idx["policy"] = policy
            write(self.first / "index.json", idx)
            with self.assertRaises(ValueError):
                verify_inputs(self.first)
            with self.assertRaises(ValueError):
                frozen(self.first)
            with self.assertRaises(ValueError):
                submit(self.first, 0, json.dumps(self.prediction))

    def test_disagreement_is_reviewed_separately(self):
        from real2sim.labels.jury import prepare as cards

        with self.assertRaises(ValueError):
            cards(self.first, self.h / "bad")
        d = self.h / "cards"
        cards(self.out, d)
        o = read(d / "observations/0000.json")
        self.assertNotIn("command", o)
        self.assertNotIn("detailed", o)
        self.assertIsNone(o["last_action"])
        self.assertNotIn("after", o)
        self.assertNotIn("expected_feedback", o)
        self.assertNotIn("after", read(d / "labels/0000.json"))
        self.assertEqual(
            read(d / "feedback/0000.json")["images"],
            read(d / "observations/0001.json")["images"],
        )
        self.assertEqual(
            read(d / "feedback/0001.json")["after"],
            read(turn(self.root, 2) / "obs.json")["state"],
        )
        self.assertEqual(len(o["images"]), 3)
        self.assertEqual(
            read(d / "observations/0001.json")["last_action"],
            read(d / "labels/0000.json")["command"],
        )
        self.assertNotIn("alignment_note", str(read(d / "sequence.json")))

    def make_review(self, votes, coherent=True):
        out = self.h / "conditioned"
        with patch(
            "real2sim.labels.intent.verify",
            return_value=dict(task_verified=True, turns=2),
        ):
            reconcile(self.first, out)
        for i in range(2):
            submit(out, i, json.dumps(self.label))
        seal(out, "writer")
        review(out, "independent", self.rated(votes))
        verdicts = {
            s: dict(coherent=coherent, note="checked sequence")
            for s in ("compact", "detailed")
        }
        with self.assertRaises(ValueError):
            episode(out, "writer", verdicts)
        episode(out, "sequence", verdicts)
        return out

    def test_think_rejected_fast_keeps_all(self):
        out = self.make_review(self.votes)
        self.assertFalse(checked_episode(out)["passed"]["detailed"])
        for profile in ("think", "paired"):
            with self.assertRaisesRegex(ValueError, "incomplete conditioned"):
                stage([out], self.h / profile, "detailed", profile, True, 288)
        r = stage([out], self.h / "fast", "detailed", "fast", True, 288)[0]
        self.assertEqual(r["meta"]["masked_turns"], [])
        self.assertNotIn("annotation only", str(r))
        self.assertNotIn("reasoning_content", str(r))
        data = read(out / "episode.json")
        data["passed"]["detailed"] = True
        write(out / "episode.json", data)
        with self.assertRaises(ValueError):
            checked_episode(out)

    def test_cannot_splice_two_incomplete_expert_styles(self):
        out = self.make_review(
            "0 220 021 U 0 invalid detail\n1 010 221 M 0 invalid short"
        )
        self.assertEqual(
            checked_episode(out)["passed"],
            dict(fast=True, compact=False, detailed=False),
        )
        for style in ("compact", "detailed", "both"):
            with self.assertRaisesRegex(ValueError, "incomplete conditioned"):
                stage([out], self.h / style, style, "paired", True, 288)
            self.assertFalse((self.h / style).exists())

    def test_approved_expert_both(self):
        out = self.make_review(
            "0 220 221 M 0 short and long\n1 221 220 M 0 short and long"
        )
        two = stage([out], self.h / "two", "both", "think", True, 288)
        three = stage([out], self.h / "three", "both", "paired", True, 288)
        self.assertEqual(len(two), 2)
        self.assertEqual(two, three[:2])
        self.assertEqual([r["loss_group"] for r in three], ["think", "think", "fast"])
        self.assertEqual(len(three), 3)
        self.assertEqual(
            [r["id"] for r in three],
            ["source#detailed#think", "source#compact#think", "source#fast"],
        )
        for n in (2, 4):
            self.assertEqual(
                [r["messages"][n].get("reasoning_content") for r in three],
                [self.pair["detailed"], self.pair["compact"], None],
            )
            self.assertEqual(len({r["messages"][n]["content"] for r in three}), 1)
        self.assertEqual(len(list((self.h / "three" / "images").rglob("*.jpg"))), 6)
        self.assertNotIn("Audit only", str(three))

    def test_all_style_profile_combinations(self):
        online = self.online()
        seal(online, "teacher")
        review(online, "judge", "0 220 021 U 0 short only\n1 010 221 M 0 detail only")
        fast = []
        for style in ("detailed", "compact", "both"):
            for profile in ("think", "fast", "paired"):
                base = self.h / f"{style}-{profile}"
                rows = stage([online], base, style, profile, True, 288)
                self.assertEqual(
                    rows, stage([online], base, style, profile, False, 288)
                )
                self.assertEqual(
                    len(rows),
                    (0 if profile == "fast" else 2 if style == "both" else 1)
                    + (profile != "think"),
                )
                self.assertEqual(len({r["id"] for r in rows}), len(rows))
                self.assertTrue(all(r["images"] == rows[0]["images"] for r in rows))
                if profile != "think":
                    fast.append(rows[-1])
                    self.assertNotIn("reasoning_content", str(rows[-1]))
                if style == "both" and profile != "fast":
                    self.assertEqual(rows[0]["meta"]["masked_turns"], [0])
                    self.assertEqual(rows[1]["meta"]["masked_turns"], [1])
                    self.assertEqual(rows[0]["messages"][2]["reasoning_content"], "")
                    self.assertEqual(rows[1]["messages"][4]["reasoning_content"], "")
        self.assertTrue(all(r == fast[0] for r in fast))

    def test_coherence_veto(self):
        out = self.make_review("0 220 221 M 0 ok\n1 220 221 M 0 ok", False)
        self.assertFalse(checked_episode(out)["passed"]["detailed"])
        self.assertTrue(checked_episode(out)["passed"]["fast"])

    def test_privileged_restatement(self):
        action = read(turn(self.root, 0) / "decision.json")["action"]
        action["left_arm"]["z"] = -12.6
        self.assertTrue(privileged_hint("Move 12.6 cm lower.", action))
        self.assertTrue(privileged_hint("The issued command is clear.", action))
        self.assertIsNone(
            privileged_hint("The measured gap narrowed to 6.8 cm.", action)
        )

    def test_motion_facts(self):
        from real2sim.labels.stages import feedback, motion

        old = read(turn(self.root, 0) / "obs.json")["state"]
        now = read(turn(self.root, 1) / "obs.json")["state"]
        cmd = read(turn(self.root, 0) / "decision.json")["action"]
        old["left_gripper"]["width"] = 8.8
        now["left_gripper"]["width"] = 6.8
        cmd["left_gripper"]["width"] = -8.8
        cmd["left_arm"].update(x=1.0, y=-0.5, z=-6.0, roll=0.1)
        now["left_arm"].update(x=1.0, y=-0.5, z=-5.7)
        old["left_arm"]["yaw"] = 3.14
        now["left_arm"]["yaw"] = -3.14
        past = feedback(old, now, cmd)["left"]
        self.assertEqual(past["gap_cm"], [8.8, 6.8])
        self.assertEqual(past["prior_gripper"], "close")
        self.assertLess(past["measured_rotation_rad"], 0.01)
        self.assertEqual(past["translation_error_cm"], 0.3)
        intent = motion(cmd)["left"]
        self.assertEqual(intent["main"], "down")
        self.assertEqual(intent["other"], ["small forward", "small right"])
        self.assertEqual(intent["rotate"], ["increase roll"])
        for v, name in [(0, "maintain gap"), (1, "open"), (-1, "close")]:
            cmd["left_gripper"]["width"] = v
            self.assertEqual(motion(cmd)["left"]["gripper"], name)

    def test_unsupported_evidence_is_blocked(self):
        for code in ("U", "A", "C"):
            out = self.h / code
            with patch(
                "real2sim.labels.intent.verify",
                return_value=dict(task_verified=True, turns=2),
            ):
                reconcile(self.first, out)
            for i in range(2):
                submit(out, i, json.dumps(self.label))
            seal(out, "writer")
            for bad in ("", "HVP=x22 ", "BASIS=GG "):
                with self.assertRaises(ValueError):
                    review(
                        out,
                        "judge",
                        f"0 220 221 M 0 {bad}missing score\n1 220 221 M 0 HVP=222 BASIS=GG fine",
                    )
            review(
                out,
                "judge",
                f"0 220 221 M 0 HVP=x22 BASIS={code}G short issue\n1 220 221 M 0 HVP=222 BASIS=G{code} detail issue",
            )
            self.assertEqual(
                [
                    [name for name, score in r["scores"].items() if score["supervise"]]
                    for r in checked(out)
                ],
                [["detailed"], ["compact"]],
            )

    def test_cli_has_one_automatic_annotation_flow(self):
        import argparse

        from real2sim.labels.cli import register

        cli = argparse.ArgumentParser()
        register(cli.add_subparsers())
        for command in ("prepare", "reconcile"):
            flags = (
                ["--source", "run"]
                if command == "prepare"
                else ["--predictions", "first"]
            )
            args = cli.parse_args(["labels", command, "target", *flags])
            self.assertFalse(hasattr(args, "policy"))
        import io
        from contextlib import redirect_stderr

        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.parse_args(
                ["labels", "prepare", "out", "--source", "run", "--policy", "retired"]
            )
        self.assertEqual(
            cli.parse_args(["labels", "prepare", "out", "--source", "run"]).label_op,
            "prepare",
        )

    def test_styles_cli(self):
        import argparse
        import io
        from contextlib import redirect_stderr

        from real2sim.labels.cli import register

        cli = argparse.ArgumentParser()
        register(cli.add_subparsers())
        cmd = "labels export --episode labels frames --output dataset --python python --checkpoint model".split()
        default = cli.parse_args(cmd)
        self.assertEqual((default.styles, default.profile), ("detailed", "think"))
        for style in ("compact", "detailed", "both"):
            self.assertEqual(cli.parse_args(cmd + ["--styles", style]).styles, style)
        for invalid in (["adaptive"], ["compact", "detailed"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli.parse_args(cmd + ["--styles", *invalid])

    def test_predicted_operation_semantics(self):
        from real2sim.labels.intent import score, tokens

        for bad in ("left right", "hold close", "close open", "left left", "pick", ""):
            with self.assertRaises(ValueError):
                tokens(bad)
        cmd = read(turn(self.root, 1) / "decision.json")["action"]
        pred = dict(left_intent="hold", right_intent="hold")
        self.assertTrue(score(pred, cmd)["strict"])
        cmd["left_arm"].update(x=0.1, y=-4, z=1.2, roll=-0.4)
        pred["left_intent"] = "right"
        self.assertTrue(score(pred, cmd)["match"])
        self.assertFalse(score(pred, cmd)["strict"])
        pred["left_intent"] = "right upward rotate"
        self.assertTrue(score(pred, cmd)["strict"])
        for contradiction in (
            "left",
            "right downward",
            "right backward",
            "hold",
            "right open",
            "rotate",
        ):
            self.assertFalse(score(dict(pred, left_intent=contradiction), cmd)["match"])
        cmd["right_gripper"]["width"] = 1
        self.assertFalse(score(pred, cmd)["match"])
        self.assertTrue(score(dict(pred, right_intent="open"), cmd)["match"])

    def test_predicted_packet_is_blind(self):
        from real2sim.labels.intent import PREDICT_FIELDS, intent_packet

        row = {key: "Cue here" for key in PREDICT_FIELDS} | dict(
            left_intent="upward", right_intent="hold"
        )
        t = turn(self.root, 1)
        reply = read(t / "decision.json")
        earlier = intent_packet(self.root, 1)
        later = intent_packet(self.root, 1, row)
        self.assertEqual(
            set(json.loads(earlier[-1]["content"][-1]["text"])), {"previous_feedback"}
        )
        self.assertEqual(earlier[1:-1], later[1:-1])
        (t / "decision.json").write_text("forbidden")
        (t / "result.json").write_text("forbidden")
        (turn(self.root, 2) / "obs.json").write_text("future")
        self.assertEqual(intent_packet(self.root, 1), earlier)
        write(t / "decision.json", dict(reply, stage="SECRET", next="future"))
        self.assertEqual(intent_packet(self.root, 1, row), later)
        reply["action"]["left_arm"]["z"] = 5
        write(t / "decision.json", reply)
        alt = intent_packet(self.root, 1, row)
        self.assertEqual(intent_packet(self.root, 1), earlier)
        self.assertEqual(later[:-1], alt[:-1])
        self.assertEqual(later[-1]["content"][:-1], alt[-1]["content"][:-1])
        self.assertTrue(
            json.loads(alt[-1]["content"][-1]["text"])["comparison"]["match"]
        )

    def test_reconcile_requires_frozen_prediction(self):
        from real2sim.labels.intent import PREDICT_FIELDS, report

        a, b = self.h / "forecast", self.h / "joint"
        row = {k: "Observation only" for k in PREDICT_FIELDS} | dict(
            left_intent="hold", right_intent="hold"
        )
        with patch(
            "real2sim.labels.intent.verify",
            return_value=dict(task_verified=True, turns=2),
        ):
            prepare(self.src, a)
            with self.assertRaises(FileNotFoundError):
                reconcile(a, b)
            for i in range(2):
                submit(
                    a, i, json.dumps(dict(row, left_intent="close" if i else "hold"))
                )
            seal(a, "predictor")
            with self.assertRaises(ValueError):
                review(a, "judge", self.votes)
            with self.assertRaises(ValueError):
                reconcile(self.out, b)
            reconcile(a, b)
        with self.assertRaises(ValueError):
            submit(b, 0, json.dumps(self.pair))
        for i in range(2):
            submit(
                b, i, json.dumps(dict(self.pair, alignment_note="Private label audit"))
            )
        seal(b, "labeler")
        self.assertEqual(report(b)["disagreements"], [1])
        with self.assertRaises(ValueError):
            review(b, "judge", self.votes)
        review(
            b,
            "judge",
            "0 220 221 U 0 HVP=x22 BASIS=GG valid\n1 220 221 M 0 HVP=222 BASIS=GA unsupported",
        )
        episode(
            b,
            "sequence",
            {k: dict(coherent=True, note="checked") for k in ("compact", "detailed")},
        )
        r = report(b)
        self.assertEqual(
            r["quality"]["disagreements"]["action_specific_unsupported"], 1
        )
        self.assertFalse(r["episode"]["detailed"])
        with self.assertRaisesRegex(ValueError, "incomplete conditioned"):
            stage([b], self.h / "blocked", "detailed", "think", True, 288)
        z = stage([b], self.h / "compact", "compact", "think", True, 288)[0]
        for sentinel in (
            "Private label audit",
            "Observation only",
            "left_intent",
            "current_base_delta",
        ):
            self.assertNotIn(sentinel, str(z))
        raw = read(b / "comparison.json")
        write(b / "comparison.json", [])
        with self.assertRaises(ValueError):
            report(b)
        write(b / "comparison.json", raw)
        write(a / "pairs/0000.json", dict(row, proposal="Modified explanation"))
        with self.assertRaises(ValueError):
            verify_inputs(b)

    def test_bad_annotations(self):
        for d in (
            dict(action="x"),
            dict(compact="use GT pose"),
            dict(compact="query_depth"),
            dict(compact=self.pair["detailed"]),
            dict(detailed="<think>hi"),
        ):
            with self.assertRaises(ValueError):
                validate({**self.pair, **d}, "online")
