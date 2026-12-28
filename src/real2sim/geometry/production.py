"""Execute the collection physics checks without touching frozen inputs."""

import os
import subprocess
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, turn, wait, write
from real2sim.motion.session import worker


def settle(scene, d, gpu, log, update):
    # The initial static guard is evaluated by the same worker as for every pick.
    update("settle", d)
    write(
        d / "session.json",
        {"scene": str(scene), "gpus": [gpu], "mode": "recommission", "timeout": 120},
    )
    job = worker(d, scene, "physics", gpu)
    try:
        first = turn(d, 0)
        state = wait(first / "obs.json", d)
        write(
            first / "command.json",
            {"turn": 0, "step": state["step"], "finish": True},
            exclusive=True,
        )
        if job.wait(timeout=180):
            raise RuntimeError("settle failed")
    except BaseException:
        write(d / "abort.json", {"role": "settle"})
        job.wait(timeout=360)
        if not (d / "settle/states.npz").is_file():
            raise
    names = read(scene / "scene/bodies.json")[20:]
    with (
        np.load(d / "settle/states.npz") as z,
        np.load(scene / "scene/settle/raw.npz") as ref,
    ):
        if len(z["t"]) != 1501 or not all(np.isfinite(z[k]).all() for k in z):
            raise ValueError("bad states")
        delta = (
            np.max(np.abs(z["xpos"][-1, 20:] - ref["xpos"][-1, 20:]), axis=-1) * 1000
        )
        if read(scene / "build.json")["objects"]:
            for i, k in enumerate(names):
                adjusted = read(scene / "build.json")["objects"][k].get(
                    "reseat_mm", 0.0
                )
                if adjusted:
                    wanted = ref["xpos"][-1, i + 20].copy()
                    wanted[2] += adjusted * 0.001
                    delta[i] = np.abs(z["xpos"][-1, i + 20] - wanted).max() * 1000
        motion = (
            np.max(
                np.linalg.norm(z["xpos"][-126:, 20:] - z["xpos"][-1, 20:], axis=-1),
                axis=0,
            )
            * 1000
        )
        affected = {
            k: [float(x), float(y)]
            for k, x, y in zip(names, delta, motion, strict=True)
            if x > 2 or y > 1
        }
    if not affected and (
        job.returncode != 0 or not (d / "settle/check.json").is_file()
    ):
        if not any(
            o.get("reseat_mm") for o in read(scene / "build.json")["objects"].values()
        ):
            raise ValueError("unverified worker")
        return {"status": "needs_second_settle", "steps": 1500}
    return {
        "status": "drift" if affected else "settled",
        "affected": affected,
        "steps": 1500,
        "max_mm": float(delta.max()),
        "tail_mm": float(motion.max()),
    }


def process(phase, row, d, gpu, log, update):
    scene = Path(row["path"])
    if read(scene / "build.json")["id"] != row["scene"]:
        raise ValueError("wrong scene")
    if phase == "settle" and "previous" in row:
        native_job(log, "rest", scene, row["previous"], d / "rest")
        scene = d / "rest"
    if phase == "settle":
        return settle(scene, d, gpu, log, update)
    if phase == "rescan":
        native_job(log, "commission", scene, row["settle"], d)
        return read(d / "report.json")["summary"]
    if phase == "poses":
        if row.get("sweep"):
            native_job(log, "sweep", scene, row["settle"], d)
        else:
            native_job(
                log,
                "stock",
                scene,
                row["settle"],
                d,
                *(["expand"] if row.get("expand") else []),
            )
        return {
            "status": "screened",
            "counts": {k: len(v["ranked"]) for k, v in read(d / "poses.json").items()},
        }
    if phase == "probe":
        from .probe import run

        return run(row, d, gpu, update)
    if phase != "pick":
        raise ValueError("unsupported phase")
    return execute_checks(phase, row, scene, d, gpu, log, update)


def native_job(log, *args):
    subprocess.run(
        [
            os.environ["SIM_PY"],
            "-P",
            "-c",
            "from real2sim.geometry.launch import native;import sys;native(*sys.argv[1:])",
            *map(str, args),
        ],
        stdout=log,
        stderr=subprocess.STDOUT,
        timeout=600,
        check=True,
    )


