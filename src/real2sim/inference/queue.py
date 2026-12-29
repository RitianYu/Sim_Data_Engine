"""One immutable cohort per queue. Only coordinator writes to it."""

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from real2sim.motion.io import read, write
from real2sim.motion.verify import check

from . import expert
from .protocol import digest

EFFORTS = ("low", "medium", "high", "xhigh")
PROVIDERS = ("tokenlink", "openai-compatible", "codex")
STRENGTHS = (*EFFORTS, "default")


def create(
    root,
    rows,
    *,
    provider="tokenlink",
    model="gpt-6.3-astra",
    effort="low",
    review_effort="low",
    predict_only=False,
    workers=2,
):
    check(
        provider in PROVIDERS and re.fullmatch(r"[\w.:-][\w./:-]{0,159}", model),
        "provider or model",
    )
    check(effort in STRENGTHS and review_effort in STRENGTHS, "effort")
    if provider == "tokenlink":
        check(
            model == "gpt-6.3-astra" and "default" not in (effort, review_effort),
            "explicit Astra effort required",
        )
    check(
        isinstance(rows, list) and rows and 1 <= workers <= 8, "manifest or CPU workers"
    )
    items = {}
    for row in rows:
        check(
            set(row) in ({"source", "id"}, {"source", "id", "instruction"}),
            "manifest fields",
        )
        key = row["id"]
        check(
            re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", key) and key not in items,
            "episode id",
        )
        source = Path(row["source"]).resolve(strict=True)
        check(source not in items.values(), "duplicate trajectory")
        items[key] = source
    root.mkdir(mode=0o700, parents=True)

    def prepare(row):
        k = row["id"]
        d = root / "jobs" / k
        expert.prepare(d, items[k], row.get("instruction"), episode_id=k)
        return k, dict(
            binding=digest(read(d / "binding.json")),
            inputs=read(d / "source/index.json")["inputs"],
            episode_id=k,
        )

    with ThreadPoolExecutor(workers) as pool:
        jobs = dict(pool.map(prepare, rows))
    spec = dict(
        version=1,
        provider=provider,
        model=model,
        effort=effort,
        review_effort=review_effort,
        mode="predict-only" if predict_only else "expert",
        jobs=jobs,
    )
    write(root / "queue.json", spec, exclusive=True)
    return spec


def status(root):
    spec = read(root / "queue.json")
    return dict(
        mode=spec["mode"],
        episodes=len(spec["jobs"]),
        paused=(root / "PAUSE").exists(),
        phases={
            p: dict(
                received=len(list((root / "receipts" / p).glob("*/*.json"))),
                sealed=(root / "phases" / (p + ".json")).exists(),
            )
            for p in expert.PHASES
        },
        completed=(root / "complete.json").is_file(),
    )
