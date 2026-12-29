"""Check complete, camera-matched visual studies. Never certify a physical run."""

from real2sim.engine import read, write
from real2sim.geometry.batch import catalog
from real2sim.pick_library import COLLECTION, root


def groups(args):
    if not args.scenes or len(set(args.scenes)) != len(args.scenes):
        raise ValueError("Provide distinct scene IDs")
    release = catalog(root(), [COLLECTION], args.scenes)
    rows = {}
    for scene in args.scenes:
        variants = {}
        reference = None
        for tag in ("base", "surface", "detail"):
            path = getattr(args, tag).resolve() / scene
            cfg = read(path / "study.json")
            shot = read(path / "capture.json")
            if cfg["variant"] != tag or any(
                cfg.get(k) != v for k, v in release[scene].items()
            ):
                raise ValueError("Unmatched study " + str(path))
            current = (cfg["width"], cfg["samples"], shot["views"], shot["centers"])
            if reference is not None and current != reference:
                raise ValueError("Camera, samples or object mismatch " + scene)
            if not {"wide", "close"} <= set(shot["views"]):
                raise ValueError("Missing wide or close view")
            if tag == "surface":
                surface_profile = cfg["profile"]
            if tag == "detail" and surface_profile != cfg["profile"]:
                raise ValueError("Surface and detail settings differ " + scene)
            reference = current
            variants[tag] = path
        rows[scene] = variants
    return rows


CRITERIA = {
    "geometry": 20,
    "materials": 20,
    "light": 15,
    "wear": 15,
    "context": 10,
    "camera": 10,
    "consistency": 10,
}
SENSORS = ("cam_head", "cam_left_wrist", "cam_right_wrist")


def rating(review):
    if not review.get("scores"):
        return {"status": "pending", "score": None}
    scores = review["scores"]
    if set(scores) != set(CRITERIA) or not all(
        type(v) in (float, int) and 0 <= v <= 10 for v in scores.values()
    ):
        raise ValueError("Seven ratings from 0 to 10 required")
    value = round(sum(scores[k] * w for k, w in CRITERIA.items()) / 10.0, 2)
    passed = (
        value >= 90
        and min(scores.values()) >= 8
        and review.get("blockers") == []
        and review.get("independent") is True
        and bool(review.get("evidence"))
    )
    return {"status": "pass" if passed else "review", "score": value}


def check_x5(path, poses):
    preview = path / "preview"
    completed = [
        slot
        for slot in (path / "work").glob("x5*")
        if (slot / "exit").is_file() and (slot / "exit").read_text().strip() == "0"
    ]
    if len(completed) != 1 or read(completed[0] / "complete.json")["poses"] != poses:
        raise ValueError("Incomplete X5 worker " + str(path))
    if {f.name for f in (preview / "inspection").glob("*")} != set(poses):
        raise ValueError("Pose coverage mismatch")
    home = read(preview / "capture.json")
    s = home["settings"]
    if (
        set(home["cameras"]) != set(SENSORS)
        or s["/rtx/rendermode"] != "PathTracing"
        or s["/rtx/pathtracing/spp"] != 16
        or s["/rtx/pathtracing/maxBounces"] != 6
        or s["/rtx/pathtracing/totalSpp"] != 16
        or s["/rtx/pathtracing/clampSpp"] != 0
    ):
        raise ValueError("Non-standard camera or render settings")
    records = [home]
    for pose in poses:
        rec = read(preview / "inspection" / pose / "capture.json")
        if rec["settings"] != s or tuple(rec["camera_order"]) != SENSORS:
            raise ValueError("Inconsistent capture " + pose)
        records.append(rec)
    return records


def check_finishes(path, cfg, record):
    profile = cfg["profile"]
    if not record.get("finishes") or not (path / "study.blend").is_file():
        raise ValueError("Missing editable study or finishes")
    for target in record["extras"]:
        if target not in cfg["expected"] and target != "environment":
            raise ValueError("Unexpected overlay target")
        if not (path / ("finish_" + target + ".usdc")).is_file():
            raise ValueError("Missing USD finish " + target)
    for i in range(sum(len(profile.get(k, [])) for k in ("print", "labels"))):
        art = "print" + str(i) + ".png"
        source = path / art
        texture = path / "textures" / art
        if not texture.is_file() or source.read_bytes() != texture.read_bytes():
            raise ValueError("Changed print texture " + art)


