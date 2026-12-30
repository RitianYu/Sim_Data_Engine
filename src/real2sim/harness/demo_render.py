"""Render a frozen, animated Blender master on the source presentation clock."""

import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import imageio_ffmpeg as ff
from PIL import Image

from real2sim import engine
from real2sim.assets.factory import checksum
from real2sim.inputs.video import clock, verify_packet
from real2sim.schemas.scene import check

from . import study, visual
from .demo_fit import check_clock, residuals


def master_plan(packet, master, *, preview=False):
    if not preview:
        visual.verify(master)
    spec = study.validate(master)
    check(not spec["draft"]
          and spec.get("demo") == checksum(packet / "demo.json")
          and spec["packet"] == checksum(packet / "author/study.json"),
          "Expected an animated master for this demonstration")
    plan = engine.read(master / "plan.json")
    required = {f"source_{i:06d}" for i in engine.read(packet / "demo.json")["keyframes"]}
    check(plan.get("animated") and plan["samples"] == 288 and plan["width"] == 2160
          and required == {f["key"] for f in plan["frames"] if f["role"] != "novel"},
          "Incomplete keyframe or capture evidence")
    for path in ("room.blend", "design.json", "plan.json"):
        check(str((master / path).resolve()) in spec["files"], "Unbound master data")
    return plan


def encode(files, source, out):
    """Avoid inventing a uniform rate for a variable-frame-rate recording."""
    times = source["time_s"]
    check(len(files) == len(times), "Incomplete frame set")
    lines = ["ffconcat version 1.0"]
    for n, path in enumerate(files):
        # Paths generated below contain only shard numbers and known literals.
        name = path.relative_to(out).as_posix()
        lines.extend(["file " + name, "option framerate 90000"])
        if n + 1 < len(files):
            usec = round(times[n + 1] * 1e6) - round(times[n] * 1e6)
            lines.append(f"duration {usec}us")
    listing = out / "frames.ffconcat"
    listing.write_text("\n".join(lines) + "\n")
    movie = out / "replica.mp4"
    subprocess.run(
        [ff.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-xerror",
         "-protocol_whitelist", "file,pipe", "-safe", "0", "-f", "concat",
         "-i", str(listing), "-an", "-c:v", "libx264", "-threads", "8",
         "-preset", "fast", "-crf", "13", "-pix_fmt", "yuv420p", "-g", "24",
         "-fps_mode", "passthrough", "-bsf:v",
         f"setts=duration={round((times[-1] - times[-2]) * 90000)}",
         "-bf", "0", "-enc_time_base", "1:90000",
         "-video_track_timescale", "90000", "-movflags", "+faststart", str(movie)],
        check=True, timeout=3600,
    )
    return check_clock(source, clock(movie))


def render(packet, master, tracks, out, gpus, *, preview=False):
    study.fresh(out)
    check(gpus and len(gpus) == len(set(gpus)) and min(gpus) >= 0, "Choose distinct GPUs")
    spec = verify_packet(packet)
    plan = master_plan(packet, master, preview=preview)
    source = spec["clock"]
    data = engine.read(tracks)
    check(data["video_sha256"] == spec["evidence"][spec["video"]], "Wrong track source")
    residuals(data, source)
    out.mkdir(parents=True)
    shutil.copyfile(master / "room.blend", out / "scene.blend")
    shutil.copyfile(tracks, out / "tracks.json")
    wide = next(i for i, f in enumerate(plan["frames"]) if f["key"] == "novel_wide")
    with Image.open(master / "work" / f"{wide}.png") as image:
        image.convert("RGB").save(out / "novel.jpg", quality=96, subsampling=0)
    backend = engine.BASE / "backends/blender"
    n = source["frames"]
    w, h = source["size_wh"]
    check(w % 2 == h % 2 == 0, "An even source raster is required for YUV420")
    gpus = gpus[:n]
    engine.status(out, "rendering", gpus=gpus, frames=n, preview=preview)

    def worker(job):
        slot, gpu = job
        shard = out / str(slot)
        (shard / "work").mkdir(parents=True)
        views = [dict(key=f"source_{i:06d}", role="reference", frame=i)
                 for i in range(slot, n, len(gpus))]
        engine.write(shard / "plan.json", dict(plan, movie=True, width=w, frames=views))
        engine.blender(shard, "cycles", "--disable-autoexec", "--python",
                       backend / "room_render.py", "--", out / "scene.blend", shard, gpu=gpu)
        with (shard / "work/camera.log").open("x") as log:
            subprocess.run(["/bin/bash", backend / "room_sensor.sh", "--demo", shard],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        return [shard / "work" / f"{j}.png" for j in range(len(views))]

    try:
        result = [None] * n
        with ThreadPoolExecutor(max_workers=len(gpus)) as pool:
            for slot, files in enumerate(pool.map(worker, enumerate(gpus))):
                result[slot::len(gpus)] = files
        delta = encode(result, source, out)
        check(checksum(out / "scene.blend") == checksum(master / "room.blend"),
              "Master changed during render")
        master_plan(packet, master, preview=preview)
        receipt = dict(standard=study.STANDARD, preview=preview,
                       packet=checksum(packet / "demo.json"), master=visual.receipt(master),
                       samples=plan["samples"], sensor="vtt.calibrated",
                       outputs=study.snapshot(out / name for name in
                           ("scene.blend", "novel.jpg", "tracks.json", "replica.mp4")))
        engine.write(out / "render.json", receipt)
        engine.status(out, "render_complete", frames=n, preview=preview,
                      receipt=checksum(out / "render.json"), task_verified=False)
        return {"frames": n, "preview": preview, "clock_error_s": delta}
    except Exception as exc:
        engine.status(out, "failed", error=str(exc))
        raise
