"""Offline, native Qwen processor audit. Run in the dedicated SuperManip Conda interpreter."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from transformers import AutoProcessor, __version__


def require(truth, why):
    if not truth:
        raise ValueError(why)


def audit(proc, row, root, limit):
    messages = row["messages"]
    flag = row["enable_thinking"]
    n = row["turn_n"]
    masks = set(row["meta"]["masked_turns"])
    require(
        len(messages) == 2 * n + 1 and n > 0 and masks < set(range(n)), "length/masks"
    )
    images = []
    for user in messages[1::2]:
        require(user["role"] == "user" and len(user["content"]) == 7, "layout")
        content = user["content"]
        state = json.JSONDecoder().raw_decode(content[0]["text"])[0]
        require(
            len(state) == 4
            and len(content) == 7
            and "Current issued" not in content[0]["text"]
            and "annotation only" not in content[0]["text"],
            "state or labeling hint",
        )
        for j, cam in enumerate(("head", "left_wrist", "right_wrist")):
            lab, view = content[1 + j * 2 : 3 + j * 2]
            require(
                lab == dict(type="text", text="[" + cam + "]")
                and view["type"] == "image"
                and view["image"].endswith("_" + cam + ".jpg"),
                "camera",
            )
            images.append(view["image"])
    require(
        images == row["images"]
        and len(set(images)) == len(images) == 3 * n == row["image_n"],
        "views",
    )
    kw = dict(
        tokenize=False,
        enable_thinking=flag,
        preserve_thinking=True,
        reasoning_effort="low",
    )
    text = proc.apply_chat_template(messages, **kw)
    require(
        text.count("<|im_start|>assistant") == text.count("<|im_start|>user") == n,
        "roles",
    )
    frames = []
    for name in images:
        with Image.open(root / name) as im:
            frames.append(im.convert("RGB"))
    actual = proc(text=[text], images=frames, return_tensors="pt")
    ids = actual["input_ids"][0].tolist()
    tok = proc.tokenizer
    image_id = tok.convert_tokens_to_ids("<|image_pad|>")
    grids = actual["image_grid_thw"].prod(dim=1).tolist()
    merge = proc.image_processor.merge_size**2
    require(
        len(grids) == len(frames) and ids.count(image_id) == sum(grids) // merge,
        "image tokens",
    )
    # Segment the actual processor output. Supervise only the visible note through
    # closing Think and fenced action, or only the action for a Fast turn.
    sep = "<|im_start|>assistant\n<think>\n"
    if not flag:
        sep += "\n</think>\n\n"
    counts = []
    decoded = tok.decode(
        ids, skip_special_tokens=False, clean_up_tokenization_spaces=False
    )
    pos = 0
    turns = []
    for i, msg in enumerate(messages[2::2]):
        require(
            msg["role"] == "assistant" and ("reasoning_content" in msg) == flag,
            "assistant fields",
        )
        note = msg.get("reasoning_content", "")
        require(not flag or bool(note) == (i not in masks), "masked explanation")
        counts.append(len(tok.encode(note, add_special_tokens=False)))
        answer = (
            ((note + "\n</think>\n\n") if flag else "") + msg["content"] + "<|im_end|>"
        )
        start = decoded.index(sep, pos) + len(sep)
        require(decoded.startswith(answer, start), "template answer")
        pos = start + len(answer)
        turns.append((start, pos, answer, i not in masks))
    # Split at assistant boundaries before BPE, exactly as the consumer does.
    # In particular, two newlines in an empty masked note can merge in a single pass.
    whole = ids
    ids = []
    labels = []
    cursor = 0
    for left, right, answer, keep in turns:
        context = tok.encode(decoded[cursor:left], add_special_tokens=False)
        target = tok.encode(answer, add_special_tokens=False)
        require(
            target and tok.decode(target, skip_special_tokens=False) == answer,
            "assistant token boundary",
        )
        ids.extend(context)
        ids.extend(target)
        labels.extend([0] * len(context) + [int(keep)] * len(target))
        cursor = right
    require(not decoded[cursor:].strip(), "trailing generation")
    require(
        tok.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        == decoded[:cursor],
        "segment roundtrip",
    )
    require(ids.count(image_id) == whole.count(image_id), "lost image pads")
    mask = np.asarray(labels, dtype=np.uint8)
    active = np.flatnonzero(mask)
    groups = np.split(active, np.flatnonzero(np.diff(active) != 1) + 1)
    spans = [
        tok.decode([ids[j] for j in group], skip_special_tokens=False)
        for group in groups
    ]
    require(spans == [a for _, _, a, keep in turns if keep], "supervised spans")
    require(mask.sum() > 0 and not mask[np.asarray(ids) == image_id].any(), "loss mask")
    # Exercise the generation template across the 8/6 boundary, including prior actions exactly once.
    probe = min(8, n - 1)
    prefix = messages[: 2 + probe * 2]
    live = proc.apply_chat_template(prefix, add_generation_prompt=True, **kw)
    require(
        text.startswith(live) and live.count("<|im_start|>assistant") == probe + 1,
        "generation prefix",
    )
    require(len(ids) <= limit, f"context overflow {len(ids)} > {limit}")
    return (
        dict(
            id=row["id"],
            tokens=len(ids),
            visual=ids.count(image_id),
            supervised=int(mask.sum()),
            trained=n - len(masks),
            turns=n,
            views=len(images),
            note_tokens=counts,
            within_16384=len(ids) <= 16384,
        ),
        ids,
        mask,
        text,
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("checkpoint", type=Path)
    p.add_argument("--limit", type=int, required=True)
    args = p.parse_args()
    proc = AutoProcessor.from_pretrained(str(args.checkpoint), local_files_only=True)
    print(sys.executable, __version__, type(proc).__name__, flush=True)
    folder = args.root / "tokens"
    folder.mkdir()
    reports = []
    for k, line in enumerate((args.root / "train.jsonl").read_text().splitlines()):
        row = json.loads(line)
        info, ids, mask, text = audit(proc, row, args.root, args.limit)
        reports.append(info)
        print(
            info["id"], info["tokens"], info["visual"], info["supervised"], flush=True
        )
        np.savez_compressed(folder / f"{k}.npz", input_ids=ids, loss_mask=mask)
        (folder / f"{k}.txt").write_text(text)
    np.save(
        args.root / "train_lengths.npy",
        np.asarray([r["tokens"] for r in reports], dtype=np.int64),
    )
    (args.root / "tokens.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in reports)
    )


if __name__ == "__main__":
    main()