def compare(args, rows):
    import base64
    import io
    import json
    import shutil
    from pathlib import Path

    import numpy as np
    from PIL import Image

    out = args.output.resolve()
    web = out / "web"
    out.mkdir(parents=True, exist_ok=False)
    (web / "images").mkdir(parents=True)
    notes = read(args.review) if args.review else {}
    if notes and set(notes) != set(rows):
        raise ValueError("Review IDs must match the study")
    jobs = read(args.camera / "jobs.json")
    if len(jobs) != len(rows) * 6 or len({(j["gain"], j["seed"]) for j in jobs}) != 1:
        raise ValueError("Check exposure, seed and camera coverage")
    developed = {j["src"]: Path(j["dest"]) for j in jobs}
    index = []
    evidence = {
        "scenes": {},
        "criteria": CRITERIA,
        "minimum": 90,
        "minimum_dimension": 8,
        "gain": jobs[0]["gain"],
        "seed": jobs[0]["seed"],
        "task_verified": False,
        "real_pair": False,
    }
    packed = {}

    def asset(name, file, wh, raw=False):
        with Image.open(file) as im:
            im.load()
            if im.size != wh or im.mode != "RGB":
                raise ValueError("Bad resolution or color format " + str(file))
            pixels = np.asarray(im)
            if pixels.std() < 5:
                raise ValueError("Empty image " + str(file))
            summary = {
                "white": round(float((pixels.min(2) >= 253).mean() * 100), 4),
                "black": round(float((pixels.max(2) <= 6).mean() * 100), 4),
            }
            buf = io.BytesIO()
            im.save(
                buf,
                format="JPEG",
                subsampling=0,
                quality=94 if raw else 93,
                optimize=True,
            )
            data = buf.getvalue()
            portable = data
            if args.compact:
                copy = im.copy()
                copy.thumbnail(
                    (448, 336) if raw else (800, 600), Image.Resampling.LANCZOS
                )
                buf = io.BytesIO()
                copy.save(buf, format="JPEG", quality=76, optimize=True)
                portable = buf.getvalue()
        url = "images/" + name + (".png" if raw else ".jpg")
        if raw:
            shutil.copyfile(file, web / url)
        else:
            (web / url).write_bytes(data)
        packed[url] = "data:image/jpeg;base64," + base64.b64encode(portable).decode(
            "ascii"
        )
        return url, summary

    for key, cases in rows.items():
        cfg = read(cases["detail"] / "study.json")
        source = Path(cfg["source"])
        poses = list(read(source / "support.json")["inspection_poses"])
        x5 = {v: check_x5(cases[v], poses) for v in ("base", "detail")}
        if x5["base"] != x5["detail"] or set(x5["base"][0]["objects"]) != set(
            cfg["expected"]
        ):
            raise ValueError("Sensor, scene state or object mismatch " + key)
        features = read(cases["detail"] / "capture.json")
        check_finishes(cases["detail"], cfg, features)
        settings = x5["base"][0]["settings"]
        metrics = {}
        review = notes.get(key, {})
        info = {
            "title": cfg["title"],
            "id": key,
            "poses": poses,
            "images": {},
            "notes": review.get("notes", []),
            "width": cfg["width"],
            "samples": cfg["samples"],
            "objects": len(cfg["expected"]),
            "materials": len(features["finishes"]),
            "scores": rating(review),
        }
        for variant, path in cases.items():
            links = {}
            for name in ("wide", "close"):
                wh = (cfg["width"], cfg["width"] * 3 // 4)
                photo = developed[str(path / (name + ".exr"))]
                if (
                    photo.resolve()
                    != args.camera.resolve() / f"{key}-{variant}-{name}.png"
                ):
                    raise ValueError("Developed image path mismatch")
                for kind, file in (
                    ("cycles", path / (name + ".png")),
                    ("camera", photo),
                ):
                    stem = f"{key}-{variant}-{kind}-{name}"
                    links[kind + "-" + name], metrics[stem] = asset(stem, file, wh)
            if variant != "surface":
                for i, pose in enumerate(["home"] + poses):
                    dest = path / "preview"
                    if i:
                        dest = dest / "inspection" / pose
                    for cam in SENSORS:
                        stem = f"{key}-{variant}-{i}-{cam}"
                        links[f"{i}-{cam}"], metrics[stem] = asset(
                            stem, dest / (cam + ".png"), (640, 480), True
                        )
            info["images"][variant] = links
        index.append(info)
        evidence["scenes"][key] = {
            "release": source.parents[1].name,
            "objects": info["objects"],
            "x5_pairs": 3 * (len(poses) + 1),
            "settings": settings,
            "poses": poses,
            "matched": True,
            "metrics": metrics,
            "additions": features["extras"],
            "rating": rating(review),
            "review": review,
        }
        print("VERIFIED", key, 3 * (len(poses) + 1), flush=True)
    evidence["image_count"] = len(packed)
    write(out / "evidence.json", evidence)
    template = Path(__file__).with_name("photo.html").read_text()
    for dest, assets in ((web / "index.html", {}), (out / "comparison.html", packed)):
        if assets and args.compact:
            template = template.replace(
                "这是单文件离线版。图像使用高质量 JPEG 压缩",
                "这是轻量离线版。图片缩小后使用 JPEG 压缩，界面标注采集分辨率",
            )
        page = json.dumps(
            {"data": index, "files": assets}, ensure_ascii=False, separators=(",", ":")
        )
        dest.write_text(template.replace("__PAYLOAD__", page.replace("<", r"\u003c")))
