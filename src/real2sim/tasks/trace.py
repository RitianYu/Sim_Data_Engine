"""Common X5 evidence loading, measurement tolerances and post-roll splicing."""

import json

import numpy as np

# Frozen before collection. Distances in metres, angles in radians, time in seconds.
LIMITS = {
    "hz": 250,
    "clearance": 0.010,
    "hold": 0.50,
    "settled_speed": 0.020,
    "home_pos": 0.030,
    "home_angle": 0.15,
    "carry_distance": 0.05,
    "min_pinch_steps": 5,
    "contact_fraction": 0.90,
    "allowed_dropouts": 3,
}


def read(p):
    return json.loads(p.read_text())


def load(root, count):
    arr = {key: [] for key in ("xpos", "xquat", "T_base_eef", "qpos", "t")}
    hits = []
    start = 1500
    for i in range(count):
        d = root / "turns" / f"{i:04d}"
        with np.load(d / "states.npz") as data:
            if abs(data["t"][0] - start / 250) > 1e-8:
                raise ValueError("noncontiguous segment")
            for k, v in arr.items():
                v.append(data[k][int(i > 0) :])
            start += len(data["t"]) - 1
        hits += read(d / "contacts.json")
    data = {k: np.concatenate(v) for k, v in arr.items()}
    if not np.allclose(
        data["t"], (np.arange(len(data["t"])) + 1500) / 250, rtol=0, atol=1e-9
    ):
        raise ValueError("incorrect time stamps")
    return data, hits


def runs(mask):
    changes = np.diff(np.r_[0, mask.astype(int), 0])
    return zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1))


def trace(root, count, postroll_steps=0):
    a, contacts = load(root, count)
    if postroll_steps:
        with np.load(root / "postroll/states.npz") as tail:
            expected = read(root / "session.json").get("hold_steps", postroll_steps)
            if (
                not (0 < postroll_steps <= expected)
                or len(tail["t"]) != expected + 1
                or not np.allclose(
                    tail["t"],
                    a["t"][-1] + np.arange(expected + 1) / 250,
                    atol=1e-9,
                    rtol=0,
                )
            ):
                raise ValueError("postroll clock")
            for k in a:
                if not np.array_equal(a[k][-1], tail[k][0]):
                    raise ValueError("postroll splice")
                a[k] = np.concatenate([a[k], tail[k][1 : postroll_steps + 1]])
            with np.load(root / "turns" / f"{count - 1:04d}" / "states.npz") as last:
                if not np.array_equal(last["ctrl"][-1], tail["ctrl"][0]):
                    raise ValueError("postroll control splice")
            if not np.all(tail["ctrl"] == tail["ctrl"][0]):
                raise ValueError("changed hold target")
        end = round(float(a["t"][-1]) * 250)
        contacts += [c for c in read(root / "postroll/contacts.json") if c[0] <= end]
    return a, contacts
