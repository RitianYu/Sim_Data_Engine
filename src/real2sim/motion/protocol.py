"""The policy boundary. No scene files, success flags or simulator objects here."""

import base64
import json
import math
import re
from io import BytesIO

from PIL import Image

SIDES = ("left", "right")
CAMERAS = ("head", "left_wrist", "right_wrist")
AXES = ("x", "y", "z", "roll", "pitch", "yaw")
PARTS = {s + "_arm": AXES for s in SIDES} | {s + "_gripper": ("width",) for s in SIDES}
NOTES = (
    "phase",
    "visual_evidence",
    "intent",
    "uncertainty",
    "expected_feedback",
    "decision_summary",
)
REMINDER = "The current camera frames follow. End your response with one json block containing the next action."
SYSTEM = """You control a fixed dual-arm X5 robot. Every turn starts with measured state in cm and radians, followed by RGB images. The shared frame starts midway between the mounts. +x is forward, +y left, +z up. Left arm operates on the +y side. Right arm operates on the -y side. Read the actual start orientation. Forward is roll -1.57, pitch 0, yaw 1.57. Adding 1.57 to roll from forward points down. When down, yaw 1.57 pinches along y and yaw 0 along x.
The fixed head looks forward and down. Up in the head image points farther forward, left toward +y. Wrist cameras look along the fingers. When pointing down at yaw 1.57, up in the wrist image is +x and left is +y. Reassess after rotation.
Return one next action. Write all parts and quantities as changes from measured state. Use 0 for unchanged. Gripper width is measured gap. Positive command opens fully, negative closes, zero holds. An action ends at its target or stops short if blocked. Recheck the next observation.
Before one final fenced json action block, give one JSON object with string fields phase, visual_evidence, intent, uncertainty (may be empty), expected_feedback and decision_summary. The summary briefly describes observable evidence and the next intent. Do not claim unseen facts or future outcomes.
"""
# Fixed tasks only. Do not interpolate the private scene creation prompt.
TASKS = {
    "apple_transfer": "Move the apple from the bowl with the pear to the empty bowl. Leave the pear in place and return both arms near their initial positions."
}


def strict_loads(s):
    def unique(pairs):
        obj = dict(pairs)
        if len(pairs) != len(obj):
            raise ValueError("duplicate key")
        return obj

    return json.loads(s, object_pairs_hook=unique)


def quantities(obj):
    if not isinstance(obj, dict) or set(obj) != set(PARTS):
        raise ValueError("expected both arms and both grippers")
    result = {}
    for part, names in PARTS.items():
        row = obj[part]
        if not isinstance(row, dict) or set(row) != set(names):
            raise ValueError("bad fields in " + part)
        result[part] = {}
        for k in names:
            v = row[k]
            if (
                type(v) not in (float, int)
                or not -1e308 < v < 1e308
                or not math.isfinite(v)
            ):
                raise ValueError("invalid scalar")
            result[part][k] = v
    return result


def decision(obj):
    if not isinstance(obj, dict) or set(obj) != {*NOTES, "action"}:
        raise ValueError("expected six annotations and one action")
    for k in NOTES:
        v = obj[k]
        if type(v) != str or len(v) > 800 or (not v.strip() and k != "uncertainty"):
            raise ValueError("invalid " + k)
        if re.search(
            r"query_depth|T_(?:base|world|link6)_|\b(?:GT|intrinsics?|extrinsics?|reward|ground.truth|object_pose|depth.map)\b|内参|外参|真值|深度图|/home/|"
            + chr(96) * 3
            + r"|<\|",
            v,
            re.I,
        ):
            raise ValueError("untrusted annotation")
    action = quantities(obj["action"])
    if any(abs(x) > 1e4 for side in SIDES for x in action[side + "_arm"].values()):
        raise ValueError("command outside numerical domain")
    return {k: obj[k] for k in NOTES} | {"action": action}


FENCE = chr(96) * 3


def action_text(action):
    return (
        FENCE
        + "json\n"
        + json.dumps(quantities(action), allow_nan=False)
        + "\n"
        + FENCE
    )


def parse_reply(text):
    """A single visible JSON note followed by the normal fenced action."""
    if text.count(FENCE) != 2 or not text.strip().endswith(FENCE):
        raise ValueError("expected one fenced action")
    note, block = text.strip()[:-3].split(FENCE + "json")
    fields = strict_loads(note)
    if not isinstance(fields, dict) or "action" in fields:
        raise ValueError("invalid note")
    return decision({**fields, "action": strict_loads(block)})


