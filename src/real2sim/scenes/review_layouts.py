"""Read back PhysX and image evidence independently for a collection of sparse layers."""

from pathlib import Path
import numpy as np
from PIL import Image
from real2sim.engine import read, write, status
from real2sim.schemas.scene import check
from . import variants as v

VIEWS = {
    "top": (1152, 768),
    "room": (1152, 768),
    "cam_head": (640, 480),
    "cam_left_wrist": (640, 480),
    "cam_right_wrist": (640, 480),
}
REQUIRED = {"apple": 180, "pear": 160, "fruit_bowl": 1200, "empty_bowl": 1200}


def visibility(p, source, required=REQUIRED):
    preview = p / "preview"
    data = read(preview / "capture.json")
    cfg = data["settings"]
    check(
        cfg["/rtx/rendermode"] == "PathTracing"
        and cfg["/rtx/pathtracing/spp"] == cfg["/rtx/pathtracing/totalSpp"] == 16
        and cfg["/rtx/pathtracing/maxBounces"] == 6
        and cfg["/rtx/pathtracing/clampSpp"] == 0
        and cfg["/rtx/pathtracing/optixDenoiser/enabled"],
        "Invalid RTX configuration",
    )
    check(set(data["cameras"]) == set(VIEWS), "Wrong views")
    for k, size in VIEWS.items():
        with Image.open(preview / (k + ".png")) as im:
            check(
                im.mode == "RGB"
                and im.size == size
                and list(size) == data["cameras"][k]["size_wh"],
                "Bad PNG",
            )
            im.verify()
    ids = np.load(preview / "instances.npz")["ids"]
    check(ids.shape == (480, 640) and ids.dtype == np.uint32, "Wrong instance map")
    counts = {}
    labels = data["labels"]
    for k in required:
        mask = np.isin(
            ids,
            [
                int(i)
                for i, name in labels.items()
                if name.startswith("/Props/" + k + "/")
            ],
        )
        counts[k] = int(mask.sum())
        if counts[k]:
            # Reproject each world centre and reject stale masks after switching USD layers.
            view = data["cameras"]["cam_head"]
            t = np.linalg.inv(np.array(view["T_world_gl"]))
            xyz = read(source / "scene_spec.json")["instances"][k]["position_m"]
            x, y, z, _ = t @ np.r_[xyz, 1.0]
            u, v = 320 - view["fx"] * x / z, 240 + view["fy"] * y / z
            rows, cols = np.where(mask)
            radius = 0.15 if k.endswith("bowl") or k == "pear" else 0.064
            if read(source / "scene_spec.json").get("purpose") == "pick":
                # Some object origins are at the foot or end of a long item.
                from real2sim.grasp.affordance import bounds, rot

                item = read(source / "scene_spec.json")["instances"][k]
                parts = read(source / "scene/physics_spec.json")["assets"][
                    item["asset_id"]
                ]["colliders"]
                low, high = bounds(parts, rot(item["quat_wxyz"]))
                center = np.array(xyz) + (low + high) / 2
                x, y, z, _ = t @ np.r_[center, 1.0]
                u, v = 320 - view["fx"] * x / z, 240 + view["fy"] * y / z
                radius = np.linalg.norm(high - low) / 2 + 0.02
            check(
                z < 0
                and np.hypot(cols.mean() - u, rows.mean() - v)
                < view["fx"] * radius / (-z),
                "Mismatched segmentation " + k,
            )
    return counts


def render(folder, gpus, keys, include_base=True, round_id=0):
    record = read(folder / "parent.json")
    parent = Path(record["episode"])
    check(v.catalog.get(record["id"])[1] == record, "Parent changed")
    if include_base:
        (folder / "base").mkdir()
    jobs = (["base"] if include_base else []) + [
        key for key in keys if not (folder / key / "rejection.json").exists()
    ]
    status(folder, "rendering", gpus=gpus, count=len(jobs))
    result = v.workers(
        folder, jobs, gpus, "render", "variant_render.py", parent, round_id
    )
    write(folder / f"renders-{round_id}.json", result)
    for key in jobs:
        p = folder / key
        counts = visibility(p, parent if key == "base" else p)
        print("VISIBLE", key, counts, flush=True)
        if any(counts[k] < limit for k, limit in REQUIRED.items()):
            check(key != "base", "Base visibility too low")
            write(p / "rejection.json", dict(phase="visibility", pixels=counts))
    status(folder, "rendered", count=len(jobs))
