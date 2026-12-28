"""Run a diagnostic counterfactual. Preserve Base macro commands and real feedback."""

import os
from pathlib import Path

from real2sim.motion.io import read, turn, wait, write
from real2sim.motion.session import worker
from real2sim.tasks.acceptance import evaluate

from .batch import source_state


def output_dir(root, *inputs):
    root = root.resolve()
    if any(
        root.is_relative_to(p.resolve())
        for p in [
            *inputs,
            Path(os.environ["REAL2SIM_ASSETS"]),
            Path(os.environ["R2S_LIBRARY"]),
        ]
    ):
        raise ValueError("create a separate output outside the assets and inputs")
    root.mkdir(parents=True)
    return root


def evidence(pair):
    cfg = read(pair / "run/session.json")
    audit = read(pair / "replay/task_report.json")
    if (
        cfg.get("planner") != "curobo"
        or cfg["operation"]["kind"] != "pick"
        or not audit["reproduced"]
        or cfg["settle_steps"] != 250
    ):
        raise ValueError("need an independently reproduced expert pick")
    if not 1 <= audit["turns"] <= 50:
        raise ValueError("invalid macro count")
    actions = []
    for i in range(audit["turns"]):
        src = turn(pair / "run", i)
        cmd = read(src / "decision.json")["action"]
        if any(
            read(turn(pair / side, i) / "command.json")["action"] != cmd
            for side in ["run", "replay"]
        ):
            raise ValueError("source action mismatch")
        actions.append(cmd)
    return cfg, actions


def prepare(pair, revision, gpu):
    cfg, actions = evidence(pair)
    base = Path(cfg["scene"])
    meta = read(revision / "revision.json")
    op = cfg["operation"].copy()
    if (
        not meta["diagnostic_only"]
        or op["target"] != meta["target"]
        or Path(meta["source"]) != base
        or meta["source_files"] != source_state(base)
    ):
        raise ValueError("stale or mismatched revision")
    from real2sim.grasp.affordance import profile

    op["profile"] = profile(revision, op["target"])
    if len(op["profile"]["colliders"]) != meta["colliders"]:
        raise ValueError("changed profile")
    cfg.pop("release")
    cfg.update(
        scene=str(revision),
        mode="diagnostic",
        operation=op,
        source_pair=str(pair),
        gpus=[gpu],
        hold_steps=1250,
        diagnostic_only=True,
    )
    return cfg, actions


def execute(pair, revision, out, gpu):
    cfg, actions = prepare(pair.resolve(), revision.resolve(), gpu)
    out = output_dir(out, revision, pair)
    write(out / "session.json", cfg)
    return rollout(cfg, out, gpu, len(actions), actions.__getitem__, True)


def rollout(cfg, out, gpu, count, policy, same):
    job = worker(out, Path(cfg["scene"]), "physics", gpu)
    try:
        for i in range(count + 1):
            d = turn(out, i)
            obs = wait(d / "obs.json", out)
            cmd = {"turn": i, "step": obs["step"], "finish": i == count}
            if i < count:
                cmd["action"] = policy(i)
            write(d / "command.json", cmd, exclusive=True)
            if i < count:
                res = wait(d / "result.json", out)
                print(i, res["outcome"], res["end"], flush=True)
        if job.wait(timeout=210) != 0:
            raise RuntimeError("physics failed")
        short = evaluate(out, count, postroll_steps=250)
        extended = evaluate(out, count, postroll_steps=1250)
        result = {
            "physical": short,
            "extended": extended,
            "turns": count,
            "same_actions": same,
            "sft_eligible": False,
        }
        write(out / "physical.json", result)
        print(result)
    except BaseException as exc:
        write(out / "abort.json", {"error": str(exc)})
        raise
    finally:
        job.wait(timeout=450)
