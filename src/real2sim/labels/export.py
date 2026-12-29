"""Export reviewed frozen records and verify exact Qwen label spans in a separate environment."""

import base64
import json
import os
import re
import subprocess
from pathlib import Path

import numpy as np

from real2sim.motion.io import read, turn, write
from real2sim.motion.protocol import (
    CAMERAS,
    REMINDER,
    SYSTEM,
    action_text,
    image_block,
    retained,
    task_text,
)
from real2sim.motion.replay import verify
from real2sim.motion.verify import check

from .author import STYLES, frozen, index, verify_inputs
from .dense import sha, trace
from .review import checked, checked_episode

PROFILES = {"think": ("think",), "fast": ("fast",), "paired": ("think", "fast")}

STYLE_OPTIONS = ("detailed", "compact", "both")


def dialogues(style, profile):
    """A style applies only to Think. Each trajectory has at most one Fast record."""
    check(style in STYLE_OPTIONS and profile in PROFILES, "profile and styles")
    lengths = ("detailed", "compact") if style == "both" else (style,)
    return tuple(
        (mode, length)
        for mode in PROFILES[profile]
        for length in (lengths if mode == "think" else (None,))
    )


def require_eligible(labels, variants):
    if index(labels)["mode"] != "expert":
        return
    verdict = checked_episode(labels)
    for mode, length in variants:
        name = length if mode == "think" else "fast"
        check(
            verdict["passed"][name],
            f"incomplete conditioned episode: {name}, rejected turns {verdict['gaps'].get(name, [])}",
        )


def origin(out):
    idx, pairs = frozen(out)
    rows = checked(out)
    root = Path(idx["source"]) / "run"
    cfg = read(root / "session.json")
    if "instruction" in idx:
        from real2sim.motion.protocol import public_task
        cfg = dict(cfg, public_instruction=public_task(cfg, idx["instruction"]))
    if "episode_id" in idx:
        cfg = dict(cfg, bound_episode_id=idx["episode_id"])
    return root, cfg, rows, pairs


def check_dense(folder, root, n):
    data = read(folder / "frames.json")
    raw = trace(root, n)
    with np.load(folder / "measured.npz") as archive:
        check(
            set(archive.files) == set(raw)
            and all(np.array_equal(raw[k], archive[k]) for k in raw),
            "measured trace",
        )
    cal = read(folder / "calibration.json")
    check(
        cal
        == read(Path(read(root / "session.json")["scene"]) / "scene/calibration.json"),
        "calibration",
    )
    originals = {
        read(turn(root, i) / "obs.json")["step"]: turn(root, i) for i in range(n + 1)
    }
    check(
        Path(data["source"]) / "run" == root
        and data["physics_hz"] == 250
        and data["rgb_hz"] == 25
        and len(data["frames"]) * 10 == len(raw["t"]) + 9,
        "dense mapping",
    )
    for i, item in enumerate(data["frames"]):
        k = 10 * i
        pos = 1500 + k
        p = folder / "rgb" / f"{i:04}"
        frame = read(p / "frame.json")
        s = frame["settings"]
        check(
            frame["step"] == item["step"] == pos
            and item["index"] == i
            and s["/rtx/rendermode"] == "PathTracing"
            and s["/rtx/pathtracing/spp"] == s["/rtx/pathtracing/totalSpp"] == 16
            and s["/rtx/pathtracing/maxBounces"] == 6,
            "frame timing",
        )
        check(
            abs(
                raw["T_world_base"][k] @ raw["T_base_camera"][k] @ cal["T_cv_gl"]
                - frame["cameras"]
            ).max()
            < 1e-5,
            "camera",
        )
        check(
            item["origin"] == ("original" if pos in originals else "supplement"),
            "frame source",
        )
        for c in CAMERAS:
            f = "cam_" + c + ".png"
            check(
                sha(p / f) == item["images"][c]
                and (
                    pos not in originals or sha(originals[pos] / f) == item["images"][c]
                ),
                "stale RGB",
            )
    return len(data["frames"])


def episode_key(root, cfg):
    """Disambiguate the same candidate number in different scene orders."""
    if "bound_episode_id" in cfg:
        key=cfg["bound_episode_id"]
        check(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}",key), "invalid bound ID")
        return key
    key = root.parent.name
    op = cfg.get("operation")
    if op:
        parts = [
            Path(cfg["scene"]).name,
            op["kind"],
            op["target"],
            op.get("arm", "left"),
            key,
        ]
        key = "__".join(parts)
    check(
        bool(re.fullmatch(r"[\w.-]+", key)) and key not in (".", ".."),
        "unsafe episode ID",
    )
    return key


