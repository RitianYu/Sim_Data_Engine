"""All tests use local synthetic or recorded inputs. Never contact a model."""

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from real2sim.harness import tools
from real2sim.inference import coordinator as c
from real2sim.inference import expert, protocol, queue, teacher
from real2sim.motion import protocol as policy
from real2sim.motion.io import read, write


def public():
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), (35, 126, 178)).save(buf, "PNG")
    state = {k: dict.fromkeys(parts, 0) for k, parts in policy.PARTS.items()}
    return policy.messages("apple_transfer", [(state, [buf.getvalue()] * 3)], []), state


class Inference(unittest.TestCase):
    def test_harness(self):
        self.assertIn("inference_prepare", tools.catalog()["local"])
        self.assertTrue(
            any(
                "r2s-inference" in x for x in tools.route("create", "dataset", "curobo")
            )
        )
        self.assertFalse(
            any("r2s-inference" in x for x in tools.route("adapt", "scene"))
        )

    def test_reject_hidden_instruction(self):
        cfg = {
            "operation": dict(
                kind="pick",
                target="o7",
                object_name="red apple",
                arm="left",
                hold_seconds=0.5,
            )
        }
        original = policy.task_text(cfg)
        self.assertEqual(policy.public_task(cfg), original)
        neutral = original.replace(" with the left arm", "")
        self.assertEqual(policy.public_task(cfg, neutral), neutral)
        with self.assertRaises(ValueError):
            policy.public_task(cfg, "Grab it at the known pose")
        with self.assertRaises(ValueError):
            policy.public_task(cfg, neutral.replace("red", "green"))

    def test_wire(self):
        messages, _ = public()
        text, imgs, meta = protocol.wire(messages)
        self.assertEqual(len(imgs), 3)
        self.assertEqual(meta["input_digest"], protocol.digest(messages))
        for i, camera in enumerate(policy.CAMERAS):
            self.assertIn(f"[{camera}]", text)
            self.assertEqual(
                base64.b64decode(
                    messages[-1]["content"][2 + 2 * i]["image_url"]["url"].split(",")[1]
                ),
                imgs[i],
            )
        messages[-1]["content"].pop()
        with self.assertRaises(ValueError):
            protocol.wire(messages)

    def test_bundle_interrupted(self):
        def interrupted(source, path):
            write(path / "one.json", {})
            raise RuntimeError("staging interrupted")

        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "review"
            with self.assertRaises(RuntimeError):
                expert.publish_bundle(None, dst, interrupted)
            self.assertFalse(dst.exists())
            expert.publish_bundle(
                None, dst, lambda _, part: write(part / "one.json", {"id": 1})
            )
            self.assertEqual(read(dst / "one.json"), {"id": 1})

    def test_formats(self):
        for raw in ['{"foo":1,"foo":2}', "not JSON"]:
            with self.assertRaises(ValueError):
                c.parse(raw)
        with self.assertRaises(ValueError):
            expert.validate("feedback", {"ratings": ["M"]}, 0, 2)
        with self.assertRaises(ValueError):
            expert.validate("predict", {"action": "now"}, 0, 1)
        with self.assertRaises(ValueError):
            queue.create(Path("."), [], effort="median")

    def test_online_serial(self):
        messages, action = public()
        reply = {k: "Observation in current view" for k in policy.NOTES}
        text = json.dumps(reply) + "\n" + policy.action_text(action)
        args = SimpleNamespace(
            provider="tokenlink",
            model="gpt-6.3-astra",
            effort="low",
            limit=2,
            port=18001,
        )
        hello = {}
        observed = dict(turn=0, messages=messages)
        nextobs = dict(
            turn=1,
            messages=messages
            + [
                dict(role="assistant", content=text),
                json.loads(json.dumps(messages[-1])),
            ],
        )

        def respond(b, tasks, imgs, outputs):
            (uid,) = tasks
            t = tasks[uid]
            self.assertEqual(t["phase"], "teacher")
            self.assertEqual(len(t["refs"]), 3 * (t["index"] + 1))
            a = dict(
                id="response-" + str(t["index"]),
                raw=text,
                model=args.model,
                provider=args.provider,
                effort="low",
                echo_effort="low",
                body_sha="a" * 64,
                seconds=1,
                usage=dict(
                    input_tokens=100,
                    output_tokens=50,
                    cached_input_tokens=0,
                    reasoning_output_tokens=None,
                ),
            )
            outputs[uid] = b.accept(t, a)
            with self.assertRaises(ValueError):
                b.accept(t, a)

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(
                teacher,
                "request",
                side_effect=[
                    observed,
                    dict(turn=1, messages=messages[-1:]),
                    nextobs,
                    {"end": True},
                ],
            ) as http,
            patch.object(teacher, "send", side_effect=lambda **kw: hello.update(kw)),
            patch.object(
                teacher,
                "receive",
                side_effect=lambda: dict(op="accept", run=hello["run"]),
            ),
            patch.object(teacher, "transfer", side_effect=respond),
        ):
            root = Path(d) / "run"
            teacher.run(root, args)
            self.assertEqual(http.call_count, 4)
            self.assertEqual(http.call_args_list[1].args[3]["reply"]["action"], action)
            self.assertTrue(read(root / "0001.ack.json")["end"])
            self.assertEqual(
                hello["summary"], dict(actions=2, ended=True, verified=False)
            )

    def test_predict_only_resume_and_tamper(self):
        messages, _ = public()
        from real2sim.labels.intent import PREDICT_FIELDS

        pred = dict.fromkeys(PREDICT_FIELDS, "hold")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bind = {"turns": 1}
            jobs = {
                "k": {
                    "binding": protocol.digest(bind),
                    "inputs": [protocol.digest(messages)],
                }
            }
            write(root / "jobs/k/binding.json", bind)
            write(
                root / "queue.json",
                dict(
                    jobs=jobs,
                    provider="tokenlink",
                    model="astra",
                    effort="low",
                    review_effort="low",
                    mode="predict-only",
                ),
            )

            def answer(b, tasks, images, out):
                (uid,) = tasks
                a = dict(
                    id="response-1",
                    raw=json.dumps(pred),
                    model="astra",
                    provider="tokenlink",
                    effort="low",
                    echo_effort="high",
                    body_sha="a" * 64,
                    seconds=1,
                    usage=dict(
                        input_tokens=10,
                        output_tokens=5,
                        cached_input_tokens=0,
                        reasoning_output_tokens=None,
                    ),
                )
                with self.assertRaises(ValueError):
                    b.accept(tasks[uid], a)
                a["echo_effort"] = "low"
                out[uid] = b.accept(tasks[uid], a)

            with patch.object(expert, "packet", return_value=messages):
                first = c.Coordinator(root).phases(answer)
                self.assertFalse(first["passed"])
                self.assertEqual(c.Coordinator(root).phases(None), first)
                seal = root / "phases/predict.json"
                original = read(seal)
                seal.unlink()
                with self.assertRaises(FileNotFoundError):
                    c.Coordinator(root).phases(None)
                self.assertFalse(seal.exists())
                write(seal, original)
                path = root / "receipts/predict/k/0000.json"
                row = read(path)
                row["uid"] = "invalid"
                write(path, row)
                with self.assertRaises(ValueError):
                    c.Coordinator(root).phases(None)
