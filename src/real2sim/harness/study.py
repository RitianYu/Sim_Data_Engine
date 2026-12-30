"""Independent reference intake and frozen Cycles evidence for the agent harness."""

import re
import shutil
from pathlib import Path

from PIL import Image, ImageOps

from real2sim import engine
from real2sim.assets.factory import checksum
from real2sim.inputs.posed import identifier, read_capture
from real2sim.rooms import brief, render
from real2sim.schemas.scene import check

from .realism import text

STANDARD = "vtt-room-1"


def fresh(out):
    check(
        engine.OUTPUT.resolve() in out.resolve().parents and not out.exists(),
        "Choose a fresh path in exp_output",
    )


def select_photos(prompt, catalog):
    """Rank licensed, tagged local photographs. Require both context and close-up coverage."""
    words = set(re.findall(r"[a-z0-9]+", prompt.casefold()))
    matches = []
    for photo in engine.read(catalog):
        score = sum(
            len(t)
            for t in photo["tags"]
            if t.strip()
            and (
                t.casefold() in words
                or (len(t) > 1 and t.casefold() in prompt.casefold())
            )
        )
        if score and photo["role"] in ("context", "detail"):
            matches.append((score, photo))
    selected = []
    used = set()
    for role in ("context", "detail"):
        size = len(selected)
        for _, p in sorted(matches, key=lambda m: -m[0]):
            if p["role"] != role:
                continue
            path = (catalog.parent / p["file"]).resolve(strict=True)
            key = checksum(path)
            if key in used:
                continue
            used.add(key)
            selected.append(dict(p, file=str(path)))
            if len(selected) - size == 2:
                break
        check(
            len(selected) > size,
            "Find licensed real photos and add matching context and detail tags to the catalog",
        )
    return selected


def snapshot(files):
    return {str(path.resolve(strict=True)): checksum(path) for path in files}


def confirm(files):
    for filename, h in files.items():
        check(checksum(Path(filename)) == h, "Visual source changed: " + filename)