def sample(source, style, mode, *, separate_styles):
    root, cfg, rows, pairs = source
    key = episode_key(root, cfg)
    thinking = mode == "think"
    check(
        (thinking and style in STYLES) or (mode == "fast" and style is None),
        "record type",
    )
    expert = cfg["mode"] == "expert"
    record_id = key + (f"#{style}" if thinking and separate_styles else "") + "#" + mode
    system = (
        SYSTEM.split("Before one final")[0].strip()
        + "\n## TASK\n\n"
        + (cfg.get("public_instruction") or task_text(cfg))
        + f"\nAn entirely zero action holds position for at least {cfg.get('hold_ticks', 1) / 25:g} simulated seconds."
    )
    messages = [dict(role="system", content=system)]
    images = []
    masked = []
    turns = []
    for i, (row, pair) in enumerate(zip(rows, pairs, strict=True)):
        d = turn(root, i)
        obs = read(d / "obs.json")
        cmd = read(d / "decision.json")["action"]
        content = [
            dict(
                type="text",
                text=json.dumps(obs["state"], allow_nan=False) + "\n\n" + REMINDER,
            )
        ]
        for cam in CAMERAS:
            name = f"images/{key}/{i:04}_{cam}.jpg"
            images.append(name)
            content.extend(
                [
                    dict(type="text", text="[" + cam + "]"),
                    dict(type="image", image=name),
                ]
            )
        messages.append(dict(role="user", content=content))
        if thinking:
            keep = row["scores"][style]["supervise"]
        else:
            # Experts pass a separate whole-action review. For online trajectories
            # keep the original reviewed training mask without selecting any text.
            keep = expert or any(row["scores"][s]["supervise"] for s in STYLES)
        if not keep:
            masked.append(i)
        answer = dict(role="assistant", content=action_text(cmd))
        if thinking:
            answer["reasoning_content"] = pair[style] if keep else ""
        messages.append(answer)
        turns.append(
            dict(
                episode=key,
                turn=i,
                start=obs["step"],
                end=row["end"],
                images=images[-3:],
                history=sorted(retained(i)),
                action=cmd,
                observed=obs["state"],
                after=read(turn(root, i + 1) / "obs.json")["state"],
                style=style if keep and thinking else None,
                supervise=keep,
            )
        )
    check(
        len(masked) < len(rows) and not (expert and masked),
        "no valid labels or incomplete episode",
    )
    return dict(
        id=record_id,
        source="real2sim",
        loss_group=mode,
        enable_thinking=thinking,
        turn_n=len(rows),
        image_n=len(images),
        images=images,
        meta=dict(
            episode=key,
            masked_turns=masked,
            planner=cfg.get("planner", "gpt"),
            eef_frame="base",
        ),
        messages=messages,
    ), turns


def lines(data):
    return "".join(
        json.dumps(d, ensure_ascii=False, allow_nan=False) + "\n" for d in data
    )


