"""Reconcile archived annotation decisions and a frozen Fast cohort without publishing."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from real2sim.labels import export
from real2sim.motion.io import read, write
from real2sim.motion.verify import check

from .archive import check_pair
from .production import index_file
from .protocol import digest


def verify_prior(root):
    m = read(root / "campaign.json")
    fast = Path(m["fast"])
    check(
        export.sha(fast / "episodes.jsonl") == m["manifest"]
        and export.sha(fast / "sft/base/train.jsonl") == m["train"],
        "Fast release drift",
    )
    records = index_file(fast / "episodes.jsonl", "episode")
    train = index_file(fast / "sft/base/train.jsonl", "id")

    def verify(k):
        job = Path(m["reused"][k]["job"])
        check(
            export.sha(job / "final/episode.json") == m["reused"][k]["verdict"],
            "prior verdict changed",
        )
        passed = read(job / "final/episode.json")["passed"]
        check(all(passed[s] for s in ("fast", "compact", "detailed")), "rejected prior")
        return check_pair(records[k], train, job, passed, reuse=True)

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(verify, m["reused"]))
    write(root / "reused.json", dict(campaign=digest(m), rows=rows))
    return {"reused": len(rows), "steps": sum(r["steps"] for r in rows)}


def inventory(root):
    m = read(root / "campaign.json")
    prior = read(root / "reused.json")
    check(prior["campaign"] == digest(m), "wrong prior")
    check(
        [r["episode"] for r in prior["rows"]] == list(m["reused"]), "wrong prior roster"
    )
    merged = list(prior["rows"])
    pending = []
    pending_calls = received = 0
    for g in m["batches"]:
        path = root / g["name"]
        folder = root / "archive" / g["name"]
        if not (folder / "summary.json").is_file():
            pending.extend(g["ids"])
            pending_calls += g["requests"]
            received += sum(1 for _ in (path / "receipts").glob("*/*/*.json"))
            continue
        group = read(folder / "accepted-and-held.json")
        check(
            [r["episode"] for r in group] == g["ids"]
            and read(path / "production.json")["campaign"] == digest(m),
            "wrong archive",
        )
        check(
            read(folder / "summary.json")["responses"] == g["requests"],
            "partial archive",
        )
        replay = folder / "offline/outcome.json"
        if replay.exists():
            change = read(replay)
            check(
                change["source"] == read(path / "complete.json")["stages"]
                and change["paid"] == 0,
                "wrong recheck",
            )
            updates = {r["episode"]: r for r in change["rows"]}
            check(
                set(updates) <= set(read(folder / "summary.json")["held"]),
                "unexpected revision",
            )
            group = [updates.get(r["episode"], r) for r in group]
        merged.extend(group)
    seen = set()
    accepted = []
    held = []
    for row in merged:
        k = row["episode"]
        check(k not in seen, "duplicate label")
        seen.add(k)
        verdict = Path(row["job"]) / "final/episode.json"
        check(
            export.sha(verdict) == row["verdict"]
            and read(verdict)["passed"] == row["passed"],
            "changed decision",
        )
        (
            accepted
            if all(row["passed"][s] for s in ("fast", "compact", "detailed"))
            else held
        ).append(row)
    fast = Path(m["fast"])
    check(export.sha(fast / "episodes.jsonl") == m["manifest"], "changed Fast cohort")
    check(
        len(seen) + len(pending) == len(seen.union(pending))
        and seen.union(pending) == set(index_file(fast / "episodes.jsonl", "episode")),
        "coverage",
    )
    summary = dict(
        reused=len(prior["rows"]),
        both=len(accepted),
        held=len(held),
        unarchived=len(pending),
        requests_left=pending_calls - received,
    )
    write(
        root / "inventory.json",
        dict(summary=summary, accepted=accepted, held=held, pending=pending),
    )
    return summary