def context_sheet(refs, out):
    strip = Image.new("RGB", (400 * len(refs), 300), "#121719")
    for n, ref in enumerate(refs):
        with Image.open(ref["file"], formats=["PNG", "JPEG"]) as im:
            img = ImageOps.contain(
                im.convert("RGB").rotate(ref.get("rotation", 0), expand=True),
                (394, 292),
            )
            strip.paste(
                img, (400 * n + (400 - img.width) // 2, (300 - img.height) // 2)
            )
    strip.save(out / "contact.jpg", quality=95)


def prepare(request, out, catalog=None):
    fresh(out)
    data = engine.read(request)
    check(
        text(data.get("prompt")) and text(data.get("artist")),
        "Record original prompt and author",
    )
    name = identifier(data["id"])
    files = [request]
    check(
        sum(["capture" in data, "photos" in data, "video" in data, catalog is not None]) <= 1,
        "Use one reference source",
    )
    if "capture" in data:
        kind = "posed"
        root = (request.parent / data["capture"]).resolve(strict=True)
        info = read_capture(root)
        seen = data.get("seen_all", False)
        check(type(seen) is bool, "Record whether every view was seen")
        check(
            text(data.get("source")) and text(data.get("license")),
            "Record dataset source and rights",
        )
        brief.brief(root, out, seen)
        refs = []
        files.append(root / "capture.json")
        for f in info["frames"]:
            files.extend(root / f[c] for c in ("rgb", "depth") if c in f)
            if seen or f["role"] != "check":
                refs.append(
                    {
                        "file": str(root / f["rgb"]),
                        "role": "reference",
                        "source": data["source"],
                        "license": data["license"],
                        "key": f["key"],
                    }
                )
        if info.get("point_count"):
            files.append(root / "work/points.npy")
    else:
        root = None
        kind = "photos" if "photos" in data or "video" in data else "text"
        if "video" in data:
            from real2sim.inputs.video import clock, extract

            source = (request.parent / data["video"]).resolve(strict=True)
            check(text(data.get("source")) and text(data.get("license")),
                  "Record recording source and rights")
            photos = out / "frames"
            photos.mkdir(parents=True)
            info = clock(source)
            indices, _ = extract(source, photos, info, data.get("count", 10))
            refs = [{"file": str(photos / f"{j:03d}.png"),
                     "source": f"{data['source']} · frame {i}",
                     "role": "context" if j == 0 else "detail", "license": data["license"]}
                    for j, i in enumerate(indices)]
            files.append(source)
        elif kind == "photos":
            check(isinstance(data["photos"], list), "Expected real photo records")
            refs = [
                dict(p, file=str((request.parent / p["file"]).resolve(strict=True)))
                for p in data["photos"]
            ]
            check(bool(refs), "Provide real reference photographs")
        else:
            check(
                catalog is not None,
                "Find and index relevant real photos with --catalog before making a text scene",
            )
            refs = select_photos(data["prompt"], catalog)
        check(
            all(
                text(p.get("source"))
                and text(p.get("license"))
                and p["role"] in ("context", "detail")
                for p in refs
            ),
            "Record source, role and rights for each photograph",
        )
        files.extend(Path(p["file"]) for p in refs)
        if "video" not in data:
            out.mkdir(parents=True)
        context_sheet(refs, out)
        engine.write(
            out / "design.json",
            {
                "id": name,
                "seen_all": True,
                "place_light": "",
                "objects": {},
                "must_have": [],
                "materials": [],
                "inferred": [],
                "novel": [],
                "exposure_ev": {},
            },
        )
        engine.write(
            out / "authoring.json", {"references": refs, "frames": [], "points": None}
        )
        (out / "brief.md").write_text(
            brief.PROMPT.format(room=name)
            + "\nThese photos guide appearance. No calibrated correspondence. Design wide and detail views in metres.\n"
        )
    with (out / "brief.md").open("a") as fp:
        fp.write("\n## Original request\n" + data["prompt"] + "\n")
    files.extend(out / n for n in ("brief.md", "authoring.json", "contact.jpg"))
    engine.write(
        out / "study.json",
        {
            "standard": STANDARD,
            "kind": kind,
            "artist": data["artist"],
            "prompt": data["prompt"],
            "id": name,
            "capture": str(root) if root else None,
            "references": refs,
            "seen_all": data.get("seen_all", False) if root else True,
            "inputs": snapshot(files),
        },
    )
    engine.status(out, "authoring", reference=kind)
    return out / "brief.md"


def author_inputs(author, design, out):
    """Freeze explicitly listed local dependencies beside the author script."""
    names = design.get("author_files", [])
    check(isinstance(names, list), "Expected author_files list")
    saved = []
    for name in names:
        check(text(name) and Path(name).name == name and name not in (".", "..")
              and Path(name).suffix.lower() in {".json", ".py", ".csv", ".npz"},
              "Declare individual author inputs in the script directory")
        src = (author.parent / name).resolve(strict=True)
        dst = out / name
        check(src.parent == author.parent.resolve() and src.is_file()
              and not dst.exists() and name not in {
                  "plan.json", "design.json", "visual.json", "review.json", "fit.json",
                  "assessment.json", "release.json", "demo.json", "request.json",
                  "render.json", "trajectory.json", "study.json", "checks.json"},
              "Author input conflicts with harness evidence")
        shutil.copyfile(src, dst)
        saved.append(dst)
    return saved


def revision_evidence(previous, earlier):
    """Keep the exact earlier review when revising an already inspected scene."""
    files = [previous / "visual.json", *(Path(k) for k in earlier["files"])]
    stage = engine.read(previous / "status.json")["stage"]
    if earlier["draft"]:
        check(stage == "draft", "Expected a completed draft")
    elif stage == "rejected":
        decision = engine.read(previous / "assessment.json")
        check(decision["decision"] == "reject", "Expected a rejection record")
        files.append(previous / "assessment.json")
    elif stage == "visual":
        from .visual import verify

        check(verify(previous)["through"] == "visual", "Invalid previous master")
        files.extend([previous / "assessment.json", previous / "release.json"])
    else:
        raise ValueError("Finish the pending visual review before revising")
    return files


def build(packet, blend, author, design, out, gpu, previous=None, draft=False):
    fresh(out)
    motion = None
    if (packet / "demo.json").is_file():
        from real2sim.inputs.video import verify_packet

        motion = verify_packet(packet)
        packet = packet / "author"
    spec = engine.read(packet / "study.json")
    confirm(spec["inputs"])
    check(spec["standard"] == STANDARD, "Unknown visual format")
    root = Path(spec["capture"]) if spec["capture"] else None
    d = engine.read(design)
    if motion:
        d["id"] = spec["id"]
        d["seen_all"] = True
        d.setdefault("objects", {})
        d.setdefault("exposure_ev", {})
        spec.update(input_mode="demonstration", demo=checksum(packet.parent / "demo.json"))
    check(
        d.get("seen_all") is spec["seen_all"],
        "Regenerate the brief when a held-out frame is revealed",
    )
    check(
        author.suffix == ".py" and blend.suffix == ".blend" and blend.is_file(),
        "Need independent author.py and room.blend",
    )
    files = [packet / "study.json"]
    if motion:
        files.append(packet.parent / "demo.json")
        files.extend(Path(name) for name in motion["evidence"])
    if not draft:
        check(
            previous is not None and text(d.get("revision")),
            "Record the earlier draft and the changes after inspecting it",
        )
        earlier = validate(previous)
        check(
            earlier["packet"] == checksum(packet / "study.json")
            and earlier.get("demo") == spec.get("demo"),
            "Previous revision must come from this brief",
        )
        check(
            earlier["author"] != checksum(author)
            or earlier["blend"] != checksum(blend),
            "Revise the author or scene after the draft",
        )
        check(earlier["blend"] != checksum(blend), "Unchanged Blender scene")
        files.extend(revision_evidence(previous, earlier))
        check(d.get("materials"), "Document authored and external materials")
        for asset in d["materials"]:
            check(
                text(asset.get("source")) and text(asset.get("license")),
                "Missing material provenance",
            )
            if asset.get("file"):
                files.append((design.parent / asset["file"]).resolve(strict=True))
    if not root:
        check(
            not d["objects"] and not d["exposure_ev"],
            "No matched cameras on a free composition",
        )
    info = (
        read_capture(root)
        if root
        else {"source": {"video_id": spec["id"]}, "frames": []}
    )
    if motion:
        from real2sim.rooms.animated import plan

        job, info = plan(motion, spec, d, draft)
    else:
        job = render.plan(info, d, draft)
    check(
        {"novel_wide", "novel_detail"}
        <= {f["key"] for f in job["frames"] if f["role"] == "novel"},
        "Include wide and detail in each revision",
    )
    out.mkdir(parents=True)
    engine.status(out, "rendering", reference=spec["kind"])
    shutil.copyfile(author, out / "author.py")
    if draft:
        shutil.copyfile(blend, out / "draft.blend")
    try:
        files.extend(author_inputs(author, d, out))
        page = render.execute(root, blend, out, gpu, info, d, job)
        files.extend(
            out / n
            for n in (
                "author.py",
                "plan.json",
                "design.json",
                "review.json",
                "review.html",
                "draft.blend" if draft else "room.blend",
            )
        )
        for i in range(len(job["frames"])):
            files.extend(out / "work" / f"{i}.{s}" for s in ("png", "json"))
        if (out / "geometry").exists():
            files.extend(
                out / "geometry" / n
                for n in ("metrics.json", "audit.json", "cameras.json")
            )
        if not draft:
            before = engine.read(previous / "plan.json")
            for key in ("novel_wide", "novel_detail"):

                def photo(folder, plan, tag):
                    i = next(i for i, f in enumerate(plan["frames"]) if f["key"] == tag)
                    return checksum(folder / "work" / f"{i}.png")

                check(
                    photo(out, job, key) != photo(previous, before, key),
                    "Reused draft render",
                )
        engine.write(
            out / "visual.json",
            {
                **spec,
                "packet": checksum(packet / "study.json"),
                "draft": draft,
                "author": checksum(author),
                "blend": checksum(blend),
                "files": snapshot(files),
            },
        )
        engine.status(
            out,
            "draft" if draft else "review_required",
            through="visual",
            reference=spec["kind"],
        )
        return page
    except Exception as exc:
        engine.status(out, "failed", error=str(exc))
        raise


def validate(folder):
    spec = engine.read(folder / "visual.json")
    check(spec["standard"] == STANDARD, "Unsupported review format")
    confirm(spec["inputs"])
    confirm(spec["files"])
    return spec


def derive(master, sites, out, paper=None):
    from real2sim.rooms.rigs import orders_for_sites

    from .visual import verify

    fresh(out)
    check(verify(master)["through"] == "visual", "Expected a room master, not a replay")
    info = engine.read(master / "visual.json")
    check(not info.get("demo"),
          "Separate the source embodiment before deriving a fixed X5 station")
    return orders_for_sites(
        info["id"], master / "room.blend", engine.read(sites), out, paper, master=master
    )
