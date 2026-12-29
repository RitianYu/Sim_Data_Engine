"""Bind new expert queues to a frozen Fast release. No network calls."""

import json
import random
import shutil
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from real2sim.labels import author, export
from real2sim.motion.io import read, write
from real2sim.motion.protocol import public_task
from real2sim.motion.verify import check

from . import queue
from .protocol import digest


def index_file(path, key):
    result = {}
    with path.open() as f:
        for line in f:
            item = json.loads(line)
            check(item[key] not in result, "duplicate key")
            result[item[key]] = item
    return result


def pair_groups(rows, n, seed):
    """Use distinct examples but match the first two groups by arm and step count."""
    rng = random.Random(seed)
    buckets = defaultdict(list)
    for row in rows:
        buckets[row["arm"], row["steps"]].append(row)
    couples = []
    for bucket in buckets.values():
        rng.shuffle(bucket)
        couples.extend(zip(bucket[::2], bucket[1::2], strict=False))
    rng.shuffle(couples)
    if len(couples) < n:
        return [rows[i : i + n] for i in range(0, len(rows), n)]
    left, right = map(list, zip(*couples[:n], strict=True))
    used = {r["episode"] for r in left + right}
    tail = [r for r in rows if r["episode"] not in used]
    rng.shuffle(tail)
    return [left, right] + [tail[i : i + n] for i in range(0, len(tail), n)]


def freeze(root, fast, accepted, previous, n, seed):
    check(1 <= n <= 100, "batch size")
    fast = fast.resolve()
    records = index_file(fast / "episodes.jsonl", "episode")
    train = index_file(fast / "sft/base/train.jsonl", "id")
    check(
        len(train) == len(records) == read(fast / "summary.json")["episodes"],
        "Fast coverage",
    )

    def validate(k):
        row = records[k]
        cfg = read(Path(row["source"]) / "run/session.json")
        receipt = accepted / (k + ".json")
        check(export.sha(receipt) == row["index"], "changed acceptance: " + k)
        p = read(receipt)
        check(
            p["id"] == k and p["status"] == "passed" and p["turns"] == row["steps"],
            "physical binding",
        )
        check(
            Path(p["result"]).parent / "order/batch/v00" == Path(row["source"])
            and export.sha(Path(p["result"])) == p["result_sha256"],
            "wrong source",
        )
        public_task(cfg, row["instruction"])
        check(cfg["mode"] == "expert" and cfg["planner"] == "curobo", "planner")
        f = train[k + "#fast"]
        check(
            f["meta"]["episode"] == k
            and f["turn_n"] == row["steps"]
            and not f["enable_thinking"]
            and row["instruction"] in f["messages"][0]["content"]
            and set(f["images"]) == set(row["hashes"]),
            "Fast record",
        )

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(validate, records))
    prior = {}
    touched = set()
    for p in sorted(previous.glob("g*/*/binding.json")):
        b = read(p)
        k = b["id"]
        if k not in records:
            continue
        check(author.digest(b) == records[k]["binding"], "prior ID drift " + k)
        touched.add(k)
        job = p.parent
        verdict = job / "final/episode.json"
        if not verdict.is_file():
            continue
        ep = read(verdict)
        if not all(ep["passed"].get(s) for s in ("fast", "compact", "detailed")):
            continue
        check(
            k not in prior
            and ep["turns"] == records[k]["steps"]
            and (job / "alignment.json").exists(),
            "prior collision",
        )
        check(
            ep["review"] == author.digest(read(job / "final/review.json")),
            "review changed",
        )
        check(len(author.frozen(job / "final")[1]) == ep["turns"], "prior labels")
        prior[k] = dict(job=str(job), verdict=export.sha(verdict))
    fresh = [r for k, r in records.items() if k not in touched]
    retry = [r for k, r in records.items() if k in touched and k not in prior]
    groups = pair_groups(fresh, n, seed)
    groups.extend(retry[i : i + n] for i in range(0, len(retry), n))
    todo = [r["episode"] for g in groups for r in g]
    check(
        len(todo) == len(set(todo)) and set(todo) == set(records) - prior.keys(),
        "cohort coverage",
    )
    index = dict(
        fast=str(fast),
        accepted=str(accepted),
        manifest=export.sha(fast / "episodes.jsonl"),
        train=export.sha(fast / "sft/base/train.jsonl"),
        reused=prior,
        previous_attempts=[r["episode"] for r in retry],
        batches=[],
    )
    for i, g in enumerate(groups):
        ids = [r["episode"] for r in g]
        turns = sum(r["steps"] for r in g)
        index["batches"].append(
            dict(
                name=f"b{i:03}",
                ids=ids,
                steps=turns,
                requests=3 * turns + 2 * len(ids),
                arms=dict(Counter(r["arm"] for r in g)),
            )
        )
    write(root / "campaign.json", index, exclusive=True)
    return dict(
        reuse=len(prior),
        pending=len(todo),
        fresh=len(fresh),
        retry=len(retry),
        batches=len(groups),
        calls=sum(g["requests"] for g in index["batches"]),
        first=index["batches"][:2],
        digest=digest(index),
    )


def batch_info(root, number):
    m = read(root / "campaign.json")
    check(0 <= number < len(m["batches"]), "invalid batch")
    g = m["batches"][number]
    fast = Path(m["fast"])
    check(
        export.sha(fast / "episodes.jsonl") == m["manifest"]
        and export.sha(fast / "sft/base/train.jsonl") == m["train"],
        "release drift",
    )
    rs = index_file(fast / "episodes.jsonl", "episode")
    check(
        all(
            k not in m["reused"]
            and export.sha(Path(m["accepted"]) / (k + ".json")) == rs[k]["index"]
            for k in g["ids"]
        ),
        "overlap or changed source",
    )
    return m, g, [rs[k] for k in g["ids"]]


def prepare(root, number, workers):
    m, g, rows = batch_info(root, number)
    check(not (root / "STOP").exists(), "production stopped")
    path = root / g["name"]
    check(not path.exists(), "queue already exists, resume from its plan")
    stat = shutil.disk_usage(root)
    import os

    fs = os.statvfs(root)
    check(
        stat.free > 10 * 2**30
        and (not fs.f_files or fs.f_favail > max(10000, 50 * g["steps"])),
        "storage guard",
    )
    spec = queue.create(
        path,
        [
            dict(id=r["episode"], source=r["source"], instruction=r["instruction"])
            for r in rows
        ],
        workers=workers,
    )
    check(list(spec["jobs"]) == g["ids"], "queue coverage")
    write(
        path / "production.json",
        dict(campaign=digest(m), batch=g, queue=digest(spec)),
        exclusive=True,
    )
    return dict(name=g["name"], digest=digest(spec), requests=g["requests"])
