"""No outbound network. Serve one bounded, resumable queue on a private SSH pipe."""

import base64
import fcntl
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from real2sim.motion.io import read, write
from real2sim.motion.protocol import strict_loads
from real2sim.motion.verify import check

from . import expert
from .protocol import digest, dump, wire


def packet(job, binding, stage, index):
    msg = expert.packet(job, binding, stage, index)
    text, images, manifest = wire(msg)
    return dict(
        text=text,
        refs=manifest["jpeg_sha256"],
        text_sha=manifest["prompt_sha256"],
        digest=manifest["input_digest"],
    ), images


def parse(raw):
    clean = raw.strip()
    fence = chr(96) * 3
    if clean.startswith(fence + "json") and clean.endswith(fence):
        clean = clean[7:-3].strip()
    return strict_loads(clean)


def validate(answer, spec, task, n):
    check(
        isinstance(answer, dict)
        and set(answer)
        == {
            "id",
            "model",
            "provider",
            "effort",
            "raw",
            "usage",
            "seconds",
            "body_sha",
            "echo_effort",
        },
        "response fields",
    )
    check(
        answer["model"] == spec["model"]
        and answer["provider"] == spec["provider"]
        and answer["effort"] == task["effort"]
        and answer["echo_effort"] in (None, answer["effort"]),
        "response configuration",
    )
    check(
        re.fullmatch(r"[\w.:-][\w./:-]{1,191}", answer["id"])
        and re.fullmatch("[a-f0-9]{64}", answer["body_sha"]),
        "response provenance",
    )
    check(
        0 <= answer["seconds"] < 86400 and len(answer["raw"]) <= 48000,
        "response limits",
    )
    u = answer["usage"]
    check(
        set(u)
        == {
            "input_tokens",
            "output_tokens",
            "cached_input_tokens",
            "reasoning_output_tokens",
        }
        and all(
            type(u[k]) is int and u[k] > 0 for k in ("input_tokens", "output_tokens")
        ),
        "usage",
    )
    for k, total in (
        ("cached_input_tokens", "input_tokens"),
        ("reasoning_output_tokens", "output_tokens"),
    ):
        check(
            u[k] is None or type(u[k]) is int and 0 <= u[k] <= u[total], "usage detail"
        )
    if task["phase"] == "teacher":
        from real2sim.motion.protocol import parse_reply

        return parse_reply(answer["raw"])
    out = parse(answer["raw"])
    expert.validate(task["phase"], out, task["index"], n)
    return out


