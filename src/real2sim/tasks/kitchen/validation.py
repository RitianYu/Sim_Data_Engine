import numpy as np

from .feedback import CHECKPOINTS

CONTACTS = ["left_bowl", "right_pad0_tomato_A", "right_pad1_tomato_A", "tomato_A_bowl"]


def evaluate(T, names, a, contacts, events):
    L = len(T)
    if [e["step"] for e in events] != list(CHECKPOINTS) or not all(
        e["allow"] for e in events
    ):
        raise ValueError("Missing or rejected feedback checkpoints")
    target = T[:, names.index("tomato_A")]
    fruit = target[:, :3, 3]
    bowl = T[:, names.index("bowl")]
    residual = (np.linalg.inv(bowl) @ target)[:, :3, 3]
    xy = np.linalg.norm(residual[:, :2], axis=1)
    drift = np.linalg.norm(
        T[:, names.index("tomato_B"), :3, 3] - T[0, names.index("tomato_B"), :3, 3],
        axis=1,
    )

    def contact(x, y):
        return contacts.get("|".join(sorted((x, y))), np.zeros(L)) > 0

    c1 = contact("right_link7", "tomato_A")
    c2 = contact("right_link8", "tomato_A")
    push = contact("left_link8", "bowl") | contact("left_link7", "bowl")
    in_bowl = contact("tomato_A", "bowl")
    a["contact"] = np.stack([push, c1, c2, in_bowl], axis=-1)

    def duration(sel):
        ix = np.flatnonzero(sel)
        return [ix[0] / 500, ix[-1] / 500, len(ix) / 500] if len(ix) else None

    lift = fruit[:, 2] - fruit[0, 2]
    tail = slice(-250, None)
    speed = np.linalg.norm(np.diff(fruit[tail], axis=0), axis=1) * 500
    move = np.linalg.norm(bowl[-1, :2, 3] - bowl[0, :2, 3])
    ok = bool(
        push.any()
        and move > 0.05
        and lift.max() > 0.10
        and (c1 & c2 & (lift > 0.08)).sum() > 150
        and not (c1 | c2)[tail].any()
        and in_bowl[tail].mean() > 0.9
        and xy[tail].max() < 0.055
        and residual[tail, 2].min() > 0.030
        and residual[tail, 2].max() < 0.075
        and speed.max() < 0.02
        and drift.max() < 0.005
    )
    report = dict(
        task_pass=ok,
        tomato_lift_m=lift.max(),
        bowl_shift_m=move,
        bowl_final_xy_m=bowl[-1, :2, 3].tolist(),
        offset_m=xy[-1],
        final_bowl_local_z_m=residual[-1, 2],
        tail_peak_speed_m_s=speed.max(),
        other_tomato_drift_m=drift.max(),
        push_s=duration(push),
        bilateral_s=duration(c1 & c2),
        bowl_contact_s=duration(in_bowl),
        contacts={k: duration(v > 0) for k, v in contacts.items()},
    )
    return report
