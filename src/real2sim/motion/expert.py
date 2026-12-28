"""Convert checked cuRobo joint paths to the same Base action contract as the Teacher."""

import os
import subprocess
import time
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from real2sim.robots.kinematics import forward
from real2sim.tasks.lounge.grasp import propose

from .controller import Solver, vector
from .io import read, write
from .protocol import AXES, PARTS, quantities


def request(scene, cal, variant=0, operation=None):
    if operation is not None:
        from real2sim.grasp.planning import plan

        return plan(scene, cal, operation, variant)
    with np.load(scene / "scene/settle/raw.npz") as data:
        return propose(
            read(scene / "scene_spec.json"),
            read(scene / "support.json")["panels"],
            cal,
            read(scene / "scene/bodies.json"),
            data["xpos"][-1],
            data["qpos"][-1],
            variant,
        )


# The positional quantities are metres here, and centimetres at the policy boundary.
def knots(tools, pos_tol=0.005, rot_tol=0.10, *, max_step=0.08, max_turn=1.6):
    """Longest valid prefix per leg. Parametrize the chord and arc independently."""
    pos = tools[:, :3, 3]
    rotations = Rotation.from_matrix(tools[:, :3, :3])
    start = 0
    out = []
    last = len(pos) - 1
    while start < last:
        best = start
        for end in range(start + 1, last + 1):
            x = pos[start : end + 1] - pos[start]
            chord = x[-1]
            length = np.linalg.norm(chord)
            rel = rotations[start : end + 1] * rotations[start].inv()
            angles = rel.magnitude()
            turn = angles[-1]
            if length > max_step or turn > max_turn:
                break
            frac = (
                np.clip(x @ chord / (length**2), 0, 1)
                if length > 1e-9
                else np.zeros(len(x))
            )
            if np.linalg.norm(x - frac[:, None] * chord, axis=1).max() > pos_tol:
                break
            u = np.minimum(angles / turn, 1) if turn > 1e-9 else np.zeros(len(x))
            interp = Rotation.from_rotvec(u[:, None] * rel[-1].as_rotvec())
            if (interp.inv() * rel).magnitude().max() > rot_tol:
                break
            if length >= 0.0012 or turn >= 0.015 or end == last:
                best = end
        if best == start:
            raise ValueError("path undersampled or no admissible macro")
        if (
            np.linalg.norm(pos[best] - pos[start]) >= 1e-9
            or (rotations[best] * rotations[start].inv()).magnitude() >= 1e-9
        ):
            out.append(best)
        start = best
    return out


def compact_delta(start, goal):
    """Pick the shorter of the two equivalent wrapped XYZ Euler differences."""
    r, p, y = goal
    choices = np.array([goal, (r + np.pi, np.pi - p, y + np.pi)])
    deltas = (choices - start + np.pi) % (2 * np.pi) - np.pi
    return deltas[np.argmin(np.linalg.norm(deltas, axis=1))]


