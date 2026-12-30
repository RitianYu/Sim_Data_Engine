"""Export a single-clock, offline comparison without exposing private machine paths."""

import json
import shutil
import subprocess
from pathlib import Path

import imageio_ffmpeg as ff

from real2sim.engine import read, write
from real2sim.inputs.video import clock
from real2sim.schemas.scene import check

from . import study
from .demo_fit import check_clock, verified


def pair(source, render, target, original):
    """Keep the two panes in one decoded frame even when seeking or changing speed."""
    w, h = original["size_wh"]
    check(w % 2 == 0 and h % 2 == 0, "Expected even video dimensions")
    filters = (
        f"[0:v]setpts=PTS-STARTPTS,setsar=1[a];"
        f"[1:v]setpts=PTS-STARTPTS,scale={w}:{h}:flags=lanczos,setsar=1[b];"
        "[a][b]hstack=inputs=2:shortest=1[v]"
    )
    subprocess.run(
        [
            ff.get_ffmpeg_exe(),
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(source),
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(render),
            "-an",
            "-filter_complex",
            filters,
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-threads",
            "10",
            "-preset",
            "fast",
            "-crf",
            "16",
            "-g",
            "24",
            "-pix_fmt",
            "yuv420p",
            "-fps_mode",
            "passthrough",
            "-movflags",
            "+faststart",
            str(target),
        ],
        check=True,
        timeout=3600,
    )
    check_clock(dict(original, size_wh=[w * 2, h]), clock(target))


def export(fits, out, *, with_projects=False):
    study.fresh(out)
    check(fits and len(set(fits)) == len(fits), "Expected distinct reconstructions")
    out.mkdir(parents=True)
    cases = []
    for number, fit in enumerate(fits, 1):
        info = verified(fit)
        spec = read(Path(info["packet"]) / "demo.json")
        source = Path(spec["video"])
        take = Path(info["take"])
        dst = out / str(number)
        dst.mkdir()
        pair(source, take / "replica.mp4", dst / "pair.mp4", spec["clock"])
        shutil.copyfile(take / "novel.jpg", dst / "novel.jpg")
        tracks = read(take / "tracks.json")
        tracks.update(
            clock=spec["clock"],
            input_mode=spec["input_mode"],
            demonstrator=spec["demonstrator"],
            title=info["title"],
            metrics=info["metrics"],
            task_verified=False,
            annotations=len(spec["annotations"]),
        )
        write(dst / "tracks.json", tracks)
        # Include only fields needed by the viewer. No requests, original paths or labels files.
        record = {
            key: tracks[key]
            for key in (
                "title",
                "method",
                "limitations",
                "metrics",
                "annotations",
                "clock",
                "labels",
                "events",
                "demonstrator",
            )
        }
        record["points"] = {
            key: [
                [p["uv"], p["observed"], p["xyz"]]
                for row in tracks["frames"]
                for p in [row["points"][key]]
            ]
            for key in tracks["labels"]
        }
        record["has_project"] = with_projects
        if with_projects:
            shutil.copyfile(take / "scene.blend", dst / "scene.blend")
        cases.append(record)

    page = Path(__file__).with_name("demo_view.html").read_text()
    payload = json.dumps(
        cases, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )
    (out / "index.html").write_text(
        page.replace("__CASES__", payload.replace("<", r"\u003c"))
    )
    return {
        "page": str(out / "index.html"),
        "cases": len(cases),
        "task_verified": False,
    }
