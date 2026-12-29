"""Verify both training views offline, then archive the image cache."""

import fcntl
import hashlib
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from real2sim.labels import export
from real2sim.labels.review import checked_episode
from real2sim.motion.io import read, turn, write
from real2sim.motion.protocol import public_task
from real2sim.motion.verify import check

from .coordinator import Coordinator
from .production import batch_info, index_file
from .protocol import digest


def check_pair(row, train, job, passed, *, reuse=False):
    k = row["episode"]
    folder = job / "final"
    src = export.origin(folder)
    check(src[0] == Path(row["source"]) / "run", "source drift")
    check(checked_episode(folder)["passed"] == passed, "verdict drift")
    if reuse:
        # Legacy jobs used the frozen task and ID only at export. Rebind in memory.
        binding = read(job / "binding.json")
        from real2sim.labels import author

        check(
            author.digest(binding) == row["binding"] and binding["id"] == k,
            "legacy binding mismatch",
        )
        task = public_task(src[1], row["instruction"])
        src = (
            src[0],
            dict(src[1], bound_episode_id=k, public_instruction=task),
            *src[2:],
        )
    actual, _ = export.sample(src, None, "fast", separate_styles=True)
    check(actual == train[k + "#fast"], "Fast conversation mismatch " + k)
    for i in range(row["steps"]):
        for cam in export.CAMERAS:
            data = export.training_image(turn(src[0], i) / ("cam_" + cam + ".png"), 640)
            check(
                hashlib.sha256(data).hexdigest()
                == row["hashes"][f"images/{k}/{i:04}_{cam}.jpg"],
                "image mismatch",
            )
    if all(passed.values()):
        for style in ("compact", "detailed"):
            text, _ = export.sample(src, style, "think", separate_styles=True)
            check(
                text["id"] == k + "#" + style + "#think"
                and text["images"] == actual["images"],
                "unpaired image",
            )
            for n, (a, b) in enumerate(
                zip(actual["messages"], text["messages"], strict=True)
            ):
                if a["role"] == "assistant":
                    check(
                        b.pop("reasoning_content") == src[3][n // 2 - 1][style],
                        "missing annotation",
                    )
                check(a == b, "state or action mismatch")
    return dict(
        episode=k,
        job=str(job),
        steps=row["steps"],
        passed=passed,
        verdict=export.sha(folder / "episode.json"),
    )


def _cache(p):
    return (
        (
            p.is_relative_to("jobs")
            and len(p.parts) == 5
            and p.parts[2:4]
            in {
                ("source", "packets"),
                ("final", "packets"),
                ("review", "observations"),
                ("review", "feedback"),
            }
        )
        and p.suffix == ".json"
        and p.stem.isdecimal()
    )


def _archive(path, folder, restore=False):
    """Pack the regenerable image-heavy JSON independently. Keep all labels in place."""
    archive = folder / "cache.tar.gz"
    if not archive.is_file():
        check(not restore, "no archive")
        files = {
            p.relative_to(path): export.sha(p)
            for p in path.rglob("*.json")
            if _cache(p.relative_to(path))
        }
        check(files, "empty archive")
        with TemporaryDirectory(dir=folder) as tmp:
            part = Path(tmp) / "cache.tar.gz"
            with tarfile.open(part, "w:gz", compresslevel=1) as t:
                for name in sorted(files):
                    t.add(path / name, arcname=str(name), recursive=False)
            write(folder / "cache.json", {str(k): v for k, v in files.items()})
            part.rename(archive)
    expected = read(folder / "cache.json")
    seen = set()
    with tarfile.open(archive, "r:gz") as t:
        for member in t:
            name = member.name
            item = Path(name)
            check(
                member.isfile()
                and not item.is_absolute()
                and ".." not in item.parts
                and _cache(item)
                and name not in seen
                and name in expected,
                "bad cached member",
            )
            data = t.extractfile(member).read()
            check(
                hashlib.sha256(data).hexdigest() == expected[name], "archive corruption"
            )
            target = path / item
            check(target.resolve().is_relative_to(path.resolve()), "bad archive path")
            if target.exists():
                check(export.sha(target) == expected[name], "cache changed")
            elif restore:
                with target.open("xb") as f:
                    f.write(data)
            seen.add(name)
    check(seen == expected.keys(), "incomplete archive")
    if not restore:
        for name in expected:
            (path / name).unlink(missing_ok=True)
    return dict(files=len(seen), bytes=archive.stat().st_size, sha=export.sha(archive))


def archive(root, number, restore=False):
    m, g, rows = batch_info(root, number)
    path = root / g["name"]
    folder = root / "archive" / g["name"]
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    check((path / "complete.json").is_file(), "incomplete queue")
    with (path / "owner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        b = Coordinator(path)
        check(
            read(path / "production.json")
            == dict(campaign=digest(m), batch=g, queue=b.run),
            "wrong campaign",
        )
        check(
            b.spec["mode"] == "expert"
            and b.spec["effort"] == b.spec["review_effort"] == "low"
            and list(b.bindings) == g["ids"],
            "wrong cohort",
        )
        if restore:
            summary = read(folder / "summary.json")
            check(
                export.sha(folder / "cache.tar.gz") == summary["cache"]["sha"],
                "invalid archive",
            )
            return _archive(path, folder, True)
        if (folder / "summary.json").exists():
            report = read(folder / "summary.json")
            check(report["cache"] == _archive(path, folder), "changed archive")
            return report

        def missing(*args):
            raise ValueError("unconfirmed receipts")

        t = time.monotonic()
        done = b.phases(missing, workers=4)
        check(
            done["responses"] == g["requests"] and set(done["passed"]) == set(g["ids"]),
            "missing responses",
        )
        train = index_file(Path(m["fast"]) / "sft/base/train.jsonl", "id")

        def one(row):
            k = row["episode"]
            return check_pair(row, train, path / "jobs" / k, done["passed"][k])

        with ThreadPoolExecutor(4) as pool:
            paired = list(pool.map(one, rows))
        write(folder / "accepted-and-held.json", paired)
        cached = _archive(path, folder)
        held = [r["episode"] for r in paired if not all(r["passed"].values())]
        report = dict(
            group=g["name"],
            responses=done["responses"],
            steps=g["steps"],
            episodes=len(rows),
            held=held,
            both=len(rows) - len(held),
            cache=cached,
            seconds=time.monotonic() - t,
            **{
                s: sum(r["passed"][s] for r in paired)
                for s in ("compact", "detailed", "fast")
            },
        )
        write(folder / "summary.json", report, exclusive=True)
        return report
