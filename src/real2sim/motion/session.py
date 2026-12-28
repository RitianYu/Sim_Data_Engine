"""Drive a turn exchange without giving the teacher filesystem or simulator access."""

import json
import os
import subprocess
import time
from pathlib import Path
from uuid import uuid4

from .io import read, turn, wait, write
from .protocol import CAMERAS, PARTS, TASKS, action_text, messages, parse_reply

ISAAC = Path(__file__).resolve().parents[1] / "backends" / "isaac"


def observation(d):
    return read(d / "obs.json")["state"], [
        (d / f"cam_{name}.png").read_bytes() for name in CAMERAS
    ]


def probe_actions():
    """Deterministic interface fixtures. Never use as training decisions."""
    for changes in [
        {},
        {"left_gripper": {"width": 1}, "right_gripper": {"width": 8}},
        {"left_arm": {"x": 2}},
        {"right_arm": {"y": 2}},
        {"left_arm": {"yaw": 0.12}, "right_arm": {"yaw": -0.12}},
        {"left_arm": {"yaw": -0.12}, "right_arm": {"yaw": 0.12}},
        {"left_gripper": {"width": -1}},
        {"left_gripper": {"width": 1}, "right_gripper": {"width": -6}},
        {"right_gripper": {"width": 1}},
        {"left_arm": {"x": -2, "z": 1.5}, "right_arm": {"y": -2, "z": 1.5}},
        {"left_arm": {"z": -1.5}, "right_arm": {"z": -1.5}},
        {"left_arm": {"z": 90}},
    ]:
        move = {
            p: {k: changes.get(p, {}).get(k, 0) for k in keys}
            for p, keys in PARTS.items()
        }
        yield move


def probe_reply(i, move):
    changes = [
        p + " " + k + " " + str(v) for p, a in move.items() for k, v in a.items() if v
    ]
    intent = "; ".join(changes) or "hold"
    notes = dict(
        phase="protocol_probe",
        visual_evidence="Scripted fixture. No visual judgment.",
        intent=intent,
        uncertainty="Execution unverified.",
        expected_feedback="Read the next measured state.",
        decision_summary="Test " + str(i) + ": " + intent,
    )
    return json.dumps(notes) + "\n" + action_text(move)


def submit(root, i, text, *, teacher=False):
    """Trusted transport. Retries are read-only, conflicts fail closed."""
    if (
        not teacher
        and (root / "session.json").exists()
        and read(root / "session.json")["mode"] == "teacher"
    ):
        raise ValueError("use the teacher bridge")
    d = turn(root, i)
    p = d / "submission.json"
    if p.exists():
        if read(p)["text"] != text:
            raise ValueError("conflicting submission")
        return "already_received"
    if (root / "abort.json").exists() or read(root / "cursor.json") != dict(
        turn=i, status="waiting"
    ):
        raise ValueError("not waiting at this turn")
    if text is not None:
        try:
            parse_reply(text)
        except (ValueError, TypeError, OverflowError) as exc:
            write(
                d / ("rejected-" + uuid4().hex + ".json"),
                dict(text=text, reason=str(exc)),
            )
            raise ValueError("invalid teacher output") from exc
    try:
        write(p, dict(text=text), exclusive=True)
    except FileExistsError:
        if read(p)["text"] != text:
            raise ValueError("conflicting concurrent submission")
        return "already_received"
    return "received"


def observe(root):
    cursor = read(root / "cursor.json")
    if cursor["status"] != "waiting" or (root / "abort.json").exists():
        raise ValueError("no open turn")
    i = cursor["turn"]
    return dict(turn=i, messages=read(turn(root, i) / "request.json"))


def loop(root, cfg, plan=None):
    expert = plan is not None
    if expert:
        import numpy as np

        from real2sim.measure import measured_frames

        from .expert import measured_action

        scene = Path(cfg["scene"])
        cal = read(scene / "scene/calibration.json")
        names = read(scene / "scene/bodies.json")
    history, answers = [], []
    probe = list(probe_actions()) if cfg["mode"] == "probe" else None
    for i in range(cfg["limit"] + 1):
        d = turn(root, i)
        frame = wait(d / "frame.json", root)
        obs = read(d / "obs.json")
        if obs["step"] != frame["step"]:
            raise ValueError("frame timing mismatch")
        history.append(observation(d))
        final = i == cfg["limit"] or (probe is not None and i == len(probe))
        if i:
            prev = turn(root, i - 1)
            r = read(prev / "result.json")
            write(
                prev / "review.json",
                dict(
                    expected=answers[-1].get("expected_feedback"),
                    actual=obs["state"],
                    outcome=r["outcome"],
                    review="fixture" if probe else "pending",
                    supervise=False,
                ),
            )
        print("OBSERVED", i, obs["step"], round(frame["seconds"], 2), flush=True)
        if i and cfg["mode"] in ("teacher", "expert"):
            from real2sim.tasks.acceptance import evaluate

            result = evaluate(root, i)
            write(d / "internal.json", result)
            final = final or result["passed"]
        if expert and cfg.get("settle_steps"):
            final = i == len(plan)
        if not final and not expert:
            request = messages(
                cfg["task"], history, answers, hold_ticks=cfg.get("hold_ticks", 1)
            )
            write(d / "request.json", request)
            write(root / "cursor.json", dict(turn=i, status="waiting"))
            if probe is not None:
                text = probe_reply(i, probe[i])
                if i == 0:
                    time.sleep(1)
                    if observe(root) != dict(turn=i, messages=request):
                        raise ValueError("observation not repeatable")
                submit(root, i, text)
                if submit(root, i, text) != "already_received":
                    raise ValueError("duplicate command")
            raw = wait(d / "submission.json", root, cfg["timeout"])["text"]
            final = raw is None
        write(
            root / "cursor.json",
            dict(turn=i, status="finishing" if final else "executing"),
        )
        cmd = dict(turn=i, step=obs["step"], finish=final)
        if not final:
            if expert:
                snap = dict(np.load(d / "snapshot.npz"))
                measured_frames(snap, cal, names)
                answer = measured_action(plan, i, snap, cal, cfg)
            else:
                answer = parse_reply(raw)
            write(d / "decision.json", answer, exclusive=True)
            answers.append(answer)
            cmd["action"] = answer["action"]
        write(d / "command.json", cmd, exclusive=True)
        if final:
            return i
        r = wait(d / "result.json", root)
        print("APPLIED", i, r["outcome"], r["end"], r["errors_m_rad"], flush=True)


