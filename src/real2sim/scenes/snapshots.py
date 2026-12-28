"""Static design inspection at an accepted set of Blender viewpoints."""

import numpy as np
from real2sim.engine import kit, read, OUTPUT
from real2sim.visual import verify_visual
from real2sim.schemas.scene import check


def render_static(folder, views, gpu, tag):
    check(
        OUTPUT in views.parents
        and tag.replace("-", "_").isidentifier()
        and tag.startswith("static-"),
        "Invalid preview source or tag",
    )
    check(verify_visual(views)["quality"] == "final", "Expected final Blender views")
    for key in ["calibration.json", "bodies.json", "materials.json"]:
        check(
            read(folder / "scene" / key) == read(views / "scene" / key),
            "Different design " + key,
        )
    for file in ["initial.npz", "buffers.npz"]:
        with (
            np.load(folder / "scene" / file) as a,
            np.load(views / "scene" / file) as b,
        ):
            for k in b:
                if file == "initial.npz" or k.endswith("v"):
                    check(np.array_equal(a[k], b[k]), "Different geometry or pose " + k)
    result = kit(folder, tag, gpu, "snapshots.py", views)
    validate_set(folder, tag)
    print(result["settings"], result["frames"], flush=True)


def validate_set(p, slot):
    from pathlib import Path
    from PIL import Image
    from real2sim.scenes.checks import checked_scene, verify_ready, digest
    from real2sim.engine import write

    check(
        p.is_relative_to(OUTPUT)
        and slot.startswith("static-")
        and slot.replace("-", "_").isidentifier(),
        "Expected a static preview under exp_output",
    )
    bundle = checked_scene(p)
    verify_ready(p, bundle)
    path = p / "work" / slot
    check((path / "exit").read_text().strip() == "0", "Unfinished render")
    data = read(path / "complete.json")
    cfg = data["settings"]
    check(
        cfg["/rtx/rendermode"] == "PathTracing"
        and cfg["/rtx/pathtracing/spp"] == cfg["/rtx/pathtracing/totalSpp"] == 16
        and cfg["/rtx/pathtracing/maxBounces"] == 6
        and cfg["/rtx/pathtracing/clampSpp"] == 0,
        "Path Tracing settings changed",
    )
    src = Path(data["reference"]).resolve(strict=True)
    check(
        OUTPUT in src.parents and verify_visual(src)["quality"] == "final",
        "Invalid Blender reference",
    )
    if bundle.spec["asset_source"] == "hybrid":
        check(
            data["native"] == read(p / "scene/settle/native.json") and data["native"],
            "Native loading changed",
        )
    keys = set(read(src / "preview/settings.json")["images"])
    frames = {(r["label"], r["key"]) for r in data["frames"] if r["error"] < 1.0e-5}
    check(len(frames) == len(data["frames"]) == 2 * len(keys), "Invalid frame set")
    cfg0 = read(src / "preview/settings.json")["images"]
    files = []
    for name in keys:
        for state in ("initial", "settled"):
            check((state, name) in frames, "Missing view")
            file = state + "/" + name + ".png"
            with Image.open(path / file) as im:
                check(
                    list(im.size) == cfg0[name]["size_wh"] and im.mode == "RGB",
                    "Bad image size",
                )
                im.verify()
            files.append(file)
    receipt = path / "images.json"
    summary = digest(path, files + ["complete.json"])
    if receipt.exists():
        check(read(receipt) == summary, "Changed snapshot")
    else:
        write(receipt, summary)
    return bundle, src, cfg, path