def compile_plan(slot, req, cal):
    if (slot / "exit").read_text().strip() != "0" or read(slot / "complete.json")[
        "method"
    ] != "IK + PRM":
        raise ValueError("incomplete cuRobo solve")
    q = np.asarray(req["initial"])
    lo, hi = Solver(cal).limits
    arm = req["arm"]
    j = ("left", "right").index(arm)
    actions = []
    if req["opening_cm"] < 8.8 - 0.15:
        actions.append({"stage": "open", "width": 1})
    with np.load(slot / "joints.npz") as archive:
        if archive.files != [g["stage"] for g in req["goals"]]:
            raise ValueError("unexpected legs")
        for g in req["goals"]:
            stage = g["stage"]
            path = archive[stage]
            if (
                path.shape != (100, 6)
                or not np.isfinite(path).all()
                or np.any(path < lo)
                or np.any(path > hi)
                or np.abs(q - path[0]).max() > 0.0001
                or np.abs(np.diff(path, axis=0)).max() > 0.2
            ):
                raise ValueError("invalid cuRobo path " + stage)
            links, tools = forward(
                np.pad(path, ((0, 0), (8 * j, 10 - 8 * j))), cal["T_base_arm_mount"]
            )
            t = np.linalg.inv(cal["T_base_arm_mount"][j]) @ links[-1, j]
            r = (
                Rotation.from_matrix(t[:3, :3])
                * Rotation.from_quat(np.roll(g["wxyz"], -1)).inv()
            )
            if (
                np.linalg.norm(t[:3, 3] - g["position"]) > 0.002
                or r.magnitude() > 0.014
            ):
                raise ValueError("FK goal mismatch " + stage)
            # Preserve the exact task endpoint rather than the solver's residual.
            target = np.eye(4)
            target[:3, :3] = Rotation.from_quat(np.roll(g["wxyz"], -1)).as_matrix()
            target[:3, 3] = g["position"]
            target[:3, 3] += cal["tcp_m"] * target[:3, 0]
            tools[-1, j] = cal["T_base_arm_mount"][j] @ target
            spacing = req.get("grasp", {}).get("max_step_m", 0.08)
            if not 0.025 <= spacing <= 0.08:
                raise ValueError("unsupported macro spacing")
            for idx in knots(tools[:, j], max_step=spacing, max_turn=20 * spacing):
                actions.append(
                    {
                        "stage": stage,
                        "knot": idx,
                        "tcp": tools[idx, j].tolist(),
                        "width": 0,
                    }
                )
            if stage in ("pick", "place"):
                actions.append(
                    {"stage": stage + "_grip", "width": -1 if stage == "pick" else 1}
                )
            q = path[-1]
    return actions


def prepare(root, cfg, cal, isaac):
    req = request(Path(cfg["scene"]), cal, cfg.get("variant", 0), cfg.get("operation"))
    return solve_request(root, cfg, cal, isaac, req)


def solve_request(root, cfg, cal, isaac, req):
    work = root / "work"
    write(work / "planning.json", req)
    start = time.monotonic()
    subprocess.run(
        [
            "/bin/bash",
            str(isaac / "run.sh"),
            str(work),
            "plan",
            str(isaac / "curobo_worker.py"),
            str(work / "planning.json"),
        ],
        env=dict(os.environ, GPU=str(cfg["gpus"][0])),
        check=True,
    )
    plan = compile_plan(work / "plan", req, cal)
    write(work / "macros.json", plan)
    write(work / "planning_time.json", {"wall_s": time.monotonic() - start})
    print("PLANNED", len(plan), [a["stage"] for a in plan], flush=True)
    if len(plan) > cfg["limit"]:
        raise ValueError("insufficient macro budget")
    return plan


def validate(root, cfg, cal):
    work = root / "work"
    req = request(Path(cfg["scene"]), cal, cfg.get("variant", 0), cfg.get("operation"))
    if req != read(work / "planning.json"):
        raise ValueError("planning inputs changed")
    plan = compile_plan(work / "plan", req, cal)
    if plan != read(work / "macros.json") or len(plan) > cfg["limit"]:
        raise ValueError("changed expert waypoints")
    return plan


def command(plan, i, tool, cal, *, arm="left", opening_cm=None):
    a = {part: {k: 0 for k in keys} for part, keys in PARTS.items()}
    if i < len(plan):
        step = plan[i]
        if "tcp" in step:
            start = vector(tool, cal)
            goal = vector(np.asarray(step["tcp"]), cal)
            v = goal - start
            v[3:] = compact_delta(start[3:], goal[3:])
            a[arm + "_arm"] = {
                k: round(float(x), 1 if j < 3 else 2)
                for j, (k, x) in enumerate(zip(AXES, v))
            }
        width = step["width"]
        if width and opening_cm is not None:
            distance = 8.8 - opening_cm if width > 0 else opening_cm
            width *= round(float(distance), 1) if distance > 0.15 else 0
        a[arm + "_gripper"]["width"] = width
    return {"action": quantities(a)}


def measured_action(plan, i, snap, cal, cfg):
    arm = cfg.get("operation", {}).get("arm", "left")
    j = ("left", "right").index(arm)
    gap = max(0.0, float(snap["qpos"][0].reshape(2, 8)[j, 6:].sum()) * 100)
    result = command(plan, i, snap["T_base_eef"][0, j], cal, arm=arm, opening_cm=gap)
    if cfg.get("settle_steps") and not any(
        value for part in result["action"].values() for value in part.values()
    ):
        raise ValueError("zero pick command after quantization")
    return result
