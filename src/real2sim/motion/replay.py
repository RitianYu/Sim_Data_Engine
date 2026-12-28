"""Independent high-level action replay, no images or privileged resets."""

import time
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.measure import measured_frames
from real2sim.tasks.acceptance import criteria, evaluate

from .io import read, turn, wait, write
from .session import worker
from .verify import audit, check

TOL = dict(
    body_m=0.001, body_rad=0.005, tcp_m=0.001, tcp_rad=0.005, joint=0.001, drive=0.001
)


def validated_source(root):
    diagnostic = audit(root)
    cfg = read(root / "session.json")
    n = diagnostic["turns"]
    check(
        n > 0
        and cfg["criteria"] == criteria(cfg)
        and diagnostic["mode"] in ("teacher", "expert"),
        "planner source",
    )
    check(diagnostic == read(root / "diagnostic.json"), "diagnostic changed")
    online = evaluate(root, n, postroll_steps=cfg.get("settle_steps", 0))
    check(
        online == read(root / "online.json") == read(turn(root, n) / "internal.json"),
        "online score",
    )
    check(
        online["passed"] or n == cfg["limit"] or cfg.get("settle_steps"), "incomplete"
    )
    return cfg, n, online


def replay_config(cfg, root, gpu):
    return {
        **cfg,
        "mode": "replay",
        "hold_steps": 1250,
        "source": str(root),
        "gpus": [gpu],
        "tolerances": TOL,
    }


def errors(a, b):
    def diff(key):
        return float(abs(a[key] - b[key]).max())

    def distance(x, y):
        return float(np.linalg.norm(x - y, axis=-1).max())

    def body(d):
        return Rotation.from_quat(d["xquat"].reshape(-1, 4))

    def tcp(d):
        return Rotation.from_matrix(d["T_base_eef"][..., :3, :3].reshape(-1, 3, 3))

    def angle(r):
        return float((r(a).inv() * r(b)).magnitude().max())

    return dict(
        joint=diff("qpos"),
        drive=diff("ctrl"),
        body_m=distance(a["xpos"], b["xpos"]),
        body_rad=angle(body),
        tcp_m=distance(a["T_base_eef"][..., :3, 3], b["T_base_eef"][..., :3, 3]),
        tcp_rad=angle(tcp),
    )


def compare(root, out, source):
    cfg, n, online = source
    config = read(out / "session.json")
    check(
        config == replay_config(cfg, root, config["gpus"][0]),
        "wrong source or tolerances",
    )
    slot = out / "work/physics"
    check(
        not (out / "abort.json").exists()
        and (slot / "exit").read_text().strip() == "0"
        and read(slot / "complete.json") == dict(role="physics", turns=n)
        and len(list((out / "turns").iterdir())) == n + 1,
        "replay not closed",
    )
    s = Path(cfg["scene"]) / "scene"
    cal, names = read(s / "calibration.json"), read(s / "bodies.json")
    peak = {k: 0.0 for k in TOL}
    checks = dict(clock=True, contacts=True, controller=True)
    prev = None
    for i in range(-1, n + 1):
        a, b = [turn(r, i) if i >= 0 else r / "settle" for r in (root, out)]
        if i >= 0:
            with np.load(b / "snapshot.npz") as snap:
                check(
                    all(np.array_equal(snap[k][0], prev[k][-1]) for k in snap),
                    "replay continuity",
                )
            cmd = read(b / "command.json")
            expected = dict(
                turn=i, step=round(float(prev["t"][-1]) * 250), finish=i == n
            )
            if i < n:
                expected["action"] = read(a / "decision.json")["action"]
            check(cmd == expected, "replay action")
            if i == n:
                break
            checks["controller"] &= (
                read(a / "result.json")["outcome"] == read(b / "result.json")["outcome"]
            )
        with np.load(a / "states.npz") as data, np.load(b / "states.npz") as other:
            x, y = dict(data), dict(other)
        check(all(np.isfinite(v).all() for v in y.values()), "replay nonfinite")
        if prev is not None:
            check(
                all(
                    np.array_equal(y[k][0], prev[k][-1])
                    for k in ("xpos", "xquat", "qpos", "ctrl", "t")
                ),
                "replay splice",
            )
        prev = y
        measured = dict(y)
        measured_frames(measured, cal, names)
        check(
            np.allclose(measured["T_base_eef"], y["T_base_eef"], rtol=0, atol=1e-8),
            "replay FK",
        )

        def contacts(d):
            return sorted(
                (step, *sorted((u, v)))
                for step, u, v, hits in read(d / "contacts.json")
                if hits > 0
            )

        checks["contacts"] &= contacts(a) == contacts(b)
        if not np.array_equal(x["t"], y["t"]):
            checks["clock"] = False
            continue
        for k, v in errors(x, y).items():
            peak[k] = max(peak[k], v)
    settle = cfg.get("settle_steps", 0)
    if settle:
        # The reset replay records a longer diagnostic. Compare the same timed prefix.
        pa, pb = root / "postroll", out / "postroll"
        with np.load(pa / "states.npz") as x, np.load(pb / "states.npz") as y:
            tail = {k: y[k][: settle + 1] for k in y.files}
            checks["clock"] &= np.array_equal(x["t"], tail["t"])
            for k, v in errors(x, tail).items():
                peak[k] = max(peak[k], v)
            last = round(float(x["t"][-1]) * 250)
            checks["contacts"] &= contacts(pa) == [
                v for v in contacts(pb) if v[0] <= last
            ]
    again = evaluate(out, n, postroll_steps=settle)
    extra = evaluate(out, n, postroll_steps=config["hold_steps"])
    checks.update(
        events=online["steps"] == again["steps"],
        gates=online["gates"] == again["gates"],
        tolerances=checks["clock"] and all(peak[k] <= tol for k, tol in TOL.items()),
    )
    same = all(checks.values())
    return dict(
        turns=n,
        checks=checks,
        max_error=peak if checks["clock"] else None,
        online=online,
        replay=again,
        postroll_diagnostic=extra,
        reproduced=same,
        task_verified=same and online["passed"] and again["passed"],
        sft_eligible=False,
    )


def verify(root, out):
    report = compare(root, out, validated_source(root))
    check(read(out / "task_report.json") == report, "stale replay report")
    return report


def run(root, out, gpu):
    check(gpu >= 0, "GPU")
    source = validated_source(root)
    cfg, n, _ = source
    out.mkdir(parents=True)
    write(out / "session.json", replay_config(cfg, root, gpu))
    start = time.monotonic()
    job = worker(out, Path(cfg["scene"]), "physics", gpu)
    try:
        for i in range(n + 1):
            d = turn(out, i)
            obs = wait(d / "obs.json", out)
            cmd = dict(turn=i, step=obs["step"], finish=i == n)
            if i < n:
                cmd["action"] = read(turn(root, i) / "decision.json")["action"]
            write(d / "command.json", cmd, exclusive=True)
            if i < n:
                result = wait(d / "result.json", out)
                print("REPLAY", i, result["outcome"], result["end"], flush=True)
        check(job.wait(timeout=150) == 0, "replay worker")
        write(out / "timing.json", dict(worker_wall_seconds=time.monotonic() - start))
        report = compare(root, out, source)
        write(out / "task_report.json", report, exclusive=True)
        return report
    except BaseException as exc:
        write(out / "abort.json", dict(error=repr(exc)))
        raise
    finally:
        job.wait(timeout=420)
