"""Accept only physically valid and observable scene variants. Never publish trajectories here."""

from pathlib import Path
import numpy as np
from real2sim.engine import read, write, status
from real2sim.schemas.scene import check, Scene
from . import variants as v
from .checks import digest
from .review_layouts import visibility, render, VIEWS, REQUIRED
from .placement import moved


def renew(folder, r, ctx, keys, round_id, gpus):
    parent = Path(ctx[1]["episode"])
    previous = [v.centers(ctx[0])] + [
        v.centers(Scene.load(folder / key)) for key in keys
    ]
    out = []
    for key in keys:
        if not (folder / key / "rejection.json").exists():
            out.append(key)
            continue
        old = read(folder / key / "scene_spec.json")["variation"]
        new = key.split("-")[0] + f"-r{round_id}"
        child = v.propose(r, ctx, old["index"], previous, start=old["attempt"] + 1)
        v.prepare(folder / new, child, parent)
        previous.append(v.centers(child))
        out.append(new)
    fresh = [k for k in out if k not in keys]
    jobs = v.workers(
        folder, fresh, gpus, "hold", "variant_physics.py", parent, round_id
    )
    write(folder / f"holds-{round_id}.json", jobs)
    v.assess(folder, fresh, ctx[-1])
    render(folder, gpus, fresh, False, round_id)
    return out


def evidence(folder, keys):
    r = v.validate_request(read(folder / "request.json"))
    base, record, layout, reach = v.context(r)
    check(read(folder / "parent.json") == record, "Stale parent")
    parent = Path(record["episode"])
    expected = r.get("count", 1)
    check(len(keys) == len(set(keys)) == expected, "Variant count mismatch")
    all_files = ["parent.json", "placements.json", "request.json"]
    for phase, pattern in (("hold", "holds*.json"), ("render", "renders-*.json")):
        coverage = {}
        for path in sorted(folder.glob(pattern)):
            all_files.append(path.name)
            for key, slot in read(path).items():
                check(
                    slot.startswith(phase + "-") and slot.replace("-", "").isalnum(),
                    "Invalid worker reference",
                )
                check(key not in coverage, "Ambiguous job")
                coverage[key] = slot
        wanted = keys + (["base"] if phase == "render" else [])
        for key in wanted:
            slot = coverage[key]
            src = folder / "work" / slot
            check(
                (src / "exit").read_text().strip() == "0"
                and key in read(src / "complete.json"),
                "Incomplete worker",
            )
            all_files.extend(
                ["work/" + slot + "/" + name for name in ("exit", "complete.json")]
            )
    refs = []
    previous = [v.centers(base)]
    layouts = {}
    for i, key in enumerate(["base"] + keys):
        check(
            key == "base"
            or (key.split("-")[0] == f"v{i:02d}" and key.replace("-", "").isalnum()),
            "Bad variant ID",
        )
        p = folder / key
        check(not (p / "rejection.json").exists(), "Rejected scene")
        src = parent if key == "base" else p
        counts = visibility(p, src)
        check(
            all(counts[k] >= n for k, n in REQUIRED.items()),
            "Too much head camera occlusion",
        )
        camera = read(p / "preview/capture.json")["cameras"]
        if i == 0:
            refs = camera
        check(camera == refs, "Camera changed")
        all_files += [
            key + "/preview/" + f
            for f in ["capture.json", "instances.npz"] + [k + ".png" for k in VIEWS]
        ]
        child = Scene.load(src)
        if key != "base":
            variation = child.spec["variation"]
            layout.validate(variation["poses"])
            check(
                variation["index"] == i - 1
                and variation["parent"] == record["id"]
                and variation["seed"] == r.get("seed"),
                "Invalid provenance",
            )
            if variation["attempt"] < 0:
                raise ValueError("Invalid sample")
            expected_child = moved(base, variation["poses"])
            expected_child.spec.update(variation=variation, mode=r["mode"])
            check(child == expected_child, "Scene drift outside approved edits")
            c = v.centers(child)
            if r["mode"] == "batch":
                check(
                    all(np.linalg.norm(c - prior) >= 0.1 for prior in previous),
                    "Duplicate layout",
                )
            previous.append(c)
            scene = p / "scene"
            check(
                read(scene / "calibration.json")
                == read(parent / "scene/calibration.json"),
                "Changed X5 rig",
            )
            check(
                read(scene / "bodies.json") == read(parent / "scene/bodies.json"),
                "Body mismatch",
            )
            check(
                read(scene / "alignment.json")
                == v.alignment_record(parent, expected_child),
                "Proxy mismatch",
            )
            with (
                np.load(scene / "initial.npz") as a,
                np.load(parent / "scene/initial.npz") as b,
            ):
                check(
                    np.array_equal(a["qpos"], b["qpos"])
                    and all(
                        np.array_equal(a[k][0, :20], b[k][0, :20])
                        for k in ("xpos", "xquat")
                    ),
                    "Home pose changed",
                )
                for j, name in enumerate(read(scene / "bodies.json")[20:], 20):
                    obj = child.instances[name]
                    check(
                        np.array_equal(a["xpos"][0, j], obj["position_m"])
                        and np.array_equal(a["xquat"][0, j], obj["quat_wxyz"]),
                        "Stale initial pose",
                    )
            report = v.physics_report(p, reach)
            check(
                report == read(scene / "settle/validation.json"),
                "Inconsistent physical evidence",
            )
            check(
                set(read(scene / "settle/native.json"))
                == {
                    n
                    for n, o in child.instances.items()
                    if child.assets[o["asset_id"]]["source"] == "simready"
                },
                "Wrong native instances",
            )
            all_files.append(key + "/scene_spec.json")
            all_files += [
                key + "/scene/" + name
                for name in [
                    "assets.json",
                    "physics_spec.json",
                    "alignment.json",
                    "initial.npz",
                    "bodies.json",
                    "calibration.json",
                    "ready.usdc",
                ]
            ]
            all_files += [
                key + "/scene/settle/" + name
                for name in [
                    "probes.json",
                    "raw.npz",
                    "contacts.npz",
                    "native.json",
                    "robot.npz",
                    "validation.json",
                ]
            ]
        else:
            report = read(parent / "scene/settle/validation.json")
        layouts[key] = dict(
            pixels=counts,
            objects=report["objects"],
            variation=child.spec.get("variation"),
            instances=child.instances,
        )
    return dict(
        parent=record["id"],
        accepted=keys,
        mode=r["mode"],
        seed=r.get("seed"),
        views=VIEWS,
        limits=REQUIRED,
        layouts=layouts,
        files=digest(folder, sorted(set(all_files))),
    )


