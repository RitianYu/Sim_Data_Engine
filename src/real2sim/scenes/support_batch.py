"""Build and validate independent support variants of a verified native X5 layout."""

from pathlib import Path
import time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from real2sim.assets import factory
from real2sim.engine import read, write, status, kit
from real2sim.schemas.scene import Scene, check
from real2sim.tasks.lounge import supports
from real2sim.robots import stand
from real2sim.measure import measured_frames
from . import settle, review_layouts
from .checks import digest


def audit(p):
    recipe = Scene.load(p)
    info = read(p / "support.json")
    parent = Path(info["parent"])
    expected = read(parent / "scene/calibration.json")
    if "rig" in info:
        frames = (
            factory.inspect(Path(info["packages"][info["key"]]))["parts"]
            if info["packages"]
            else []
        )
        if "fixture" in info:
            from real2sim.harness.fixtures import describe

            panels, frames = describe(info["fixture"])
            check(panels == info["panels"], "Changed fixture")
        rig = stand.design(info["rig"]["height_m"], info["panels"], frames,info.get("variation",{}).get("mount"))
        check(info["mount"] == "independent" and rig == info["rig"], "Changed stand")
        expected = stand.calibration(expected, rig)
        if "variation" in info:
            from .variation import calibration, verify as verify_variant
            calibration(expected,info["variation"])
        evidence = read(p / "work/audit/complete.json")["stand"]
        check(
            evidence["colliders"] == len(rig["parts"])
            and abs(evidence["plate_z_m"] - rig["height_m"]) < 1e-6,
            "Wrong stand",
        )
    check(
        expected == read(p / "scene/calibration.json"),
        "Changed rig calibration",
    )
    for name, path in info["packages"].items():
        item = factory.inspect(Path(path))
        check(str(factory.resolve(name, item["revision"])) == path, "External package")
        if name != "x5_stand":
            check(
                item["recipe"]["panels"] == info["panels"], "Changed support geometry"
            )
    report = settle.evaluate(p, recipe, hz=250)
    scene = p / "scene"
    raw = dict(np.load(scene / "settle/raw.npz"))
    names = read(scene / "bodies.json")
    cal = read(scene / "calibration.json")
    _, _, mount, fk = measured_frames(raw, cal, names)
    with np.load(scene / "settle/frames.npz") as actual:
        for k in ("eef_base", "link6_base", "T_base_camera"):
            check(np.allclose(actual[k], raw[k], atol=1e-6, rtol=0), "Wrong frame " + k)
    cam = read(p / "preview/capture.json")
    check(cam["step"] == 1500, "Wrong capture step")
    for j, key in enumerate(cal["camera_order"]):
        view = cam["cameras"][key]
        expected = (
            raw["T_world_base"][-1] @ raw["T_base_camera"][-1, j] @ cal["T_cv_gl"]
        )
        check(
            np.max(abs(expected - np.array(view["T_world_gl"]))) < 1e-5
            and abs(view["fx"] - cal["K"][j][0][0]) < 0.001,
            "Camera transform mismatch",
        )
    if info.get("inspection_poses"):
        from .inspection import verify as verify_poses

        verify_poses(p, info["inspection_poses"], raw, cal, names, cam["settings"])
    if recipe.spec.get("purpose") == "pick":
        from .pick_inventory import screen

        pixels = review_layouts.visibility(p, p, report["objects"])
        inventory = screen(
            recipe,
            cal,
            names,
            raw,
            pixels,
            enclosed=any("panel" in v for v in info.get("objects", {}).values()),
        )
        visible = bool(inventory["eligible"])
        extra = dict(pick=inventory)
        if "variation" in info:
            extra["variation"]=verify_variant(p,info,raw,names)
    else:
        required = info.get("required_pixels", review_layouts.REQUIRED)
        pixels = review_layouts.visibility(p, p, required)
        visible = all(pixels[k] >= v for k, v in required.items())
        extra = dict(ik=supports.reach(p, raw["xpos"][-1]))
    objects = report["objects"]
    drift = {n: r["peak_displacement_m"] * 1000 for n, r in objects.items()}
    return dict(
        accepted=report["passed"] and visible,
        static=report,
        visible=visible,
        pixels=pixels,
        **extra,
        fk=fk,
        mount=mount,
        peak_mm=max(drift.values()),
        worst=max(drift, key=drift.get),
        min_support=min(o["contact_fraction"] for o in objects.values()),
    )


def verify_parent(parent, record):
    if "origin_sha256" in record:
        check(str(parent) == record["selected"]["v01"], "Wrong packaged X5 parent")
        actual = {str(f): factory.checksum(f) for f in parent.rglob("*") if f.is_file()}
        check(actual == record["files"], "Packaged X5 layer or texture changed")
    for file in (
        "scene/ready.usdc",
        "scene/initial.npz",
        "scene/calibration.json",
        "scene/bodies.json",
        "scene/assets.json",
        "scene/physics_spec.json",
        "real/config.json",
        "scene_spec.json",
    ):
        check(
            record["files"][str(parent / file)] == factory.checksum(parent / file),
            "Parent mismatch " + file,
        )


