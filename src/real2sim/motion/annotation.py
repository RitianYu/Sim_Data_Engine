"""Trusted prefix builder. Give annotators only the returned messages in a fresh context."""

from .io import read, turn
from .protocol import messages, task_text
from .session import observation


def prefix(root, index):
    cfg = read(root / "session.json")
    cursor = read(root / "cursor.json")
    if (
        cfg.get("mode") != "expert"
        or cfg.get("planner") != "curobo"
        or cursor["status"] != "closed"
        or (root / "abort.json").exists()
    ):
        raise ValueError("expected a sealed expert run")
    if not 0 <= index < cursor["turn"]:
        raise ValueError("not a decision turn")
    # Do not open decision[index], even to extract phase, or consult verification.
    past = [
        dict(action=read(turn(root, i) / "decision.json")["action"])
        for i in range(index)
    ]
    seen = [observation(turn(root, i)) for i in range(index + 1)]
    return messages(
        cfg["task"],
        seen,
        past,
        hold_ticks=cfg["hold_ticks"],
        annotation=True,
        instruction=task_text(cfg),
    )
