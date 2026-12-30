"""Offline RGB is a child of a verified order, never an alternative to physical replay."""

from pathlib import Path

from real2sim import engine
from real2sim.labels.dense import RENDERERS, check_dense, collect, sha
from real2sim.motion.io import read, write
from real2sim.motion.verify import check

from . import trajectory


def render(order, out, gpus, renderer="blender"):
    check(
        engine.OUTPUT in out.parents and renderer in RENDERERS,
        "render output and backend",
    )
    release = trajectory.verify(order, physics_only=True)
    out.mkdir(parents=True)
    engine.status(out, "rendering", renderer=renderer)
    try:
        records = []
        for i, run in enumerate(release["trajectories"]):
            folder = out / f"episode-{i:04d}"
            records.append(collect(Path(run).parent, folder, gpus, renderer=renderer))
        result = dict(order=str(order), renderer=renderer, episodes=records)
        write(out / "render.json", result, exclusive=True)
        engine.status(out, "rendered", renderer=renderer, episodes=len(records))
        return result
    except Exception as error:
        engine.status(out, "error", renderer=renderer, reason=str(error))
        raise


def verify(out, *, order=None, release=None):
    meta = read(out / "render.json")
    source = Path(meta["order"])
    check(order is None or order == source, "wrong parent order")
    if release is None:
        release = trajectory.verify(source, physics_only=True)
    else:
        check(release["renderer"] == meta["renderer"], "unexpected RGB backend")
    status = read(out / "status.json")
    check(
        status["stage"] == "rendered"
        and status["renderer"] == meta["renderer"] in RENDERERS
        and status["episodes"] == len(meta["episodes"]) == len(release["trajectories"]),
        "incomplete render",
    )
    for i, (path, receipt) in enumerate(
        zip(release["trajectories"], meta["episodes"], strict=True)
    ):
        root = Path(path)
        folder = out / f"episode-{i:04d}"
        manifest = folder / "frames.json"
        check(
            sha(manifest) == receipt["manifest"]
            and receipt["renderer"] == meta["renderer"] == read(manifest)["renderer"]
            and receipt["source"] == str(root.parent),
            "render provenance",
        )
        check(
            check_dense(folder, root, read(root / "cursor.json")["turn"])
            == receipt["frames"],
            "incomplete frames",
        )
    return meta


def videos(source, out):
    """Derived H.264 previews never replace independent lossless RGB evidence."""
    from real2sim.dataset import preview_streams

    check(engine.OUTPUT in out.parents, "use a new exp_output directory")
    result = verify(source)
    out.mkdir(parents=True)
    for i, record in enumerate(result["episodes"]):
        label = f"episode-{i:04d}"

        def images(camera, index, base=source / label / "rgb"):
            return base / index / f"{camera}.png"

        preview_streams(out / label, record["frames"], images, True)
    write(out / "source.json", result, exclusive=True)
    return {
        "videos": str(out),
        "episodes": len(result["episodes"]),
        "renderer": result["renderer"],
    }
