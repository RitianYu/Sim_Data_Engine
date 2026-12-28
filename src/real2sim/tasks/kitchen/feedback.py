import numpy as np

CHECKPOINTS = (1750, 2300, 3200, 4000)


def gate(i, names, pose, initial, contacts):
    if i not in CHECKPOINTS:
        return None

    def contacting(one, two):
        pair = "|".join(sorted((one, two)))
        return pair in contacts and bool(np.all(contacts[pair][i - 24 : i + 1] > 0))

    fruit = pose[names.index("tomato_A"), :3]
    bowl = pose[names.index("bowl"), :3]
    pinch = all(contacting("right_link" + str(f), "tomato_A") for f in (7, 8))
    pushed = bowl[0] - initial[names.index("bowl"), 0] > 0.05
    over = np.linalg.norm(fruit[:2] - bowl[:2]) < 0.04
    checks = {
        1750: ("lift", pushed and pinch),
        2300: ("transport", pinch and fruit[2] > 0.89),
        3200: ("release", pinch and over and fruit[2] > bowl[2] + 0.075),
        4000: ("finish", not pinch and over and contacting("tomato_A", "bowl")),
    }
    action, allowed = checks[i]
    event = dict(
        step=i,
        next_action=action,
        allow=bool(allowed),
        both_fingers=bool(pinch),
        bowl_moved=bool(pushed),
        tomato_xyz=fruit.tolist(),
        bowl_xyz=bowl.tolist(),
    )
    return event
