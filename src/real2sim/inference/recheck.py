"""Offline reassessment of numeric flags with identical inputs and sealed replies."""

from pathlib import Path

from real2sim.motion.io import read, write
from real2sim.motion.verify import check

from .archive import _archive, check_pair
from .coordinator import Coordinator
from .production import batch_info, index_file
from .protocol import digest
from .queue import create


def replay(root, number):
    m, g, rows = batch_info(root, number)
    path = root / g["name"]
    folder = root / "archive" / g["name"]
    original = read(folder / "summary.json")
    sealed = read(path / "complete.json")
    old = Coordinator(path)
    check(
        old.run == sealed["run"] == read(path / "production.json")["queue"],
        "original queue changed",
    )
    # Recheck receipt fingerprints against each sealed phase without reissuing a call.
    stamps = []
    for phase in ("predict", "reconcile", "judge", "feedback", "sequence"):
        receipts = [
            read(p)
            for k in g["ids"]
            for p in sorted((path / "receipts" / phase / k).glob("*.json"))
        ]
        stamp = dict(run=old.run, phase=phase, receipts=digest(receipts))
        check(
            stamp == read(path / "phases" / (phase + ".json")),
            "receipt archive changed",
        )
        stamps.append(stamp)
    check(digest(stamps) == sealed["stages"], "phase seals changed")
    keys = []
    for k in original["held"]:
        review = read(path / "jobs" / k / "final/review.json")
        if any(
            sc["exposure"] == "possible copied delta"
            for row in review["rows"]
            for sc in row["scores"].values()
        ):
            keys.append(k)
    if not keys:
        return dict(replayed=0)
    dest = folder / "offline"
    if (dest / "outcome.json").is_file():
        return read(dest / "outcome.json")["passed"]
    selected = [r for r in rows if r["episode"] in keys]
    if not (dest / "queue.json").is_file():
        create(
            dest,
            [
                dict(id=r["episode"], source=r["source"], instruction=r["instruction"])
                for r in selected
            ],
            **{
                field: old.spec[field]
                for field in ("provider", "model", "effort", "review_effort")
            },
        )
    b = Coordinator(dest)
    check(list(b.bindings) == keys, "wrong recheck scope")

    def accept_prior(broker, tasks, images, values):
        for uid, t in tasks.items():
            prior = read(old.path(t))
            check(
                (prior["input_digest"], prior["prompt_sha"], prior["jpeg_sha"])
                == (t["digest"], t["text_sha"], t["refs"]),
                "replay prompt changed",
            )
            values[uid] = broker.accept(t, prior["response"])

    result = b.phases(accept_prior)
    for phase in ("predict", "reconcile", "judge", "feedback", "sequence"):
        for p in (dest / "receipts" / phase).glob("*/*.json"):
            a = read(p)
            orig = read(path / p.relative_to(dest))
            check(
                all(
                    a[key] == orig[key]
                    for key in ("input_digest", "prompt_sha", "jpeg_sha", "response")
                ),
                "replay drift",
            )
    train = index_file(Path(m["fast"]) / "sft/base/train.jsonl", "id")
    checked = [
        check_pair(
            r, train, dest / "jobs" / r["episode"], result["passed"][r["episode"]]
        )
        for r in selected
    ]
    cache = folder / "replay-cache"
    cache.mkdir(exist_ok=True)
    stored = _archive(dest, cache)
    write(
        dest / "outcome.json",
        dict(
            run=old.run,
            source=sealed["stages"],
            replies=result["responses"],
            paid=0,
            cache=stored,
            rows=checked,
            passed=result["passed"],
        ),
        exclusive=True,
    )
    return result["passed"]
