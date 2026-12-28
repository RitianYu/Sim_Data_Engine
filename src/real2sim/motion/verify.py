"""Recompute the observation chain from raw measurements. Never certify task success here."""

import numpy as np

from real2sim.measure import measured_frames
from real2sim.robots.dojo import DT, SUBSTEPS, Decoder

from .controller import distance, state, target
from .io import read, turn
from .protocol import SIDES, messages, parse_reply
from .session import observation, probe_actions


def check(ok, label):
    if not ok:
        raise ValueError("verification failed: " + label)


def audit(root):
    from pathlib import Path

    from real2sim.harness.workflow import verify

    cfg = read(root / "session.json")
    scene = Path(cfg["scene"])
    verify(scene)
    check(read(scene / "release.json") == cfg["release"], "source changed")
    check(
        cfg["task"] == read(scene / "scene_spec.json")["task"]
        and cfg["mode"] in ("probe", "relay", "teacher", "expert"),
        "task or mode",
    )

    if "operation" in cfg:
        from real2sim.grasp.planning import operation

        check(
            cfg["mode"] == "expert"
            and cfg["operation"] == operation(scene, cfg["operation"]),
            "operation",
        )
    cal = read(scene / "scene/calibration.json")
    if cfg["mode"] in ("teacher", "expert"):
        from .planners import check_source

        check_source(cfg)
        check(
            read(scene / "scene_spec.json").get("input_mode") == "prompt",
            "motion prior unavailable",
        )
    else:
        check("planner" not in cfg, "unexpected planner")
    expert = cfg["mode"] == "expert"
    if expert:
        from .expert import measured_action, validate

        plan = validate(root, cfg, cal)
    names = read(scene / "scene/bodies.json")
    cursor = read(root / "cursor.json")
    count = cursor["turn"]
    check(
        cursor["status"] == "closed" and not (root / "abort.json").exists(),
        "not sealed",
    )
    for role in ("physics", "render"):
        slot = root / "work" / role
        check(
            (slot / "exit").read_text().strip() == "0"
            and read(slot / "complete.json") == dict(role=role, turns=count),
            "worker status",
        )
    check(0 <= count <= cfg["limit"] <= 50, "turn limit")
    if expert and cfg.get("operation", {}).get("kind") == "pick":
        check(
            cfg.get("settle_steps") == 250 and count == len(plan),
            "pick plan length/hold",
        )
    else:
        check("settle_steps" not in cfg, "unexpected settling phase")
    fixtures = list(probe_actions()) if cfg["mode"] == "probe" else []
    if fixtures:
        check(count == min(len(fixtures), cfg["limit"]), "probe length")
    check(len(list((root / "turns").iterdir())) == count + 1, "turn count")
    obs, answers = [], []
    step = 1500
    fk = cam = pos = angle = 0.0
    outcomes = []
    dec = Decoder()
    raw = dict(np.load(root / "settle/states.npz"))
    reference = dict(np.load(scene / "scene/settle/raw.npz"))
    check(
        len(raw["t"]) == step + 1
        and np.max(abs(raw["xpos"][-1, 20:] - reference["xpos"][-1, 20:])) <= 0.002,
        "settle",
    )
    for i in range(count + 1):
        d = turn(root, i)
        snap = dict(np.load(d / "snapshot.npz"))
        for k in snap:
            check(np.array_equal(snap[k][0], raw[k][-1]), f"continuity {i}/{k}")
        measured_frames(snap, cal, names)
        tools = snap["T_base_eef"][0]
        q = snap["qpos"][0].reshape(2, 8)
        current = read(d / "obs.json")
        frame = read(d / "frame.json")
        check(
            current == dict(state=state(tools, q, cal), step=step)
            and frame["step"] == step,
            "observation",
        )
        expected = snap["T_world_base"][0] @ snap["T_base_camera"][0] @ cal["T_cv_gl"]
        cam = max(cam, float(abs(expected - frame["cameras"]).max()))
        s = frame["settings"]
        check(
            cam < 1e-5
            and s["/rtx/rendermode"] == "PathTracing"
            and s["/rtx/pathtracing/spp"] == s["/rtx/pathtracing/totalSpp"] == 16
            and s["/rtx/pathtracing/maxBounces"] == 6,
            "camera or PT",
        )
        check(
            {f.name for f in d.glob("*.png")}
            == {"cam_head.png", "cam_left_wrist.png", "cam_right_wrist.png"},
            "frame set",
        )
        obs.append(observation(d))
        cmd = read(d / "command.json")
        check(
            cmd["turn"] == i and cmd["step"] == step and cmd["finish"] == (i == count),
            "command",
        )
        if expert:
            check(
                not any(
                    (d / name).exists()
                    for name in (
                        "submission.json",
                        "request.json",
                        "full_read.json",
                        "update_read.json",
                    )
                ),
                "mixed planner records",
            )
        if i == count:
            from .protocol import image_block

            for img in obs[-1][1]:
                image_block(img)
            check(
                not any(
                    (d / name).exists()
                    for name in [
                        "decision.json",
                        "result.json",
                        "states.npz",
                        "review.json",
                    ]
                )
                and "action" not in cmd,
                "unexpected terminal action",
            )
            if (d / "request.json").exists():
                check(
                    messages(
                        cfg["task"], obs, answers, hold_ticks=cfg.get("hold_ticks", 1)
                    )
                    == read(d / "request.json")
                    and read(d / "submission.json") == {"text": None},
                    "terminal acknowledgement",
                )
            break
        if not expert:
            check(
                messages(cfg["task"], obs, answers, hold_ticks=cfg.get("hold_ticks", 1))
                == read(d / "request.json"),
                "policy message",
            )
        if cfg["mode"] == "teacher":
            check(
                (d / "full_read.json").exists() or (d / "update_read.json").exists(),
                "no teacher observation",
            )
        reply = (
            measured_action(plan, i, snap, cal, cfg)
            if expert
            else parse_reply(read(d / "submission.json")["text"])
        )
        check(
            read(d / "decision.json") == reply and cmd["action"] == reply["action"],
            "decision",
        )
        answers.append(reply)
        if fixtures:
            check(fixtures[i] == cmd["action"], "fixture mismatch")
        r = read(d / "result.json")
        review = read(d / "review.json")
        check(
            review["expected"] == reply.get("expected_feedback")
            and review["actual"] == read(turn(root, i + 1) / "obs.json")["state"]
            and review["supervise"] is False,
            "feedback",
        )
        raw = dict(np.load(d / "states.npz"))
        check(all(np.isfinite(v).all() for v in raw.values()), "nonfinite")
        for k in ("t", "qpos", "ctrl", "xpos", "xquat"):
            check(np.array_equal(snap[k][0], raw[k][0]), k + " start")
        end = step + SUBSTEPS * len(r["controls"])
        check(
            1 <= len(r["controls"]) <= 100
            and r["start"] == step
            and r["end"] == end
            and np.allclose(
                raw["t"], np.arange(step, end + 1) * DT, atol=1e-10, rtol=0
            ),
            "clock",
        )
        if not any(v for part in cmd["action"].values() for v in part.values()):
            check(len(r["controls"]) >= cfg.get("hold_ticks", 1), "short hold")
        k = 0
        for move in r["controls"]:
            for u in dec.expand(move, lambda: raw["qpos"][k].reshape(2, 8)):
                k += 1
                check(
                    np.allclose(raw["ctrl"][k], u.ravel(), rtol=0, atol=2e-6), "drive"
                )
        for contact in read(d / "contacts.json"):
            check(step < contact[0] <= end, "contact timing")
        measured = dict(raw)
        _, _, _, err = measured_frames(measured, cal, names)
        fk = max(fk, err)
        for key in ("eef_base", "T_base_camera", "link6_base", "gripper_width"):
            check(np.allclose(raw[key], measured[key], rtol=0, atol=1e-8), key)
        for j, side in enumerate(SIDES):
            delta = list(reply["action"][side + "_arm"].values())
            goal = target(tools[j], delta, cal)
            check(np.allclose(goal, r["targets"][j], atol=1e-8), "target")
            e = distance(goal, raw["T_base_eef"][-1, j])
            check(np.allclose(e, r["errors_m_rad"][j]), "error")
            if any(delta) and r["outcome"] == "reached":
                check(e[0] <= 0.003 and e[1] <= 0.02, "arrival")
                pos = max(pos, float(e[0]))
                angle = max(angle, float(e[1]))
            width = reply["action"][side + "_gripper"]["width"]
            if width:
                key = side + "_ee_joint_state"
                check(
                    all(m[key] == [float(width > 0)] for m in r["controls"]),
                    "gripper sign",
                )
        check(
            r["outcome"] in ("reached", "stopped", "timeout")
            and review["outcome"] == r["outcome"],
            "feedback status",
        )
        outcomes.append(r["outcome"])
        step = end
    if fixtures:
        check(all(x == "reached" for x in outcomes[:11]), "ordinary probe failed")
        if count == 12:
            check(
                outcomes[-1] == "stopped" and r["ik_misses"][0] > 0, "expected IK stop"
            )
        if count >= 9:
            check(
                obs[7][0]["left_gripper"]["width"] < 0.5
                and obs[8][0]["right_gripper"]["width"] < 0.5
                and obs[9][0]["right_gripper"]["width"] > 8.0,
                "measured fingers",
            )
    return dict(
        mode=cfg["mode"],
        turns=count,
        frames=(count + 1) * 3,
        physical_steps=step - 1500,
        max_reached_mm=pos * 1000,
        max_reached_rad=angle,
        max_fk_error=fk,
        max_camera_error=cam,
        outcomes=outcomes,
        protocol_verified=True,
        task_verified=False,
        sft_eligible=False,
    )
