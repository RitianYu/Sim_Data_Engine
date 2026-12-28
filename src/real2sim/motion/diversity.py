"""Compare measured, arc-length matched Base paths from independently verified runs."""

from itertools import combinations
from pathlib import Path

import numpy as np

from real2sim.grasp.paths import VARIANTS, recipe
from real2sim.tasks.trace import load

from .io import read, turn, write
from .verify import check

MINIMUM = {"grasp_deg": 5.0, "approach_mm": 10.0, "carry_mm": 10.0}
INITIAL = (
    "qpos",
    "ctrl",
    "xpos",
    "xquat",
    "T_world_base",
    "T_base_eef",
    "T_base_camera",
    "gripper_width",
)


def initial(root):
    with np.load(turn(root, 0) / "states.npz") as d:
        return {k: d[k][0] for k in INITIAL}


def compare_start(first, other):
    error = {}
    for k, v in first.items():
        check(v.shape == other[k].shape, "initial dimensions")
        error[k] = float(abs(v - other[k]).max())
        check(error[k] <= 1e-6, "changed initial " + k)
    return error


def resample(points):
    dist = np.r_[0, np.linalg.norm(np.diff(points, axis=0), axis=1).cumsum()]
    check(np.isfinite(dist[-1]) and dist[-1] > 1e-6, "degenerate leg")
    keep = np.r_[True, np.diff(dist) > 0]
    s = np.linspace(0, dist[-1], 101)
    curve = np.array([np.interp(s, dist[keep], a[keep]) for a in points.T]).T
    return {"length_mm": float(dist[-1]), "path_mm": curve.tolist()}


def spacing(a, b):
    gap = abs((a["yaw_deg"] - b["yaw_deg"] + 90) % 180 - 90)
    delta = {"grasp_deg": gap}
    pick = "lift_only" in a
    check(pick == ("lift_only" in b), "mixed pick and carry")
    for leg in ("approach", "lift_only") if pick else ("approach", "carry"):
        d = np.array(a[leg]["path_mm"]) - np.array(b[leg]["path_mm"])
        delta[leg + "_mm"] = float(np.sqrt((d**2).sum(1).mean()))
    if "traverse" in a and "traverse" in b:
        diff = np.asarray(a["traverse"]["path_mm"]) - np.asarray(
            b["traverse"]["path_mm"]
        )
        delta["traverse_mm"] = float(np.sqrt((diff**2).sum(1).mean()))
    gates = (
        MINIMUM
        if not pick
        else {"grasp_deg": MINIMUM["grasp_deg"], "approach_mm": MINIMUM["approach_mm"]}
    )
    return dict(**delta, distinct=all(delta[k] >= v for k, v in gates.items()))


def lateral_mm(points):
    """Signed extreme distance from the horizontal chord, positive to the left."""
    xy = points[:, :2] - points[0, :2]
    x, y = xy[-1]
    length = np.hypot(x, y)
    check(length > 1e-6, "zero horizontal displacement")
    dev = xy @ np.array([-y, x]) / length
    return float(dev[np.argmax(abs(dev))])


def measure(root, cal, online, n):
    stages = [m["stage"] for m in read(root / "work/macros.json")]
    data, _ = load(root, n)
    zero = read(turn(root, 0) / "obs.json")["step"]

    def start(stage):
        return read(turn(root, stages.index(stage)) / "obs.json")["step"] - zero

    arm = read(root / "session.json").get("operation", {}).get("arm", "left")
    pose = data["T_base_eef"][:, ("left", "right").index(arm)]
    xyz = pose[:, :3, 3] * 1000
    i = online["steps"]["pinch"] - zero
    pick = "place_grip" not in stages
    check(
        online["arm"] == arm
        and start("pick_grip") <= i < (len(pose) if pick else start("place_grip")),
        "unexpected grasp",
    )
    R = pose[i, :3, :3] @ cal["R_link6_gripper"]
    crossing = (
        xyz[start("transit" if "transit" in stages else "carry") : start("place") + 1]
        if not pick
        else None
    )
    return {
        "yaw_deg": float(np.rad2deg(np.arctan2(R[1, 0], R[0, 0]))),
        "grasp_mm": xyz[i].tolist(),
        "grasp_base": pose[i].tolist(),
        "approach": resample(xyz[: start("pick_grip") + 1]),
        **(
            {
                "lift_only": resample(xyz[start("lift") :]),
                "approach_offset_mm": lateral_mm(xyz[: start("pick") + 1]),
            }
            if pick
            else {
                "carry": resample(xyz[start("lift") : start("place") + 1]),
                "traverse": resample(crossing),
                "approach_offset_mm": lateral_mm(xyz[: start("pick") + 1]),
                "traverse_offset_mm": lateral_mm(crossing),
                "traverse_z_mm": float(crossing[:, 2].max()),
            }
        ),
        "macros": len(stages),
        "holds": n - len(stages),
        "sim_s": float(data["t"][-1] - data["t"][0]),
        "render_s": sum(
            read(turn(root, j) / "frame.json")["seconds"] for j in range(n + 1)
        ),
    }


def choose(accepted, count):
    check(1 <= count <= VARIANTS, "count out of range")
    ids = sorted(accepted)
    pairs = {(i, j): spacing(accepted[i], accepted[j]) for i, j in combinations(ids, 2)}
    # First maximize cardinality, then prefer the lowest indices, including the control.
    for n in range(min(count, len(ids)), -1, -1):
        for subset in combinations(ids, n):
            if all(pairs[p]["distinct"] for p in combinations(subset, 2)):
                return list(subset), [
                    dict(a=i, b=j, **v) for (i, j), v in pairs.items()
                ]


