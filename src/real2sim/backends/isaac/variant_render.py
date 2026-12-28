"""Same five views of a parent and its independently settled layout proposals."""

import json, sys, time, traceback
from pathlib import Path
from kit import SLOT, start, reader, rgb8, settings

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


def verify(stage, folder, streams):
    scene = folder / "scene"
    cfg = read(scene / "calibration.json")
    names = read(scene / "bodies.json")
    initial = matrices(dict(np.load(scene / "initial.npz")), 0)

    def transform(path):
        return np.array(
            G.Xformable(stage.GetPrimAtPath(path)).ComputeLocalToWorldTransform(
                Usd.TimeCode.Default()
            )
        ).T

    for i, name in enumerate(names[20:], 20):
        delta = abs(initial[i] - transform("/Props/" + name))
        if delta[:3, 3].max() > 1e-6 or delta[:3, :3].max() > 1e-5:
            raise ValueError("Wrong render state " + name)
    report = {}
    for name, (path, size) in streams.items():
        T = transform(path)
        cam = G.Camera.Get(stage, path)
        fx = (
            cam.GetFocalLengthAttr().Get()
            * size[0]
            / cam.GetHorizontalApertureAttr().Get()
        )
        fy = (
            cam.GetFocalLengthAttr().Get()
            * size[1]
            / cam.GetVerticalApertureAttr().Get()
        )
        report[name] = dict(size_wh=size, T_world_gl=T.tolist(), fx=fx, fy=fy)
        if name not in cfg["camera_order"]:
            continue
        j = cfg["camera_order"].index(name)
        body = names.index(["x5_base", "left_link6", "right_link6"][j])
        rel = cfg["T_base_head_cv"] if j == 0 else cfg["T_link6_wrist_cv"][j - 1]
        ref = initial[body] @ rel @ np.array(cfg["T_cv_gl"])
        K = cfg["K"][j]
        if (
            abs(T - ref).max() > 1e-5
            or max(abs(fx - K[0][0]), abs(fy - K[1][1])) > 0.001
        ):
            raise ValueError("Camera mismatch " + name)
    return report


def capture(folder, out, key, first):
    start = time.monotonic()
    if not first:
        stage.GetRootLayer().subLayerPaths = [str(folder / "scene/candidate.usdc")]
    stage.Load()
    cameras = verify(stage, folder, paths)
    for j in range(4 if first else 3):
        rep.orchestrator.step(delta_time=0.0, pause_timeline=True, rt_subframes=1)
        print("ITER", key, j, flush=True)
    applied = {k: carb.settings.get_settings().get(k) for k in desired}
    if applied != desired or omni.usd.get_context().get_stage_loading_status()[2] != 0:
        raise ValueError("Unstable renderer")
    result = mask.get_data()
    labels = result["info"]["idToLabels"]
    pixels = result["data"].astype(np.uint32)
    if pixels.shape != (480, 640):
        raise ValueError("Wrong head mask shape")
    out.mkdir()
    np.savez_compressed(out / "instances.npz", ids=pixels)
    for name, (_, r) in streams.items():
        im = rgb8(r)
        if im.shape[:2][::-1] != paths[name][1] or im.std() < 5:
            raise ValueError("Bad camera " + name)
        Image.fromarray(im).save(out / (name + ".png"), compress_level=2)
    runtime = time.monotonic() - start
    (out / "capture.json").write_text(
        json.dumps(
            dict(labels=labels, settings=applied, cameras=cameras, seconds=runtime),
            indent=2,
        )
    )
    print("IMAGE", key, round(runtime, 2), flush=True)
    return runtime


def read(p):
    return json.loads(p.read_text())


root, parent = map(Path, sys.argv[1:3])
app = start("PathTracing")
try:
    import numpy as np, omni.usd, omni.replicator.core as rep, carb
    from pxr import Usd, UsdGeom as G
    from PIL import Image
    from inspection import design
    from visual import matrices

    stage = omni.usd.get_context().get_stage()
    G.SetStageMetersPerUnit(stage, 1.0)
    G.SetStageUpAxis(stage, G.Tokens.z)
    keys = sys.argv[3:]
    base = keys[0] == "base"
    stage.GetRootLayer().subLayerPaths = [
        str(
            parent / "scene/ready.usdc"
            if base
            else root / keys[0] / "scene/candidate.usdc"
        )
    ]
    stage.Load()
    paths = {"cam_head": ("/Kitchen/x5_base/cam_head", (640, 480))}
    for side in ("left", "right"):
        name = f"cam_{side}_wrist"
        paths[name] = (f"/Robot/{side}/{side}_link6/{name}", (640, 480))
    paths["room"] = design(stage, "room", [0, 0.09, 0.916], [-0.045, -2.05, 2.17], 37.0)
    paths["top"] = design(stage, "top", [0.0, 0.0, 0.73], [0.0, 0.0, 2.95], 42.0)
    rep.orchestrator.set_capture_on_play(False)
    streams = {k: reader(*v) for k, v in paths.items()}
    mask = rep.AnnotatorRegistry.get_annotator(
        "instance_id_segmentation", init_params={"colorize": False}
    )
    mask.attach([streams["cam_head"][0]])
    desired = settings("PathTracing", 16, True)
    elapsed = {}
    for i, key in enumerate(keys):
        print("BEGIN", key, flush=True)
        elapsed[key] = capture(
            parent if key == "base" else root / key, root / key / "preview", key, i == 0
        )
    (SLOT / "complete.json").write_text(json.dumps(elapsed))
except BaseException:
    traceback.print_exc()
    raise
finally:
    app.close()