def image_block(raw):
    im = Image.open(BytesIO(raw))
    if im.size != (640, 480) or im.mode != "RGB" or im.format != "PNG":
        raise ValueError("invalid input frame")
    out = BytesIO()
    Image.frombytes("RGB", im.size, im.tobytes()).save(out, format="JPEG", quality=90)
    return dict(
        type="image_url",
        image_url=dict(
            url="data:image/jpeg;base64,"
            + base64.b64encode(out.getvalue()).decode("ascii")
        ),
    )


def retained(turn):
    cut = turn // 8 * 8
    return {0, *range(max(0, cut - 6), turn + 1)}


ANNOTATION = (
    SYSTEM.split("Return one next action.")[0]
    + """Previous assistant actions are Base increments. The width command opens for positive, closes for negative and holds for zero.
"""
)


def public_task(cfg, instruction=None):
    """Only permit the original task or its deterministic arm-neutral Pick wording."""
    original = task_text(cfg)
    if instruction is None or instruction == original:
        return original
    op = cfg.get("operation", {})
    if op.get("kind") == "pick" and op.get("object_name") and "hold_seconds" in op:
        public = {k: op[k] for k in ("target", "object_name", "kind", "hold_seconds")}
        if task_text({"operation": public}) == instruction:
            return instruction
    raise ValueError("public instruction does not match the verified operation")


def task_text(cfg):
    """Render public task semantics only. Neither region choices nor simulator poses pass through."""
    if "operation" not in cfg:
        return TASKS[cfg["task"]]
    import re

    op = cfg["operation"]

    def label(key):
        value = op[key]
        if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,63}", value):
            raise ValueError("unsafe object id")
        return value.replace("_", " ")

    target = op.get("object_name", label("target"))
    src = " from the " + label("source") if "source" in op else ""
    if op["kind"] == "pick":
        hand = " with the " + op["arm"] + " arm" if "arm" in op else ""
        if "hold_seconds" in op:
            return (
                f"Pick up the {target}{src}{hand} and hold it steady "
                f"in the air for {op['hold_seconds']:g} seconds."
            )
        return f"Pick up the {target}{src}{hand} and hold it clear of its support."
    if op["kind"] == "place_in":
        goal = "into the " + label("destination")
    elif op["kind"] == "place_on":
        x, y = op["xy_base_m"]
        goal = f"onto the table at the requested Base XY goal ({100 * x:g}, {100 * y:g}) cm"
    else:
        raise ValueError("unknown instruction")
    return f"Move the {target}{src} {goal}. Leave the other objects in place and return both arms near their initial positions."


def messages(
    task, observations, replies, *, hold_ticks=1, annotation=False, instruction=None
):
    if len(observations) != len(replies) + 1:
        raise ValueError("turn mismatch")
    out = [
        dict(
            role="system",
            content=(ANNOTATION if annotation else SYSTEM)
            + "\n## TASK\n\n"
            + (TASKS[task] if instruction is None else instruction),
        )
    ]
    if not 1 <= hold_ticks <= 100:
        raise ValueError("hold ticks")
    if hold_ticks != 1:
        out[0]["content"] += (
            f"\nAn entirely zero action holds position for at least {hold_ticks / 25:g} simulated seconds."
        )
    keep = retained(len(replies))
    for i, (state, images) in enumerate(observations):
        text = (
            json.dumps(quantities(state), allow_nan=False)
            + "\n\n"
            + ("Current observation." if annotation else REMINDER)
        )
        content = text
        if i in keep:
            content = [dict(type="text", text=text)]
            for camera, raw in zip(CAMERAS, images, strict=True):
                content.extend(
                    [dict(type="text", text=f"[{camera}]"), image_block(raw)]
                )
        out.append(dict(role="user", content=content))
        if i < len(replies):
            if annotation:
                out.append(
                    dict(role="assistant", content=action_text(replies[i]["action"]))
                )
                continue
            d = decision(replies[i])
            out.append(
                dict(
                    role="assistant",
                    reasoning_content=d["decision_summary"],
                    content=action_text(d["action"]),
                )
            )
    return out