def worker(root, scene, role, gpu):
    env = os.environ.copy()
    env["GPU"] = str(gpu)
    cache = scene / "work/audit/kit/cache/nv_shadercache"
    if cache.is_dir():
        env["ARX_SHADER_CACHE"] = str(cache)
    return subprocess.Popen(
        [
            "/bin/bash",
            str(ISAAC / "run.sh"),
            str(root / "work"),
            role,
            str(ISAAC / "motion_worker.py"),
            str(root),
            role,
        ],
        env=env,
    )


def run(
    scene,
    root,
    gpus,
    probe,
    limit,
    timeout,
    teacher_port=None,
    hold_ticks=None,
    planner=None,
    variant=0,
    operation_file=None,
):
    from real2sim.harness.workflow import verify

    from .planners import select
    from .teacher import relay
    from .verify import audit

    source = select(planner, probe, teacher_port)
    if variant:
        from real2sim.grasp.paths import recipe

        if planner != "curobo":
            raise ValueError("variant requires cuRobo")
        source.update(variant=variant, recipe=recipe(variant))
    mode = source["mode"]
    planning = "planner" in source
    if hold_ticks is None:
        hold_ticks = 25 if planner else 1

    if not 1 <= hold_ticks <= 100 or (hold_ticks != 1 and not planning):
        raise ValueError("hold ticks require planner mode and 1 to 100 control ticks")
    scene = scene.resolve()
    root = root.resolve()
    verify(scene)
    spec = read(scene / "scene_spec.json")
    if planning and spec.get("input_mode") != "prompt":
        raise ValueError("demonstration motion priors are not implemented")
    if operation_file is not None:
        from real2sim.grasp.planning import operation

        if planner != "curobo":
            raise ValueError("operation file requires cuRobo")
        source["operation"] = operation(scene, read(operation_file))
        if source["operation"]["kind"] == "pick":
            source["settle_steps"] = 250
    task = spec["task"]
    cal = read(scene / "scene" / "calibration.json")
    if (task not in TASKS and "operation" not in source) or not read(
        scene / "support.json"
    )["rig"]["locked"]:
        raise ValueError("requires an accepted supported fixed stand task")
    if cal["camera_order"] != ["cam_" + k for k in CAMERAS] or cal["physics_hz"] != 250:
        raise ValueError("unexpected native sensor or physics protocol")
    if not 1 <= limit <= 50 or timeout <= 0 or min(gpus) < 0:
        raise ValueError("invalid budget or GPU")
    root.mkdir(parents=True)
    cfg = dict(
        scene=str(scene),
        task=task,
        **source,
        limit=limit,
        timeout=timeout,
        gpus=gpus,
        release=read(scene / "release.json"),
    )
    if planning:
        from real2sim.tasks.acceptance import criteria

        cfg.update(
            hold_ticks=hold_ticks,
            criteria=criteria(cfg),
        )
    write(root / "session.json", cfg)
    jobs = []
    try:
        plan = None
        if mode == "expert":
            from .expert import prepare

            plan = prepare(root, cfg, cal, ISAAC)
        for role, gpu in zip(("physics", "render"), gpus, strict=True):
            jobs.append(worker(root, scene, role, gpu))
        with relay(root, teacher_port):
            count = loop(root, cfg, plan)
        if any(job.wait(timeout=150) for job in jobs):
            raise RuntimeError("worker exit")
        write(root / "cursor.json", dict(turn=count, status="closed"))
        report = audit(root)
        if planning:
            from real2sim.tasks.acceptance import evaluate

            score = evaluate(root, count, postroll_steps=cfg.get("settle_steps", 0))
            if cfg.get("settle_steps"):
                write(turn(root, count) / "internal.json", score)
            write(root / "online.json", score)
        write(root / "diagnostic.json", report)
        print(json.dumps(report), flush=True)
    except BaseException as exc:
        write(root / "abort.json", dict(error=repr(exc)))
        raise
    finally:
        for job in jobs:
            job.wait(timeout=420)