def finish(folder, gpus):
    r = read(folder / "request.json")
    ctx = v.context(r)
    keys = read(folder / "placements.json")
    if sum((folder / k / "rejection.json").exists() for k in keys) > max(
        2, len(keys) * 0.6
    ):
        raise ValueError(
            "Systematic failures, inspect and revise the placement policy before resampling"
        )
    for attempt in range(1, 4):
        if not any((folder / key / "rejection.json").exists() for key in keys):
            break
        check(r["mode"] == "batch", "Explicit edit failed scene review")
        keys = renew(folder, r, ctx, keys, attempt, gpus)
        write(folder / f"accepted-candidates-{attempt}.json", keys)
    check(
        not any((folder / key / "rejection.json").exists() for key in keys),
        "Layout trial budget exhausted",
    )
    for key in keys:
        s = folder / key / "scene"
        candidate = s / "candidate.usdc"
        ready = s / "ready.usdc"
        check(
            candidate.is_file() != ready.is_file(),
            "Expected one physics layer per accepted variant",
        )
        if candidate.is_file():
            candidate.rename(ready)
    write(folder / "collection.json", evidence(folder, keys))
    status(folder, "scene_ready", variants=len(keys))


def verify(folder):
    record = read(folder / "collection.json")
    check(
        read(folder / "status.json")["stage"] == "scene_ready",
        "Not a finished collection",
    )
    actual = evidence(folder, record["accepted"])
    check(
        v.catalog.fingerprint(actual) == v.catalog.fingerprint(record),
        "Changed evidence",
    )
    return record
