"""Convert an official raw directory into deterministic, paired evidence bundles."""

import csv
import json
import os
import re
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

from real2sim import engine

from .capture import match
from .catalog import boxes


@contextmanager
def publish(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temp:
        target = Path(temp) / "pending.zip"
        with ZipFile(target, "w", allowZip64=True) as result:
            yield result
        with ZipFile(target) as check:
            if check.testzip():
                raise ValueError("Bundle CRC check failed")
        os.link(target, path)


def directory(raw, fold, i):
    if fold not in ("Training", "Validation") or not re.fullmatch(r"\d{8}", i):
        raise ValueError("Bad ARKit split or video ID")
    return raw / fold / i


def catalog(raw, output):
    metadata = raw / "metadata.csv"
    count = 0
    with publish(output / "catalog.zip") as archive:
        archive.write(metadata, "metadata.csv", compress_type=ZIP_DEFLATED)
        with metadata.open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                i = row["video_id"]
                if row["is_in_threedod"] != "True" or row["is_in_upsampling"] != "True":
                    continue
                path = directory(raw, row["fold"], i) / (i + "_3dod_annotation.json")
                if not path.is_file():
                    continue
                if not boxes(engine.read(path)):
                    continue
                archive.write(path, path.name, compress_type=ZIP_DEFLATED)
                count += 1
        if count == 0:
            raise ValueError("No usable annotated captures under split/video_id")
    return count


def frames(folder, video, kind, stack):
    fmt = "pincam" if kind == "wide_intrinsics" else "png"
    pattern = re.compile(video + r"_\d+\.\d+\." + fmt)
    if (folder / kind).is_dir():
        return {
            p.stem: p.read_bytes
            for p in (folder / kind).glob(video + "_*")
            if pattern.fullmatch(p.name)
        }
    z = stack.enter_context(ZipFile(folder / (kind + ".zip")))
    result = {}
    for name in z.namelist():
        p = Path(name)
        if not pattern.fullmatch(p.name) or p.parent.as_posix() not in (kind, "."):
            continue
        if p.stem in result:
            raise ValueError("Duplicate timestamp")
        result[p.stem] = lambda name=name: z.read(name)
    return result


def viewpoints(track, keys, zones, count):
    """Cover worktops first, then reward separated camera centres and viewing directions."""
    if (
        track.ndim != 2
        or track.shape[1] != 7
        or not np.isfinite(track).all()
        or np.any(np.diff(track[:, 0]) <= 0)
    ):
        raise ValueError("Invalid trajectory")
    observations = []
    for key in sorted(keys, key=lambda k: float(k.split("_")[-1])):
        t = float(key.split("_")[-1])
        pair = match(track, t)
        if pair is not None:
            observations.append((key, t, pair[0]))
    if len(observations) < 3 or count < 3:
        raise ValueError("No aligned triplets for this scan")
    times = np.array([r[1] for r in observations])
    poses = np.stack([r[2] for r in observations])
    eye = poses[:, :3, 3]
    axis = poses[:, :3, 2]
    centers = np.asarray([z["center_m"] for z in zones], float)
    if (
        not len(centers)
        or centers.shape != (len(zones), 3)
        or not np.isfinite(centers).all()
    ):
        raise ValueError("Need metric work surfaces")
    delta = centers[None, :, :] - eye[:, None, :]
    distance = np.linalg.norm(delta, axis=-1)
    alignment = np.einsum("nki,ni->nk", delta, axis) / np.maximum(distance, 0.001)
    score = alignment - 0.08 * abs(distance - 1.30)
    selected = []
    novelty = np.ones(len(eye))
    for j in range(min(count, len(eye))):
        target = score[:, j] if j < min(3, len(zones)) else score.max(axis=1)
        objective = novelty + (0.35 if j % 3 else 0.08) * target
        objective[selected] = -np.inf
        k = int(np.argmax(objective))
        selected.append(k)
        separation = (
            0.55 * np.linalg.norm(eye - eye[k], axis=1)
            + np.linalg.norm(axis - axis[k], axis=1)
            + 0.008 * abs(times - times[k])
        )
        novelty = np.minimum(novelty, separation)
    return [observations[k][0] for k in sorted(selected)]


def pack(raw, selection, video, output, count):
    if count < 3:
        raise ValueError("At least three frames needed")
    row = next(
        (r for r in engine.read(selection)["scenes"] if r["video_id"] == video), None
    )
    if row is None:
        raise ValueError("Video not selected")
    folder = directory(raw, row["fold"], video)
    with (raw / "metadata.csv").open(encoding="utf-8-sig") as f:
        r = next((r for r in csv.DictReader(f) if r["video_id"] == video), None)
        if not r or r["fold"] != row["fold"] or r["visit_id"] != row["visit_id"]:
            raise ValueError("Video, visit or split mismatch")
    track = np.loadtxt(folder / "lowres_wide.traj")
    with ExitStack() as stack:
        images = frames(folder, video, "wide", stack)
        depths = frames(folder, video, "highres_depth", stack)
        intrinsics = frames(folder, video, "wide_intrinsics", stack)
        names = viewpoints(
            track,
            images.keys() & depths.keys() & intrinsics.keys(),
            row["zones"],
            count,
        )
        with publish(output / (video + ".zip")) as z:
            for name in (
                "lowres_wide.traj",
                video + "_3dod_annotation.json",
            ):
                z.write(folder / name, name)
            for key in names:
                z.writestr(f"wide/{key}.png", images[key]())
                z.writestr(f"highres_depth/{key}.png", depths[key]())
                z.writestr(f"wide_intrinsics/{key}.pincam", intrinsics[key]())
            z.writestr(
                "source.json",
                json.dumps(
                    {
                        "video_id": video,
                        "visit_id": row["visit_id"],
                        "url": folder.resolve().as_uri(),
                        "selection": names,
                        "selection_strategy": "coverage_and_support_interpolated",
                    }
                ),
            )
    return len(names)