def run(spec, manifest, folder, gpus):
    start = time.monotonic()
    req = read(spec)
    keys = req["surfaces"]
    check(
        req["task"] == "apple_transfer"
        and req["through"] == "scene"
        and keys
        and len(keys) == len(set(keys)),
        "Bad request",
    )
    check(
        set(keys) <= (set(factory.designs()) - {"x5_stand"}) | {"walnut"},
        "Unknown support",
    )
    folder = folder.resolve()
    folder.mkdir(parents=True)
    (folder / "work").mkdir()
    manifest = manifest.resolve()
    parent = Path(read(manifest)["selected"][req["parent"]])
    record = read(manifest)
    check(record["profile"] == "robodojo_dual_x5", "Wrong profile")
    verify_parent(parent, record)
    write(folder / "request.json", dict(req, source=str(manifest), gpus=gpus))
    status(folder, "assets")
    paths = {}
    assets = {}
    for name in [k for k in keys if k != "walnut"]:
        record = factory.build(folder, name)
        path = factory.install(record)
        paths[name] = path
        item = factory.inspect(path)
        assets[name] = dict(record, path=str(path), build_s=item["seconds"])
    write(folder / "assets.json", assets)
    status(folder, "scenes", keys=keys)

    def worker(i):
        for key in keys[i :: len(gpus)]:
            p = folder / key
            tick = time.monotonic()
            try:
                poses = {**req["poses"], **req.get("overrides", {}).get(key, {})}
                supports.prepare(
                    parent,
                    p,
                    key,
                    paths,
                    poses,
                    req.get("stand_height_m", stand.NOMINAL),
                )
                setup = time.monotonic() - tick
                status(p, "checking", gpu=gpus[i])
                report = kit(p, "audit", gpus[i], "support_audit.py")
                t = time.monotonic()
                row = audit(p)
                write(p / "scene/settle/validation.json", row)
                times = dict(
                    prepare=setup,
                    **report["times"],
                    validation=time.monotonic() - t,
                    wall=time.monotonic() - tick,
                )
                write(p / "cost.json", times)
                if row["accepted"]:
                    (p / "scene/candidate.usdc").rename(p / "scene/ready.usdc")
                status(
                    p,
                    "accepted" if row["accepted"] else "rejected",
                    peak_mm=row["peak_mm"],
                    pixels=row["pixels"],
                )
            except Exception as exc:
                import traceback

                traceback.print_exc()
                p.mkdir(exist_ok=True)
                status(p, "error", reason=str(exc))

    with ThreadPoolExecutor(max_workers=len(gpus)) as pool:
        list(pool.map(worker, range(len(gpus))))
    write(folder / "runtime.json", dict(wall=time.monotonic() - start))
    states = {key: read(folder / key / "status.json")["stage"] for key in keys}
    status(folder, "checked", cases=states)
    if not all(v == "accepted" for v in states.values()):
        raise ValueError(states)
    return verify(folder, create=True)


def verify(folder, create=False):
    folder = folder.resolve()
    req = read(folder / "request.json")
    keys = req["surfaces"]
    source = read(Path(req["source"]))
    parent = Path(source["selected"][req["parent"]])
    verify_parent(parent, source)
    rows = {}
    for k in keys:
        p = folder / k
        check(
            read(p / "support.json")["parent"] == str(parent),
            "Parent reference mismatch",
        )
        row = audit(p)
        check(
            row["accepted"] and read(p / "scene/settle/validation.json") == row,
            "Unverified " + k,
        )
        check((p / "scene/ready.usdc").is_file(), "Missing USD")
        cost = read(p / "cost.json")
        rows[k] = dict(
            peak_mm=row["peak_mm"],
            min_support=row["min_support"],
            worst=row["worst"],
            arm=row["ik"]["side"],
            pixels=row["pixels"],
            cost=cost,
            panels=[s["z"] for s in read(p / "support.json")["panels"]],
        )
    files = ["assets.json", "request.json", "runtime.json"]
    for k in keys:
        for f in (folder / k).rglob("*"):
            if f.is_file() and "work" not in f.relative_to(folder).parts:
                files.append(str(f.relative_to(folder)))
    doc = dict(
        through="scene",
        accepted=keys,
        results=rows,
        assets=read(folder / "assets.json"),
        wall=read(folder / "runtime.json")["wall"],
        files=digest(folder, files),
    )
    if create:
        write(folder / "collection.json", doc)
        for name, item in doc["assets"].items():
            path = Path(item["path"])
            if not item["hit"] or read(path / "status.json")["state"] == "built":
                example = (
                    next(k for k in keys if k != "walnut")
                    if name == "x5_stand"
                    else name
                )
                write(
                    path / "status.json",
                    dict(state="scene_verified", example=str(folder / example)),
                )
        status(folder, "scene", accepted=keys)
    else:
        check(read(folder / "collection.json") == doc, "Evidence changed")
    return dict(accepted=keys, wall=doc["wall"])