class Coordinator:
    def __init__(self, root):
        self.root = root
        self.spec = read(root / "queue.json")
        self.bindings = {}
        for key, job in self.spec["jobs"].items():
            check(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", key), "bad key")
            b = read(root / "jobs" / key / "binding.json")
            check(digest(b) == job["binding"], "changed source")
            if "episode_id" in job:
                check(
                    job["episode_id"]
                    == key
                    == read(root / "jobs" / key / "source/index.json")["episode_id"],
                    "episode binding",
                )
            self.bindings[key] = b
        self.run = digest(self.spec)
        self.ids = set()

    def actor(self, phase):
        return self.spec["provider"] + "-" + phase

    def cards(self, phase):
        effort = self.spec["effort" if phase in expert.ROUTE else "review_effort"]
        tasks = {}
        images = {}
        for k, b in self.bindings.items():
            for i in range(1 if phase in ("feedback", "sequence") else b["turns"]):
                data, jpegs = packet(self.root / "jobs" / k, b, phase, i)
                if phase == "predict":
                    check(
                        data["digest"] == self.spec["jobs"][k]["inputs"][i],
                        "prediction drift",
                    )
                uid = digest([self.run, k, phase, i, data["digest"], data["text_sha"]])
                tasks[uid] = dict(
                    uid=uid, episode=k, phase=phase, index=i, effort=effort, **data
                )
                for h, img in zip(data["refs"], jpegs, strict=True):
                    images.setdefault(h, img)
        return tasks, images

    def path(self, task):
        return (
            self.root
            / "receipts"
            / task["phase"]
            / task["episode"]
            / ("%04d.json" % task["index"])
        )

    def accept(self, task, answer, *, existing=False):
        out = validate(answer, self.spec, task, self.bindings[task["episode"]]["turns"])
        check(answer["id"] not in self.ids, "duplicate response")
        if not existing:
            write(
                self.path(task),
                dict(
                    uid=task["uid"],
                    input_digest=task["digest"],
                    prompt_sha=task["text_sha"],
                    jpeg_sha=task["refs"],
                    received=time.time(),
                    response=answer,
                ),
                exclusive=True,
            )
        self.ids.add(answer["id"])
        return out

    def recover(self, task):
        old = read(self.path(task))
        check(
            old["uid"] == task["uid"]
            and old["input_digest"] == task["digest"]
            and old["prompt_sha"] == task["text_sha"]
            and old["jpeg_sha"] == task["refs"],
            "receipt mismatch",
        )
        return self.accept(task, old["response"], existing=True)

    def phases(self, exchange, workers=3):
        self.ids.clear()
        sealed = (self.root / "complete.json").exists()
        results = {}
        judges = {}
        stamps = []
        sequence = (
            expert.PHASES[:1] if self.spec["mode"] == "predict-only" else expert.PHASES
        )
        for phase in sequence:
            check(not (self.root / "PAUSE").exists(), "paused")
            tasks, images = self.cards(phase)
            pending = {}
            values = {}
            seal = self.root / "phases" / (phase + ".json")
            for uid, task in tasks.items():
                if self.path(task).exists():
                    values[uid] = self.recover(task)
                else:
                    pending[uid] = task
            if pending:
                check(
                    not seal.exists() and not (self.root / "complete.json").exists(),
                    "missing sealed result",
                )
                exchange(self, pending, images, values)
                check(set(values) == set(tasks), "partial phase")
            checkpoint = dict(
                run=self.run,
                phase=phase,
                receipts=digest([read(self.path(t)) for t in tasks.values()]),
            )
            read_only = sealed or seal.exists()
            if read_only:
                check(read(seal) == checkpoint, "changed phase")
            grouped = {k: [] for k in self.bindings}
            for uid, t in tasks.items():
                grouped[t["episode"]].append(values[uid])
            if phase == "judge":
                judges = grouped
            if self.spec["mode"] != "predict-only":

                def finish(
                    k,
                    phase=phase,
                    grouped=grouped,
                    judges=judges,
                    verify_only=read_only,
                ):
                    return k, expert.finish(
                        self.root / "jobs" / k,
                        phase,
                        grouped[k],
                        self.actor(phase),
                        (self.actor("judge"), judges.get(k)),
                        verify_only=verify_only,
                    )

                with ThreadPoolExecutor(workers) as pool:
                    results = dict(pool.map(finish, self.bindings))
            if not sealed and not seal.exists():
                write(seal, checkpoint, exclusive=True)
            stamps.append(checkpoint)
        summary = dict(
            run=self.run,
            stages=digest(stamps),
            mode=self.spec["mode"],
            responses=len(self.ids),
            passed=results,
        )
        dest = self.root / "complete.json"
        if sealed or dest.exists():
            check(read(dest) == summary, "completion drift")
        else:
            write(dest, summary, exclusive=True)
        return summary


def send(**message):
    print(dump(message), flush=True)


def receive():
    row = sys.stdin.buffer.readline(1048576)
    if not row:
        raise EOFError("client disconnected")
    return strict_loads(row.decode())


def log(root, **event):
    with (root / "transport.jsonl").open("a") as f:
        f.write(dump(dict(at=time.time(), **event)) + "\n")


def transfer(broker, tasks, images, values):
    root = broker.root
    send(op="phase", count=len(tasks), phase=next(iter(tasks.values()))["phase"])
    known = set()
    for task in tasks.values():
        for h in task["refs"]:
            if h not in known:
                send(op="jpeg", sha=h, data=base64.b64encode(images[h]).decode())
                known.add(h)
        send(op="task", task=task)
    send(op="ready")
    while True:
        event = receive()
        op = event["op"]
        if op == "end":
            log(root, op=op, stats=event["stats"])
            return
        uid = event["uid"]
        check(uid in tasks and uid not in values, "unknown or duplicate reply")
        task = tasks[uid]
        if op == "attempt":
            log(
                root,
                op=op,
                uid=uid,
                phase=task["phase"],
                episode=task["episode"],
                index=task["index"],
            )
            send(op="stop" if (root / "PAUSE").exists() else "go")
        elif op == "error":
            log(root, op=op, uid=uid, code=event["code"], elapsed=event["elapsed"])
            send(op="ack")
        else:
            check(op == "result", "unknown operation")
            try:
                values[uid] = broker.accept(task, event["answer"])
            except (ValueError, TypeError, KeyError, AttributeError, IndexError) as e:
                log(
                    root,
                    op="invalid",
                    uid=uid,
                    reason=type(e).__name__,
                    answer=event["answer"],
                )
                send(op="invalid")
            else:
                log(root, op="received", uid=uid)
                send(op="ack")


def serve(root):
    with (root / "owner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        b = Coordinator(root)
        send(
            op="hello",
            version=1,
            run=b.run,
            **{
                k: b.spec[k]
                for k in ("provider", "model", "mode", "effort", "review_effort")
            },
        )
        check(receive() == {"op": "accept", "run": b.run}, "wrong run")
        summary = b.phases(transfer)
        send(op="done", summary=summary)
