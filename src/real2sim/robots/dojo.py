"""Native dual_x5 joint actions. One command per 40 ms, absolute radians + normalized opening."""

import numpy as np

SIDES = ("left", "right")
DT = 0.004
SUBSTEPS = 10
LIMITS = (-0.01, 0.044)
KEYS = tuple(f"{s}_{k}_joint_state" for s in SIDES for k in ("arm", "ee"))


def parse(action):
    if set(action) != set(KEYS):
        raise ValueError("Expected both arms and both grippers")
    result = []
    for k in KEYS:
        a = np.asarray(action[k])
        if (
            a.shape != ((1,) if "_ee_" in k else (6,))
            or a.dtype.kind not in "iuf"
            or not np.isfinite(a).all()
        ):
            raise ValueError("Invalid " + k)
        result.extend(a)
    return np.array(result, dtype=float).reshape(2, 7)


class Decoder:
    def __init__(self):
        self.last = None

    def expand(self, action, read):
        goal = parse(action)
        start = read()
        lo, hi = LIMITS
        grip = lo + (hi - lo) * np.clip(goal[:, 6], 0.0, 1.0)
        origin = start[:, 6].astype(float) if self.last is None else self.last
        for i in range(SUBSTEPS):
            alpha = min(1.0, (i + 1) / 9)
            arm = np.stack(
                [(1 - alpha) * q[:6] + alpha * t[:6] for q, t in zip(start, goal)]
            )
            wish = (1 - alpha) * origin + alpha * grip
            measured = read()[:, 6]
            self.last = np.clip(
                wish,
                measured.astype(float) - 0.2 * (hi - lo),
                measured.astype(float) + 0.2 * (hi - lo),
            )
            yield np.column_stack([arm, self.last, self.last]).astype("f")


def diagnostic(q, ik):
    """A joint response probe followed by a layout-specific approach, pinch, lift and reopen."""
    arm = int(ik["side"] == "right")
    at, above, _ = np.asarray(ik["q_rad"])
    home = np.asarray(q, dtype=float).reshape(2, 8)
    old = np.column_stack([home[:, :6], (home[:, 6] + 0.01) / 0.054])
    pre = old.copy()
    actions = []

    def move(stage, end, count):
        nonlocal old
        for j in range(1, count + 1):
            x = j / count
            row = old + (end - old) * (x * x * (3 - 2 * x))
            actions.append(
                dict(
                    stage=stage,
                    action={
                        k: v.tolist()
                        for k, v in zip(
                            KEYS, [row[0, :6], row[0, 6:], row[1, :6], row[1, 6:]]
                        )
                    },
                )
            )
        old = end.copy()

    m = pre.copy()
    m[:, 0] += 0.024
    move("joint_out", m, 1)
    move("joint_out", m, 12)
    move("joint_back", pre, 1)
    move("joint_back", pre, 12)
    m = pre.copy()
    m[:, :6] += np.array(
        [
            [0.06, -0.06, 0.04, 0.02, 0.055, 0.08],
            [-0.06, -0.06, 0.04, 0.02, -0.055, -0.08],
        ]
    )
    m[:, 6] = [0.15, 0.32]
    move("dual", m, 12)
    m = pre.copy()
    m[:, 6] = 1.0
    move("open", m, 12)
    m[arm, :6] = above
    move("approach", m, 36)
    m[arm, :6] = at
    move("descend", m, 19)
    m[arm, 6] = 0.0
    move("pinch", m, 10)
    m[arm, :6] = above
    move("lift", m, 19)
    m[arm, 6] = 1.0
    move("release", m, 10)
    move("hold", m, 12)
    return actions
