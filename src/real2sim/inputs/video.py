"""Private RGB demonstration intake. The clock is the decoded video PTS, never robot time."""

import re
import subprocess
from pathlib import Path

import imageio_ffmpeg as ff
import numpy as np

from real2sim.assets.factory import checksum
from real2sim.engine import read, status, write
from real2sim.schemas.scene import check

from .request import inspect_media


def ffmpeg(source, *args):
    return subprocess.run(
        [
            ff.get_ffmpeg_exe(),
            "-nostdin",
            "-hide_banner",
            "-xerror",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            *map(str, args),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=1800,
        check=True,
    ).stderr.decode(errors="replace")


def clock(path):
    meta = inspect_media("videos", path)
    log = ffmpeg(path, "-vf", "showinfo", "-fps_mode", "passthrough", "-f", "null", "-")
    stamps = np.array(
        [
            float(x)
            for x in re.findall(
                r"\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:([-\d.e+]+)", log
            )
        ]
    )
    check(
        len(stamps) > 1 and np.isfinite(stamps).all() and np.all(np.diff(stamps) > 0),
        "Expected multiple video frames with increasing PTS",
    )
    stamps -= stamps[0]
    return {**meta, "frames": len(stamps), "time_s": stamps.round(7).tolist()}


def sample(video, n, count):
    """Time-stratified sharp/moving references. Differences are not detections."""
    width, height = 192, 108
    stream = ff.read_frames(
        str(video),
        pix_fmt="gray",
        bits_per_pixel=8,
        input_params=["-protocol_whitelist", "file,pipe"],
        output_params=["-vf", f"scale={width}:{height}", "-fps_mode", "passthrough"],
    )
    next(stream)
    prev = None
    motion, sharpness = [], []
    try:
        for raw in stream:
            frame = (
                np.frombuffer(raw, dtype=np.uint8).reshape(height, width).astype(float)
            )
            delta = np.zeros_like(frame) if prev is None else abs(frame - prev)
            motion.append(float(np.maximum(0, delta - 8).mean()))
            sharpness.append(float((np.diff(frame, axis=1) ** 2).mean()))
            prev = frame
    finally:
        stream.close()
    check(len(motion) == n, "Decoder and timestamp counts disagree")
    selected = {0, n - 1}
    if n > 2:
        for block in np.array_split(np.arange(1, n - 1), min(n, count) - 2):
            score = np.asarray(motion)[block]
            sharp = np.asarray(sharpness)[block]
            weight = score / max(1e-6, score.max()) + sharp / max(1e-6, sharp.max())
            selected.add(int(block[weight.argmax()]))
    return sorted(selected), np.round(motion, 5).tolist()


def extract(source, photos, info, count, keyframes=()):
    """Collect real frames for either appearance studies or action references."""
    check(3 <= count <= 48, "Choose 3–48 references")
    indices, changes = sample(source, info["frames"], count)
    if keyframes:
        check(all(type(i) is int and 0 <= i < info["frames"] for i in keyframes),
              "Source keyframe out of range")
        indices = sorted(set(indices).union(keyframes))
        check(len(indices) <= 48, "At most 48 review frames")
    expr = "+".join(f"eq(n\\,{i})" for i in indices)
    ffmpeg(
        source,
        "-vf",
        "select=" + expr,
        "-fps_mode",
        "passthrough",
        "-start_number",
        0,
        photos / "%03d.png",
    )
    return indices, changes


def intake(source, out, *, demonstrator, annotations, prompt, artist, count, keyframes=()):
    from real2sim.harness import study

    study.fresh(out)
    check(3 <= count <= 48, "Choose 3–48 references")
    check(demonstrator in ("human", "robot"), "Unknown demonstrator")
    source = source.resolve(strict=True)
    files = [source, *(p.resolve(strict=True) for p in annotations)]
    check(
        len(set(files)) == len(files)
        and all(p.is_file() and p.stat().st_size for p in files),
        "Expected distinct, nonempty input files",
    )
    photos = out / "frames"
    photos.mkdir(parents=True)
    status(out, "decoding")
    evidence = {str(p): checksum(p) for p in files}
    info = clock(source)
    indices, changes = extract(source, photos, info, count, keyframes)
    request = {
        "prompt": prompt,
        "id": "video_demo",
        "artist": artist,
        "photos": [
            {
                "file": f"frames/{j:03d}.png",
                "source": f"{source.name} · frame {i}",
                "role": "context" if j == 0 else "detail",
                "license": "private reconstruction",
            }
            for j, i in enumerate(indices)
        ],
    }
    write(out / "video-study.json", request)
    study.prepare(out / "video-study.json", out / "author")
    spec = {
        "version": 1,
        "input_mode": "demonstration",
        "demonstrator": demonstrator,
        "video": str(source),
        "annotations": [str(p) for p in files[1:]],
        "prompt": prompt,
        "evidence": evidence,
        "clock": info,
        "keyframes": indices,
        "image_change": changes,
        "timing": "media_pts",
        "calibration": "unverified",
        "authoring": checksum(out / "author/study.json"),
    }
    write(out / "demo.json", spec)
    status(
        out,
        "demo_ready",
        frames=info["frames"],
        receipt=checksum(out / "demo.json"),
        task_verified=False,
    )
    return {
        "packet": str(out),
        "frames": info["frames"],
        "keyframes": indices,
        "next": "Read author/brief.md. Use agent render on this packet, then critique-form, review and verify.",
    }


def verify_packet(root):
    from real2sim.harness.study import confirm

    spec = read(root / "demo.json")
    check(
        read(root / "status.json").get("receipt") == checksum(root / "demo.json"),
        "Changed packet",
    )
    check(
        read(root / "status.json")["stage"] == "demo_ready"
        and spec["version"] == 1
        and spec["input_mode"] == "demonstration"
        and spec["demonstrator"] in ("human", "robot"),
        "Incomplete demonstration packet",
    )
    check(
        set(spec["evidence"]) == {spec["video"], *spec["annotations"]},
        "Wrong input set",
    )
    for name, expected in spec["evidence"].items():
        check(checksum(Path(name)) == expected, "Changed demonstration input: " + name)
    p = root / "author/study.json"
    check(checksum(p) == spec["authoring"], "Changed authoring evidence")
    confirm(read(p)["inputs"])
    check(spec["clock"] == clock(Path(spec["video"])), "Changed video clock")
    return spec
