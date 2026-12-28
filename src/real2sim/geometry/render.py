"""Re-render both measured trajectories against one unchanged visual stage."""

from pathlib import Path

import numpy as np

from real2sim.motion.io import read, save_arrays, turn, write
from real2sim.motion.session import worker

from .trial import output_dir, prepare


def cases(root, n):
    for i in range(n + 1):
        with np.load(turn(root, i) / "snapshot.npz") as a:
            yield f"step_{i}", dict(a)
    with np.load(root / "postroll/states.npz") as a:
        for tick in [125, 250, 1250]:
            yield (
                f"hold_{tick}",
                {
                    k: a[k][tick : tick + 1]
                    for k in ("t", "qpos", "ctrl", "xpos", "xquat")
                },
            )


def render(trial, out, gpu):
    trial = trial.resolve()
    cfg = read(trial / "session.json")
    pair = Path(cfg["source_pair"])
    rev = Path(cfg["scene"])
    checked, actions = prepare(pair, rev, cfg["gpus"][0])
    if checked != cfg or not (trial / "physical.json").is_file():
        raise ValueError("unverified trial")
    out = output_dir(out, trial, pair, rev)
    write(out / "session.json", dict(cfg, gpus=[gpu], mode="diagnostic_render"))
    sources = [pair / "replay", trial]
    for i, a in enumerate(actions):
        for root in sources:
            if read(turn(root, i) / "command.json")["action"] != a:
                raise ValueError("different action")
    n = len(actions)
    return render_series(
        out, cfg, rev, gpu, [("original", sources[0], n), ("revision", trial, n)]
    )


def replan_views(trial, out, gpu):
    from .replan import checked

    cfg, actions = checked(trial)
    rev = Path(cfg["scene"])
    out = output_dir(out, trial, rev, Path(cfg["replan"]["previous"]))
    write(out / "session.json", dict(cfg, gpus=[gpu], mode="diagnostic_render"))
    return render_series(out, cfg, rev, gpu, [("replanned", trial, len(actions))])


def render_series(out, cfg, rev, gpu, series):
    frames = []
    for variant, root, n in series:
        for index, data in cases(root, n):
            d = turn(out, len(frames))
            d.mkdir(parents=True)
            step = round(data["t"][0] * 250)
            save_arrays(d / "snapshot.npz", **data)
            write(d / "obs.json", {"step": step})
            frames.append(
                {"variant": variant, "index": index, "step": step, "source": str(root)}
            )
    for i in range(len(frames)):
        write(turn(out, i) / "command.json", {"finish": i == len(frames) - 1})
    write(out / "frames.json", frames)
    job = worker(out, rev, "render", gpu)
    if job.wait() != 0:
        raise RuntimeError("render failed")
    from PIL import Image

    for i, item in enumerate(frames):
        d = turn(out, i)
        frame = read(d / "frame.json")
        if frame["step"] != item["step"] or frame["camera_error"] > 1e-5:
            raise ValueError("frame mismatch")
        for camera in ["cam_head", "cam_left_wrist", "cam_right_wrist"]:
            with Image.open(d / (camera + ".png")) as img:
                if img.size != (640, 480):
                    raise ValueError("wrong image shape")
                img.verify()
    write(
        out / "checked.json",
        {"frames": len(frames), "images": 3 * len(frames), "spp": 16},
    )
    print("verified", len(frames), flush=True)
