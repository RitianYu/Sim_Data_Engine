"""Two input intents. Media, calibrated annotations and synthetic references are separate."""

import hashlib
import io
import json
import re
import subprocess
from pathlib import Path

INPUT_MODES = ("prompt", "demonstration")


def inspect_media(kind, path):
    if kind == "images":
        from PIL import Image

        with Image.open(path) as im:
            im.load()
            return dict(size_wh=list(im.size), format=im.format)
    import imageio_ffmpeg as ff

    # Read exactly one local video frame and close all pipes, including very short clips.
    from PIL import Image

    result = subprocess.run(
        [
            ff.get_ffmpeg_exe(),
            "-nostdin",
            "-hide_banner",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-frames:v",
            "1",
            "-c:v",
            "png",
            "-f",
            "image2pipe",
            "pipe:1",
        ],
        capture_output=True,
        timeout=30,
    )
    if result.returncode or not result.stdout:
        raise ValueError(f"Cannot decode video {path}")
    header = result.stderr.decode(errors="replace").split("Stream mapping:")[0]
    line = next((s for s in header.splitlines() if "Video: " in s), "")
    rate = re.search(r"([0-9.]+) fps", line)
    codec = re.search(r"Video: ([^ ,]+)", line)
    with Image.open(io.BytesIO(result.stdout)) as frame:
        frame.load()
        return dict(
            size_wh=list(frame.size),
            fps=float(rate[1]) if rate else None,
            codec=codec[1] if codec else None,
        )


def load_request(path):
    path = Path(path).resolve(strict=True)
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict) or raw.get("version") != 2:
        raise ValueError("Expected a version 2 JSON request")
    if raw.get("mode") in ("adapt", "batch"):
        from real2sim.scenes.variants import validate_request

        return validate_request(raw)
    extra = set(raw) - {
        "version",
        "mode",
        "input_mode",
        "asset_source",
        "usd_assets",
        "reference_generation",
        "prompt",
        "task",
        "images",
        "videos",
        "annotations",
        "scene_evidence",
        "demonstrator",
        "motion_reference",
    }
    if extra:
        raise ValueError(f"Unknown request fields: {sorted(extra)}")
    for key in ("mode", "input_mode", "task"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            raise ValueError(f"Missing {key}")
    intent = raw["input_mode"]
    if intent not in INPUT_MODES:
        raise ValueError(f"Unknown input mode {intent}")
    if raw["mode"] != "create":
        raise ValueError("Unknown production mode")
    source = raw.setdefault("asset_source", "procedural")
    if source == "hybrid" and raw["task"] == "apple_transfer":
        picks = raw.get("usd_assets")
        if (
            not isinstance(picks, dict)
            or not picks
            or not all(
                isinstance(s, str) and s.isidentifier()
                for s in [*picks, *picks.values()]
            )
        ):
            raise ValueError("Expected asset IDs mapped to library IDs")
    elif source != "procedural":
        raise NotImplementedError("Unsupported asset provider for this task")
    elif "usd_assets" in raw:
        raise ValueError("USD replacements require hybrid")

    def file(name, base=path.parent):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Expected nonempty local file path")
        p = (base / name).resolve(strict=True)
        if not p.is_file() or not p.stat().st_size:
            raise ValueError(f"Empty or invalid file {p}")
        return str(p)

    raw["media_info"] = {}
    for kind in ("images", "videos"):
        paths = raw.get(kind, [])
        if not isinstance(paths, list):
            raise ValueError(f"{kind} must be a list")
        raw[kind] = [file(p) for p in paths]
        raw["media_info"][kind] = [inspect_media(kind, p) for p in raw[kind]]
    media = raw["images"] + raw["videos"]
    if not isinstance(raw.setdefault("prompt", ""), str) or not (
        raw["prompt"].strip() or media
    ):
        raise ValueError("Supply text or scene media")

    refs = raw.setdefault("reference_generation", {"enabled": False})
    if not isinstance(refs, dict) or type(refs.get("enabled")) is not bool:
        raise ValueError("Expected an explicit reference_generation.enabled boolean")
    if refs["enabled"]:
        if intent != "prompt":
            raise ValueError("Synthetic references belong to prompt input")
        raise NotImplementedError(
            "Generate reference images externally and supply the resulting files as images, or disable generation"
        )
    if set(refs) != {"enabled"}:
        raise ValueError("Unexpected options for disabled reference generation")

    if intent == "prompt":
        if {"annotations", "demonstrator", "motion_reference"} & set(raw):
            raise ValueError("Motion annotations require demonstration input")
    else:
        if not raw["videos"] or raw.get("demonstrator") not in ("human", "robot"):
            raise ValueError("Demonstration requires video and a human or robot source")
        labels = raw.get("annotations", {})
        if not isinstance(labels, dict):
            raise ValueError("annotations must map labels to file paths")
        raw["annotations"] = {label: file(name) for label, name in labels.items()}
        motion = raw.get("motion_reference")
        if motion is not None:
            if not isinstance(motion, dict) or set(motion) != {
                "source",
                "path",
                "frame",
                "point",
            }:
                raise ValueError(
                    "Motion reference requires source, path, frame and point"
                )
            motion["path"] = file(motion["path"])
            with open(motion["path"], "rb") as f:
                motion["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
            motion["source"] = file(motion["source"])
            if motion["source"] not in raw["videos"]:
                raise ValueError("Motion must be aligned to a supplied video")
        # RGB is sufficient evidence for authoring. Only registered motion
        # may drive the recipe's TCP prior (checked by inputs.motion.guidance).
        if not all(isinstance(label, str) and label.strip() for label in labels):
            raise ValueError("Expected nonempty annotation names")
    if "scene_evidence" in raw:
        sidecar = Path(file(raw["scene_evidence"]))
        evidence = json.loads(sidecar.read_text())
        if (
            not isinstance(evidence, dict)
            or file(evidence.get("source"), sidecar.parent) not in media
        ):
            raise ValueError("Scene evidence must refer to a supplied media file")
        raw["scene_evidence"] = dict(file=str(sidecar), values=evidence)
    return dict(**raw, request_file=str(path))
