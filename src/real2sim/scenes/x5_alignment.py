"""Execute independent native and benchmark rollouts from the same verified layouts."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from real2sim.engine import kit, read, write, status
from real2sim.robots.dojo import diagnostic
from real2sim.schemas.scene import check
from . import collection


def execute(source, folder, gpus):
    source = source.resolve()
    folder = folder.resolve()
    designs = collection.verify(source)
    keys = designs["accepted"]
    check(len(set(gpus)) == len(gpus) > 0, "Expected distinct GPUs")
    folder.mkdir(parents=True)
    (folder / "work").mkdir()
    (folder / "source").write_text(str(source))
    write(
        folder / "protocol.json",
        dict(
            keys=keys,
            source=str(source),
            gpus=gpus,
            dt=0.004,
            control_hz=25,
            hold_s=6,
            comparison="same joint actions from independent simulation states",
            limits=dict(
                position_m=0.0001,
                angle_rad=0.0001,
                joint_rad=1e-5,
                fingers_m=1e-5,
                camera_component=1e-5,
            ),
        ),
    )
    for key in keys:
        (folder / key).mkdir()
        spec = read(source / key / "scene_spec.json")
        home = np.load(source / key / "scene/initial.npz")["qpos"]
        write(folder / key / "actions.json", diagnostic(home, spec["variation"]["ik"]))
    rollout(folder, keys, gpus)


def rollout(folder, keys, gpus):
    jobs = [(key, side) for key in keys for side in ("real", "dojo")]
    status(folder, "comparing", count=len(keys))

    def worker(index):
        for key, side in jobs[index :: len(gpus)]:
            label = f"{key}-{side}"
            print("RUN", label, gpus[index], flush=True)
            kit(folder, label, gpus[index], "native_run.py", key, side)
            report = read(folder / "work" / label / "complete.json")
            check(
                report
                == dict(
                    steps=1500 + 10 * len(read(folder / key / "actions.json")),
                    backend=side,
                ),
                "Partial rollout",
            )
            print("DONE", label, report, flush=True)

    with ThreadPoolExecutor(max_workers=len(gpus)) as pool:
        list(pool.map(worker, range(len(gpus))))
    status(folder, "recorded", count=len(keys))


def finalize(folder, gpus):
    from .x5_check import audit

    keys = read(folder / "protocol.json")["keys"]
    kit(folder, "containers", gpus[0], "native_cavities.py", *keys)

    def render(i):
        kit(
            folder,
            "frames-" + str(i),
            gpus[i],
            "native_review.py",
            *keys[i :: len(gpus)],
        )

    with ThreadPoolExecutor(max_workers=len(gpus)) as pool:
        list(pool.map(render, range(min(len(keys), len(gpus)))))
    rows = audit(folder, True)
    accepted = [r["key"] for r in rows if r["same"] and r["static"]]
    if accepted:
        reloads = kit(folder, "reopen", gpus[0], "native_reload.py", *accepted)
    else:
        reloads = {}
    write(folder / "reload.json", reloads)
    status(folder, "checked", accepted=accepted)
    return rows


def release(folder, branches, *, create=False):
    from .x5_check import audit
    from .checks import digest

    folder = folder.resolve()
    choices = {}
    attempts = {}
    counts = {}
    primary = branches[0].resolve()
    for branch in branches:
        branch = branch.resolve()
        rows = audit(branch, False)
        opened = read(branch / "reload.json")
        counts[branch.name] = dict(
            checked=len(rows),
            matched=sum(r["same"] for r in rows),
            static=sum(r["static"] for r in rows),
        )
        for row in rows:
            k = row["key"]
            case = branch / k
            if branch != primary:
                check(
                    k in attempts and k not in choices, "Unexpected supplemental layout"
                )
                check(
                    read(case / "actions.json") == read(primary / k / "actions.json"),
                    "Actions changed after placement edit",
                )
                old = read(primary / k / "scene_spec.json")["instances"]
                new = read(case / "scene_spec.json")["instances"]
                check(
                    set(old) == set(new)
                    and all(old[obj] == new[obj] for obj in old if obj != "cola"),
                    "Unexpected prop change",
                )
                check(
                    read(case / "scene/physics_spec.json")
                    == read(primary / k / "scene/physics_spec.json"),
                    "Physics changed",
                )
            attempts.setdefault(k, []).append(dict(path=str(case), **row))
            if row["static"] and row["same"]:
                re = opened[k]
                check(
                    re["initial_error"] < 0.0001
                    and min(re["response"]) > 0.01
                    and np.allclose(re["damping"], [40] * 6 + [100] * 2)
                    and np.allclose(re["stiffness"], [4400] * 6 + [2300] * 2),
                    "USD reload mismatch",
                )
                choices[k] = str(case)
    check(len(choices) == len(attempts), "Some layouts still need correction")
    files = []
    for history in attempts.values():
        for row in history:
            path = Path(row["path"])
            files += [
                str(f)
                for f in path.rglob("*")
                if f.is_file() and f.suffix in [".usdc", ".npz", ".json", ".png"]
            ]
    summary = dict(
        profile="robodojo_dual_x5",
        counts=counts,
        selected=choices,
        attempts=attempts,
        files=digest(folder, files),
    )
    if create:
        write(folder / "x5.json", summary)
    else:
        check(read(folder / "x5.json") == summary, "X5 evidence changed")
    return counts


def place_branch(primary, branch, slots, gpus):
    from .restage import prepare

    keys = list(slots)
    branch.mkdir()
    (branch / "work").mkdir()
    prepare(primary, branch, keys, slots)
    write(branch / "protocol.json", dict(read(branch / "protocol.json"), gpus=gpus))
    check(
        kit(branch, "overlay", gpus[0], "native_overlay.py", *keys) == keys,
        "Missing USD overrides",
    )
    rollout(branch, keys, gpus)
    return finalize(branch, gpus)


def align_collection(source, output, gpus, slots=None):
    root = output.resolve()
    root.mkdir(parents=True)
    primary = root / "series"
    execute(source, primary, gpus)
    rows = finalize(primary, gpus)
    check(all(r["same"] for r in rows), "Inconsistent actions. See series/results.json")
    rejected = {r["key"] for r in rows if not r["static"]}
    branches = [primary]
    if rejected:
        check(
            isinstance(slots, dict) and set(slots) == rejected,
            "Review static failures in series/results.json before editing bottle positions",
        )
        branches.append(root / "placed")
        place_branch(primary, branches[-1], slots, gpus)
    return release(root, branches, create=True)
