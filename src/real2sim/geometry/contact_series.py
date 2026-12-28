"""Independent physics replay equivalence, usable without OpenUSD."""

from pathlib import Path

import numpy as np

from real2sim.motion.io import read


def verify_repeat(folder, other, n):
    if folder.samefile(other):
        raise ValueError("an independent repeat directory is required")
    for key in ["session.json", "physical.json"]:
        a = read(folder / key)
        b = read(other / key)
        a.pop("gpus", None)
        b.pop("gpus", None)
        if a != b:
            raise ValueError("repeat changed " + key)
    for d in [
        Path("settle"),
        *(Path("turns") / f"{i:04d}" for i in range(n)),
        Path("postroll"),
    ]:
        if d.parent.name == "turns" and read(folder / d / "command.json") != read(
            other / d / "command.json"
        ):
            raise ValueError("command changed")
        if sorted(read(folder / d / "contacts.json")) != sorted(
            read(other / d / "contacts.json")
        ):
            raise ValueError("repeat contact mismatch")
        with (
            np.load(folder / d / "states.npz") as a,
            np.load(other / d / "states.npz") as b,
        ):
            if set(a.files) != set(b.files) or any(
                not np.array_equal(a[k], b[k]) for k in a.files
            ):
                raise ValueError("repeat measured state mismatch")
