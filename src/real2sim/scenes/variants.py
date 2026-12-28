"""Derive scene-only variants from verified, immutable parent versions."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import numpy as np
from real2sim.engine import read, write, kit, status
from real2sim.schemas.scene import check, Scene, number, vector
from real2sim.tasks import plugin
from real2sim.measure import measured_frames
from . import catalog, settle
from .placement import moved


def validate_request(r):
    common = {"version", "mode", "base", "task", "input_mode"}
    mode = r["mode"]
    if r.get("task") != "apple_transfer" or r.get("input_mode") != "prompt":
        raise NotImplementedError("No placement adapter for this task and input mode")
    if mode == "adapt":
        check(
            set(r) <= common | {"poses", "look", "replace"}
            and (r.get("poses") or r.get("look") or r.get("replace")),
            "Supply a local edit",
        )
        check(
            isinstance(r.get("poses", {}), dict)
            and all(vector(p, 3) for p in r.get("poses", {}).values()),
            "Expected x,y,yaw delta",
        )
        swaps = r.get("replace", {})
        check(
            isinstance(swaps, dict)
            and set(swaps) <= {"apple", "pear"}
            and all(isinstance(i, str) for i in swaps.values()),
            "Use registered fruit replacements",
        )
        look = r.get("look", {})
        check(
            isinstance(look, dict) and set(look) <= {"sun", "fill", "colors"},
            "Unknown appearance field",
        )
        check(
            all(
                number(look.get(k, 1)) and 0.4 <= look.get(k, 1) <= 1.6
                for k in ("sun", "fill")
            ),
            "Invalid light multiplier",
        )
        colors = look.get("colors", {})
        check(
            isinstance(colors, dict)
            and set(colors) <= {"Cobalt glaze", "Oatmeal herringbone"}
            and all(
                vector(v, 3) and all(0 <= c <= 1 for c in v) for v in colors.values()
            ),
            "Invalid linear RGB",
        )
    else:
        check(
            mode == "batch"
            and set(r) == common | {"seed", "count"}
            and type(r["seed"]) == int
            and r["seed"] >= 0
            and type(r["count"]) == int
            and r["count"] > 0,
            "Batch needs positive count and nonnegative seed",
        )
    check(isinstance(r.get("base"), str) and r["base"], "Expected registered scene ID")
    return r


def context(r):
    base, record = catalog.get(r["base"])
    check(
        base.spec["task"] == r["task"] and base.spec["input_mode"] == r["input_mode"],
        "Mismatched base intent",
    )
    layout = plugin(r["task"], "layout")
    parent = Path(record["episode"])
    for key, donor in r.get("replace", {}).items():
        source, info = catalog.get(donor)
        check(
            source.spec["base_scene_id"] == base.spec["base_scene_id"]
            and info["task"] == record["task"],
            "Incompatible design",
        )
        check(
            base.assets[key]["source"] == "procedural"
            and source.assets[key]["source"] == "simready"
            and base.assets[key]["category"] == source.assets[key]["category"],
            "Expected a matching registered USD asset",
        )
        base.assets[key] = source.assets[key]
        base.physics[key] = source.physics[key]
        base.spec["asset_source"] = "hybrid"
        base.spec.setdefault("donors", {})[key] = dict(
            id=donor, episode=info["episode"], asset_version=info["assets"][key]
        )
    reach = layout.Reach(
        read(parent / "scene/calibration.json"),
        np.load(parent / "scene/initial.npz")["qpos"],
    )
    return base, record, layout, reach


def centers(bundle):
    return np.concatenate(
        [bundle.instances[k]["position_m"][:2] for k in ("fruit_bowl", "empty_bowl")]
    )


def propose(r, context, index, previous, start=0):
    base, record, layout, reach = context
    reasons = Counter()
    for attempt in range(start, start + 100):
        if r["mode"] == "batch":
            rng = np.random.default_rng([r["seed"], index, attempt])
            poses = layout.sample(rng, base, previous, index)
            look = dict(
                sun=rng.uniform(0.48, 1.46),
                fill=rng.uniform(0.80, 1.21),
                colors={
                    "Cobalt glaze": list(
                        rng.uniform([0.004, 0.044, 0.16], [0.022, 0.154, 0.55])
                    ),
                    "Oatmeal herringbone": rng.choice(
                        [
                            [0.66, 0.57, 0.42],
                            [0.34, 0.46, 0.43],
                            [0.56, 0.39, 0.33],
                            [0.40, 0.46, 0.57],
                            [0.70, 0.66, 0.60],
                        ]
                    ).tolist(),
                },
            )
        else:
            poses = {
                k: [*base.instances[k]["position_m"][:2], 0.0] for k in layout.MOVABLE
            }
            poses.update(r.get("poses", {}))
            look = {"sun": 1.0, "fill": 1.0, "colors": {}, **r.get("look", {})}
        layout.validate(poses)
        child = moved(base, poses)
        try:
            ik = reach.check(
                *(child.instances[k]["position_m"] for k in ("apple", "empty_bowl"))
            )
        except ValueError as e:
            if r["mode"] == "adapt":
                raise
            reasons[str(e)] += 1
            continue
        child.spec.update(
            mode=r["mode"],
            variation=dict(
                parent=record["id"],
                index=index,
                seed=r.get("seed"),
                attempt=attempt,
                rejected=dict(reasons),
                poses=poses,
                look=look,
                ik=ik,
            ),
        )
        return child
    raise ValueError("No reachable layout in sampling budget")


def alignment_record(parent, child):
    report = read(parent / "scene/alignment.json")
    for name, info in child.spec.get("donors", {}).items():
        report[name] = read(Path(info["episode"]) / "scene/alignment.json")[name]
    return report


def prepare(p, child, parent):
    scene = p / "scene"
    (scene / "settle").mkdir(parents=True)
    child.save(p)
    write(scene / "alignment.json", alignment_record(parent, child))
    for name in ("calibration.json", "bodies.json"):
        shutil.copyfile(parent / "scene" / name, scene / name)
    names = read(scene / "bodies.json")
    initial = dict(np.load(parent / "scene/initial.npz"))
    for name, o in child.instances.items():
        if name == "table":
            continue
        i = names.index(name)
        initial["xpos"][0, i] = o["position_m"]
        initial["xquat"][0, i] = o["quat_wxyz"]
    np.savez(scene / "initial.npz", **initial)


def physics_report(p, reach, *, save=False):
    s = p / "scene"
    dst = s / "settle"
    report = settle.evaluate(p, Scene.load(p))
    if not report["passed"]:
        if save:
            write(dst / "failed_validation.json", report)
        raise ValueError("Unstable objects")
    raw = dict(np.load(dst / "raw.npz"))
    names = read(s / "bodies.json")
    _, _, mount, err = measured_frames(raw, read(s / "calibration.json"), names)
    values = {
        k: raw[k]
        for k in (
            "t",
            "eef_base",
            "link6_base",
            "gripper_width",
            "T_base_camera",
            "T_world_base",
        )
    }
    if save:
        np.savez_compressed(dst / "robot.npz", **values)
    else:
        with np.load(dst / "robot.npz") as actual:
            check(
                all(np.array_equal(actual[k], x) for k, x in values.items()),
                "Stale X5 trace",
            )
    report.update(
        fk_error=err,
        mount_error=mount,
        settled_ik=reach.check(
            *(raw["xpos"][-1, names.index(k)] for k in ("apple", "empty_bowl"))
        ),
    )
    return report


def workers(folder, keys, gpus, phase, script, parent, round_id=0):
    def shard(i):
        subset = keys[i :: len(gpus)]
        slot = f"{phase}-{round_id}-{i}"
        result = kit(folder, slot, gpus[i], script, parent, *subset)
        check(set(result) == set(subset), "Incomplete " + phase)
        return {k: slot for k in subset}

    with ThreadPoolExecutor(max_workers=len(gpus)) as pool:
        return {
            k: v
            for group in pool.map(shard, range(min(len(keys), len(gpus))))
            for k, v in group.items()
        }


def build(folder, gpus):
    r = validate_request(read(folder / "request.json"))
    ctx = context(r)
    base, record, _, reach = ctx
    parent = Path(record["episode"])
    write(folder / "parent.json", record)
    status(folder, "placing")
    previous = [centers(base)]
    keys = []
    for i in range(r.get("count", 1)):
        key = f"v{i + 1:02d}"
        child = propose(r, ctx, i, previous)
        prepare(folder / key, child, parent)
        previous.append(centers(child))
        keys.append(key)
        print(
            "PLACED",
            key,
            child.spec["variation"]["ik"]["side"],
            previous[-1],
            flush=True,
        )
    write(folder / "placements.json", keys)
    status(folder, "settling", gpus=gpus, count=len(keys))
    jobs = workers(folder, keys, gpus, "hold", "variant_physics.py", parent)
    write(folder / "holds.json", jobs)
    assess(folder, keys, reach)
    status(folder, "settled", count=len(keys))


def assess(folder, keys, reach):
    for key in keys:
        p = folder / key
        try:
            report = physics_report(p, reach, save=True)
            write(p / "scene/settle/validation.json", report)
            print("PHYSICS PASS", key, flush=True)
        except ValueError as e:
            write(p / "rejection.json", {"phase": "physics", "reason": str(e)})
            print("REJECT", key, str(e), flush=True)