def training_image(path, width):
    import io

    from PIL import Image

    if width == 640:
        return base64.b64decode(
            image_block(path.read_bytes())["image_url"]["url"].split(",")[1]
        )
    check(width == 288, "image width")
    with Image.open(path) as im:
        buf = io.BytesIO()
        im.resize((width, width * 3 // 4), Image.Resampling.LANCZOS).save(
            buf, format="JPEG", quality=90
        )
        return buf.getvalue()


def stage(sources, base, style, profile, create, width=640):
    variants = dialogues(style, profile)
    records = []
    turns = []
    for out in sources:
        require_eligible(out, variants)
        source = origin(out)
        root, cfg, rows, _ = source
        key = episode_key(root, cfg)
        for i in range(len(rows)):
            for cam in CAMERAS:
                path = base / "images" / key / f"{i:04}_{cam}.jpg"
                image = training_image(turn(root, i) / f"cam_{cam}.png", width)
                if create:
                    path.parent.mkdir(exist_ok=True, parents=True)
                    with path.open("xb") as fh:
                        fh.write(image)
                else:
                    check(path.read_bytes() == image, "stale image")
        for mode, length in variants:
            record, episode = sample(
                source, length, mode, separate_styles=style == "both"
            )
            records.append(record)
            turns.extend([dict(id=record["id"], **r) for r in episode])
    check(len({d["id"] for d in records}) == len(records), "duplicate episode")
    for filename, data in (("train.jsonl", records), ("turns.jsonl", turns)):
        if create:
            (base / filename).write_text(lines(data))
        else:
            check((base / filename).read_text() == lines(data), "stale " + filename)
    return records


def native(base, python, checkpoint, limit):
    check(
        python.is_absolute()
        and (python.parents[1] / "conda-meta/history").is_file()
        and checkpoint.is_dir(),
        "named Qwen environment and checkpoint",
    )
    env = dict(
        os.environ,
        CONDA_PREFIX=str(python.parents[1]),
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        PYTHONNOUSERSITE="1",
        OMP_NUM_THREADS="4",
    )
    env.pop("PYTHONPATH", None)
    subprocess.run(
        [
            str(python),
            "-B",
            "-u",
            str(Path(__file__).with_name("qwen_tokens.py")),
            str(base),
            str(checkpoint),
            "--limit",
            str(limit),
        ],
        check=True,
        env=env,
    )


def build(out, inputs, profile, style, python, checkpoint, limit, width=640):
    variants = dialogues(style, profile)
    check(inputs, "missing episode")
    for labels, _ in inputs:
        require_eligible(labels, variants)
    out.mkdir(parents=True)
    sources = []
    for labels, dense in inputs:
        verify_inputs(labels)
        root, cfg, rows, _ = origin(labels)
        check(verify(root, root.parent / "replay")["task_verified"], "task")
        count = check_dense(dense, root, len(rows))
        sources.append(
            dict(
                labels=str(labels),
                dense=str(dense),
                review=sha(labels / "review.json"),
                frames=count,
                **(
                    {"episode_review": sha(labels / "episode.json")}
                    if (labels / "episode.json").exists()
                    else {}
                ),
                source=str(root),
            )
        )
    base = out / style / "sft/base"
    base.mkdir(parents=True)
    records = stage([t[0] for t in inputs], base, style, profile, True, width)
    native(base, python, checkpoint, limit)
    check(
        stage([t[0] for t in inputs], base, style, profile, False, width) == records,
        "changed source",
    )
    product = inspect(base, records, limit)
    write(
        out / "manifest.json",
        dict(
            status="PASS",
            sources=sources,
            styles=[style],
            profile=profile,
            checkpoint=str(checkpoint),
            python=str(python),
            limit=limit,
            width=width,
            products=[product],
        ),
        exclusive=True,
    )


def inspect(base, records, limit):
    tokens = [json.loads(x) for x in (base / "tokens.jsonl").read_text().splitlines()]
    lengths = np.load(base / "train_lengths.npy", allow_pickle=False)
    check(
        lengths.dtype == np.int64
        and np.array_equal(lengths, [t["tokens"] for t in tokens]),
        "stale training lengths",
    )
    for k, (tok, r) in enumerate(zip(tokens, records, strict=True)):
        check(
            r["loss_group"] == ("think" if r["enable_thinking"] else "fast"),
            "loss group",
        )
        with np.load(base / "tokens" / f"{k}.npz") as z:
            mask = z["loss_mask"]
            check(
                len(mask) == len(z["input_ids"]) == tok["tokens"] <= limit
                and mask.sum() == tok["supervised"] > 0
                and np.isin(mask, [0, 1]).all(),
                "labels",
            )
        check(
            tok["id"] == r["id"]
            and tok["trained"] == r["turn_n"] - len(r["meta"]["masked_turns"])
            and tok["views"] == r["image_n"],
            "token identity",
        )
    return {str(p.relative_to(base)): sha(p) for p in base.rglob("*") if p.is_file()}


def audit(out):
    m = read(out / "manifest.json")
    check(
        m["status"] == "PASS" and len(m["styles"]) == len(m["products"]) == 1,
        "incomplete",
    )
    (style,) = m["styles"]
    dialogues(style, m["profile"])
    labels = []
    for source in m["sources"]:
        folder = Path(source["labels"])
        verify_inputs(folder)
        root = Path(source["source"])
        check(
            sha(folder / "review.json") == source["review"]
            and origin(folder)[0] == root,
            "changed review",
        )
        if index(folder)["mode"] == "expert":
            check(
                sha(folder / "episode.json") == source["episode_review"],
                "episode review changed",
            )
        n = verify(root, root.parent / "replay")
        check(
            n["task_verified"]
            and check_dense(Path(source["dense"]), root, n["turns"])
            == source["frames"],
            "trajectory",
        )
        labels.append(folder)
    check(labels, "incomplete")
    base = out / style / "sft/base"
    records = stage(labels, base, style, m["profile"], False, m["width"])
    check(inspect(base, records, m["limit"]) == m["products"][0], "changed product")
    return dict(
        status="PASS", episodes=len(labels), styles=m["styles"], profile=m["profile"]
    )