def execute_checks(phase, row, scene, d, gpu, log, update):
    from real2sim.grasp.affordance import profile
    from real2sim.motion import expert
    from real2sim.motion.session import ISAAC
    from real2sim.tasks.acceptance import criteria

    from .contact_series import verify_repeat
    from .poses import path
    from .render import render_series
    from .replan import decision, equivalent
    from .review import measure_motion
    from .stock import base_object, matrix, project
    from .trial import rollout

    obj = row["object"]
    cal = read(scene / "scene/calibration.json")
    names = read(scene / "scene/bodies.json")
    ref = Path(row["poses"])
    origin = read(ref / "origin.json")
    if origin["path"] != str(scene) or origin["scene"] != row["scene"]:
        raise ValueError("stale grasp source")
    state = Path(origin["settle"])
    if read(state / "outcome.json")["status"] != "settled":
        raise ValueError("not settled")
    target = read(scene / "build.json")["objects"][obj]
    spec = read(ref / "poses.json")[obj]["ranked"][row["rank"]]
    req = spec["request"]
    g = req["grasp"]
    arm = req["arm"]
    with np.load(state / "settle/states.npz") as a:
        actual = project(spec, base_object(a, names, obj, cal), target["version"])
        rebuilt = path(scene, cal, a["qpos"][-1], arm, g)
        if not np.allclose(actual, matrix(g)) or not equivalent(req, rebuilt):
            raise ValueError("changed world or candidate")
    op = {
        "kind": "pick",
        "arm": arm,
        "target": obj,
        "hold_seconds": 0.5,
        "profile": profile(scene, obj),
    }
    cfg = {
        "scene": str(scene),
        "planner": "curobo",
        "task": "pick",
        "mode": "diagnostic",
        "policy": "curobo_ik_prm",
        "decision_source": "planned_macro",
        "operation": op,
        "settle_steps": 250,
        "hold_ticks": 25,
        "limit": 30,
        "timeout": 180,
        "gpus": [gpu],
        "hold_steps": 1250,
        "diagnostic_only": True,
        "replan": {"previous": str(state), "grasp": g},
    }
    cfg["criteria"] = criteria(cfg)
    trial = d / "run"
    update("plan", trial)
    write(trial / "session.json", cfg, exclusive=True)
    try:
        if "planned" in row:
            from .probe import reuse

            plan = reuse(trial, cal, req, row)
        else:
            plan = expert.solve_request(trial, cfg, cal, ISAAC, req)
    except (ValueError, subprocess.CalledProcessError) as exc:
        return {"status": "plan_failed", "error": str(exc), "object": obj, "arm": arm}

    def policy(i):
        move = decision(trial, plan, cfg, cal, i)
        write(
            turn(trial, i) / "decision.json",
            {"action": move, "stage": plan[i]["stage"]},
        )
        return move

    update("physics", trial)
    n = len(plan)
    rollout(cfg, trial, gpu, n, policy, False)
    actions = [decision(trial, plan, cfg, cal, i) for i in range(n)]
    if any(
        read(turn(trial, i) / "command.json")["action"] != a
        for i, a in enumerate(actions)
    ):
        raise ValueError("action mismatch")
    with (
        np.load(state / "settle/states.npz") as a,
        np.load(trial / "settle/states.npz") as b,
    ):
        if any(not np.array_equal(a[k], b[k]) for k in ("xpos", "xquat", "qpos")):
            raise ValueError("different initial states")
    update("contact", trial)
    native_job(log, "reaudit", trial, d / "audit")
    rec = read(d / "audit/assessment.json")["replanned"]
    stat = measure_motion(trial, rec, n)
    status = "passed"
    if not rec["geometry_and_task_pass"] or rec["stopped"]:
        status = "failed"
    elif stat["relative_mm"] > 5 or stat["relative_deg"] > 10:
        status = "motion_review"
    summary = dict(
        status=status,
        object=obj,
        arm=arm,
        steps=n,
        **stat,
        physical=rec["task"]["passed"],
        extended=rec["extended"]["passed"],
        peak=rec["windows"]["all"]["max_mm"],
        rate=rec["windows"]["postroll"]["contact_fraction"],
        stopped=rec["stopped"],
    )
    write(d / "score.json", summary)
    if status == "failed":
        return summary
    update("replay", d / "repeat")
    write(d / "repeat/session.json", cfg, exclusive=True)
    rollout(cfg, d / "repeat", gpu, n, actions.__getitem__, False)
    verify_repeat(trial, d / "repeat", n)
    write(d / "repeat/verified.json", {"independent": True, "steps": n}, exclusive=True)
    update("render", d / "views")
    write(d / "views/session.json", dict(cfg, mode="diagnostic_render"), exclusive=True)
    render_series(d / "views", cfg, scene, gpu, [("replanned", trial, n)])
    write(
        d / "pose.json",
        dict(
            version=target["version"],
            T_object_grasp=spec["T_object_grasp"],
            span_m=g["span_m"],
            reach_m=g["reach_m"],
            vertical=g["vertical"],
            arm=arm,
            scene=row["scene"],
            object=obj,
            **{
                k: g[k]
                for k in (
                    "rise_m",
                    "withdraw_m",
                    "max_step_m",
                    "entry_base_m",
                    "shelf_exit_m",
                )
                if k in g
            },
        ),
        exclusive=True,
    )
    return summary
