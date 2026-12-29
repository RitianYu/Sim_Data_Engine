"""Serial API teacher. Talk only to the existing simulation loopback bridge."""

import http.client
import json

from real2sim.motion.io import write
from real2sim.motion.protocol import strict_loads

from .coordinator import receive, send, transfer, validate
from .protocol import digest, require, wire


def request(port, method, path, data=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=230)
    try:
        conn.request(
            method,
            path,
            body=json.dumps(data) if data else None,
            headers={"Content-Type": "application/json"},
        )
        r = conn.getresponse()
        require(r.status == 200, "teacher bridge not ready, check cursor before retry")
        return strict_loads(r.read().decode())
    finally:
        conn.close()


class Teacher:
    def __init__(self, root, spec):
        self.root = root
        self.spec = spec
        self.ids = set()

    def accept(self, t, answer):
        reply = validate(answer, self.spec, t, 1)
        require(answer["id"] not in self.ids, "reused action")
        self.ids.add(answer["id"])
        write(
            self.root / f"{t['index']:04}.json",
            dict(uid=t["uid"], input_digest=t["digest"], answer=answer),
            exclusive=True,
        )
        return reply


def run(root, args):
    require(1 <= args.limit <= 50 and 1024 <= args.port <= 65535, "teacher bounds")
    root.mkdir(mode=0o700, parents=True)
    spec = dict(
        mode="teacher",
        provider=args.provider,
        model=args.model,
        effort=args.effort,
        review_effort=args.effort,
    )
    broker = Teacher(root, spec)
    run_id = digest(spec)
    send(op="hello", version=1, run=run_id, **spec)
    require(receive() == {"op": "accept", "run": run_id}, "not accepted")
    obs = request(args.port, "GET", "/observe")
    for _ in range(args.limit):
        require(not (root / "PAUSE").exists(), "paused")
        if obs.get("end"):
            break
        i = obs["turn"]
        require(
            type(i) is int and 0 <= i < 50 and len(obs["messages"]) == 2 * i + 2,
            "incomplete observation",
        )
        text, images, meta = wire(obs["messages"], teacher=True)
        uid = digest([run_id, i, meta])
        task = dict(
            uid=uid,
            episode="teacher",
            phase="teacher",
            index=i,
            effort=args.effort,
            digest=meta["input_digest"],
            text=text,
            refs=meta["jpeg_sha256"],
            text_sha=meta["prompt_sha256"],
        )
        replies = {}
        transfer(
            broker, {uid: task}, dict(zip(task["refs"], images, strict=True)), replies
        )
        require(not (root / "PAUSE").exists(), "paused")
        # No automatic resubmission if the acknowledgement is lost.
        update = request(args.port, "POST", "/step", dict(turn=i, reply=replies[uid]))
        write(
            root / f"{i:04}.ack.json",
            dict(turn=i, feedback_digest=digest(update), end=bool(update.get("end"))),
            exclusive=True,
        )
        if update.get("end"):
            obs = update
            break
        obs = request(args.port, "GET", "/observe")
        require(
            obs["turn"] == i + 1 == update["turn"]
            and obs["messages"][-1:] == update["messages"],
            "unpaired feedback",
        )
    send(
        op="done",
        summary=dict(
            actions=len(broker.ids), ended=bool(obs.get("end")), verified=False
        ),
    )