def inspect(folder, reference, start):
    from .replay import verify

    r = read(folder / "status.json")
    root = folder / "run"
    i = r["variant"]
    check("finished" in r and r["recipe"] == recipe(i), "candidate metadata")
    r.update(folder=str(folder), planned=False, online_pass=False, executed=False)
    if (root / "work/planning_time.json").exists():
        r.update(planner_s=read(root / "work/planning_time.json")["wall_s"])
    if (root / "work/macros.json").exists():
        r.update(
            planned=True,
            solver_s=sum(read(root / "work/plan/complete.json")["seconds"].values()),
        )
    if (turn(root, 0) / "states.npz").exists():
        r["start_error"] = compare_start(start, initial(root))
    if (root / "online.json").exists():
        r.update(online_pass=read(root / "online.json")["passed"], executed=True)
    if "error" in r:
        check(not r["verified"], "errored record marked verified")
        return r
    cfg = read(root / "session.json")
    check(
        cfg.get("variant", 0) == i
        and cfg["planner"] == "curobo"
        and all(
            cfg[k] == reference[k]
            for k in ("scene", "release", "criteria", "hold_ticks", "task")
        ),
        "different protocol",
    )
    report = verify(root, folder / "replay")
    check(
        r["verified"] == report["task_verified"] and r["executed"],
        "inconsistent verification",
    )
    n = report["turns"]
    r.update(
        turns=n,
        online=report["online"],
        reproduced=report["reproduced"],
        replay_pass=report["replay"]["passed"],
    )
    if r["verified"]:
        cal = read(Path(cfg["scene"]) / "scene/calibration.json")
        r.update(measure(root, cal, report["online"], n))
    return r


def objective(op):
    if op is None:
        return None
    return {
        k: v
        for k, v in op.items()
        if k
        in (
            "object_name",
            "hold_seconds",
            "arm",
            "kind",
            "target",
            "source",
            "destination",
            "xy_base_m",
        )
    }


def summarize(batches, reference, count):
    check(
        batches and len({p.resolve() for p in batches}) == len(batches),
        "duplicate batch",
    )
    groups = []
    protocol = None
    reference = reference.resolve() if reference else None
    for path in batches:
        p = path.resolve()
        batch = read(p / "batch.json")
        check(
            all(batch[k] == v for k, v in read(p / "request.json").items()),
            "modified batch",
        )
        current = (
            batch["scene"],
            batch["release"],
            batch["limit"],
            objective(batch.get("operation")),
        )
        if protocol is None:
            protocol = current
        check(current == protocol, "mixed scene or budget")
        for index in batch["indices"]:
            folder = p / f"v{index:02d}"
            check(
                read(folder / "status.json")["variant"] == index,
                "wrong candidate folder",
            )
            if (folder / "run/session.json").exists():
                check(
                    read(folder / "run/session.json").get("operation")
                    == batch.get("operation"),
                    "operation changed",
                )
            groups.append(folder)
            if reference is None and (folder / "run/online.json").exists():
                reference = folder / "run"
    check(reference is not None, "no reference trajectory")
    cfg = read(reference / "session.json")
    check(
        (cfg["scene"], cfg["release"]) == protocol[:2], "reference differs from batch"
    )
    start = initial(reference)
    rows = [inspect(f, cfg, start) for f in groups]
    accepted = {}
    for row in rows:
        if row["verified"]:
            accepted.setdefault(row["variant"], row)
    selected, pairs = choose(accepted, count)
    for r in rows:
        r["selected"] = r["variant"] in selected and accepted[r["variant"]] is r
    totals = {
        k: sum(bool(r.get(k)) for r in rows)
        for k in (
            "planned",
            "executed",
            "online_pass",
            "reproduced",
            "replay_pass",
            "verified",
        )
    }
    totals.update(
        attempts=len(rows),
        requested=count,
        candidates=len({r["variant"] for r in rows}),
        complete=len(selected) == count,
        span_s=max(r["finished"] for r in rows) - min(r["started"] for r in rows),
        attempt_s=sum(r["wall_s"] for r in rows),
        selected=len(selected),
    )
    totals.update(
        planner_s=sum(r.get("planner_s", 0) for r in rows),
        solver_s=sum(r.get("solver_s", 0) for r in rows),
        verify_s=sum(r["seconds"].get("verify", 0) for r in rows),
        replay_s=sum(r["seconds"].get("replay", 0) for r in rows),
        per_selected_s=totals["attempt_s"] / len(selected) if selected else None,
    )
    result = {
        "reference": str(reference),
        "scene": cfg["scene"],
        "minimum": MINIMUM,
        "totals": totals,
        "trajectories": [str(Path(accepted[i]["folder"]) / "run") for i in selected],
        "selected": selected,
        "pairs": pairs,
        "attempts": rows,
    }
    if protocol[3] is not None:
        result["objective"] = protocol[3]
        if protocol[3]["kind"] == "pick":
            result["minimum"] = {k: v for k, v in MINIMUM.items() if k != "carry_mm"}
    return result


def compare(batches, reference, output, count):
    result = summarize(batches, reference, count)
    totals, selected = result["totals"], result["selected"]
    write(output, result, exclusive=True)
    print(totals, selected)
    if not totals["complete"]:
        raise ValueError("shortfall: keep these records and run additional variants")
