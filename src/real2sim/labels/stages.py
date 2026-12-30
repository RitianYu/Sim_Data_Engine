"""Measured feedback and signed motion facts for the two expert annotation steps."""

import json
import math

from scipy.spatial.transform import Rotation

from real2sim.motion.annotation import prefix
from real2sim.motion.protocol import AXES, SIDES, quantities, strict_loads

FIELDS = (
    "visual",
    "change",
    "feedback",
    "progress",
    "uncertainty",
    "subgoal",
    "constraints",
)


def feedback(before, now, past):
    values = {}
    for s in SIDES:
        arm = s + "_arm"
        grip = s + "_gripper"
        old, b, cmd = before[arm], now[arm], past[arm]
        ds = {k: round(b[k] - old[k], 3) for k in AXES[:3]}
        q0, q1 = [
            Rotation.from_euler("xyz", [pose[k] for k in AXES[3:]]) for pose in (old, b)
        ]
        values[s] = dict(
            measured_cm=ds,
            translation_error_cm=round(
                math.dist(list(ds.values()), [cmd[k] for k in AXES[:3]]), 3
            ),
            measured_rotation_rad=round((q1 * q0.inv()).magnitude(), 3),
            gap_cm=[before[grip]["width"], now[grip]["width"]],
            prior_gripper=grip_event(past[grip]["width"]),
        )
    return values


def grip_event(v):
    return "open" if v > 0 else "close" if v < 0 else "maintain gap"


def motion(cmd):
    result = {}
    for s in SIDES:
        arm = cmd[s + "_arm"]
        moves = []
        for k, pos, neg in (
            ("x", "forward", "backward"),
            ("y", "left", "right"),
            ("z", "up", "down"),
        ):
            if arm[k]:
                moves.append((abs(arm[k]), pos if arm[k] > 0 else neg))
        moves.sort(reverse=True)
        result[s] = dict(
            main=moves[0][1] if moves else "no translation",
            other=[
                ("small " if v < 0.25 * moves[0][0] else "") + d for v, d in moves[1:]
            ],
            rotate=[
                ("increase " if arm[k] > 0 else "decrease ") + k
                for k in AXES[3:]
                if abs(arm[k]) >= 0.08
            ],
            gripper=grip_event(cmd[s + "_gripper"]["width"]),
        )
    return result


LITERAL_ROTATION = "For wrist rotation, report the supplied increase or decrease of roll, pitch or yaw literally. Do not translate rotation into spatial direction. Keep translation and rotation distinct."


def observation_packet(root, i, instruction, *, task=None, dense=None):
    if dense is None:
        msgs = prefix(root, i, task=task)
    else:
        from .rendered import observation

        msgs = prefix(root, i, task=task, observe=lambda run, step: observation(run, step, dense))

    # The only observations used for tracking are already visible in the prefix.
    def state(m):
        value = m["content"]
        return quantities(
            json.JSONDecoder().raw_decode(
                value[0]["text"] if isinstance(value, list) else value
            )[0]
        )

    facts = None
    if i:
        past = quantities(strict_loads(msgs[-2]["content"].splitlines()[1]))
        facts = feedback(state(msgs[-3]), state(msgs[-1]), past)
    last = msgs[-1]["content"]
    msgs[0]["content"] += "\n" + instruction
    last.append(
        dict(
            type="text", text=json.dumps(dict(previous_feedback=facts), allow_nan=False)
        )
    )
    return msgs
