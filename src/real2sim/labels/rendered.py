"""Bind expert annotations, review and export to the same measured RGB frames."""

from pathlib import Path

from real2sim.motion.io import read, turn
from real2sim.motion.protocol import CAMERAS
from real2sim.motion.verify import check

from .dense import check_dense, sha


def selected(folder):
    """Infer the episode only for selected variants of a new integrated order."""
    order = folder.parent.parent
    if folder.parent.name != "batch" or not (order / "trajectory.json").is_file():
        return None
    if not read(order / "trajectory.json").get("renderer"):
        return None
    from real2sim.harness.trajectory import verify

    release = verify(order)
    i = release["trajectories"].index(str(folder / "run"))
    return order / "rgb" / f"episode-{i:04d}"


def bind(idx, folder, turns):
    if folder is not None:
        folder = folder.resolve(strict=True)
        check_dense(folder, Path(idx["source"]) / "run", turns)
        idx.update(dense=str(folder), dense_manifest=sha(folder / "frames.json"))
    return folder


def bound(idx):
    if "dense" not in idx:
        check("dense_manifest" not in idx, "incomplete render binding")
        return None
    folder = Path(idx["dense"])
    check(
        idx["mode"] == "expert"
        and sha(folder / "frames.json") == idx["dense_manifest"],
        "changed expert RGB binding",
    )
    return folder


def check_export(idx, folder, root, n):
    expected = bound(idx)
    if expected is None:
        check(
            read(folder / "frames.json").get("renderer", "isaac") == "isaac",
            "Blender export requires expert labels prepared on these frames",
        )
    else:
        check(expected == folder.resolve(strict=True), "unexpected export frames")
    return check_dense(folder, root, n)


def decision_rgb(root, i, dense):
    """Only the current observation clock determines the public image directory."""
    original = turn(root, i)
    if dense is None:
        return original
    step = read(original / "obs.json")["step"]
    frame, remainder = divmod(step - 1500, 10)
    check(frame >= 0 and not remainder, "decision off RGB clock")
    path = dense / "rgb" / f"{frame:04d}"
    check(read(path / "frame.json")["step"] == step, "decision RGB timestamp")
    return path


def observation(root, i, dense):
    # prefix() requests only observations available at this decision.
    state = read(turn(root, i) / "obs.json")["state"]
    rgb = decision_rgb(root, i, dense)
    return state, [(rgb / f"cam_{c}.png").read_bytes() for c in CAMERAS]
