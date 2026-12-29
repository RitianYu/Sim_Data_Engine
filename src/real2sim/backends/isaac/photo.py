"""Inspect an immutable released scene with a session-local visual overlay."""

import json
import os
import sys
import traceback
from pathlib import Path

from kit import SLOT, reader, rgb8, settings, start

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


def read(file):
    return json.loads(file.read_text())


def render(out):
    import carb
    import numpy as np
    import omni.replicator.core as rep
    import omni.usd
    from inspection_rgb import capture
    from PIL import Image
    from pose_usd import author, view
    from pxr import Usd
    from pxr import UsdGeom as G

    from real2sim.measure import measured_frames

    cfg = read(out / "study.json")
    parent = Path(cfg["source"])
    scene = parent / "scene"
    meta = read(parent / "support.json")
    cal = read(scene / "calibration.json")
    names = read(scene / "bodies.json")
    raw = dict(np.load(scene / "settle/raw.npz"))
    measured_frames(raw, cal, names)
    stage = omni.usd.get_context().get_stage()
    G.SetStageMetersPerUnit(stage, 1.0)
    G.SetStageUpAxis(stage, "Z")
    stage.GetRootLayer().subLayerPaths = [str(scene / "ready.usdc")]
    stage.Load()
    author(stage, raw, {}, names, -1, False)
    if cfg["variant"] != "base":
        from photo_overlay import apply

        apply(stage, out, read(out / "capture.json"))
    objects = {k: view(stage, "/Props/" + k).tolist() for k in cfg["expected"]}
    refs = raw["T_world_base"][-1, None] @ raw["T_base_camera"][-1] @ cal["T_cv_gl"]
    cameras, streams = {}, {}
    rep.orchestrator.set_capture_on_play(False)
    for i, key in enumerate(cal["camera_order"]):
        path = meta["cameras"][key]["path"]
        T = view(stage, path)
        c = G.Camera.Get(stage, path)
        fx = c.GetFocalLengthAttr().Get() * 640 / c.GetHorizontalApertureAttr().Get()
        if np.max(abs(T - refs[i])) > 1e-5 or abs(fx - cal["K"][i][0][0]) > 0.001:
            raise ValueError("Unmatched calibration " + key)
        cameras[key] = {"T_world_gl": T.tolist(), "fx": fx}
        streams[key] = reader(path, (640, 480))
    desired = settings("PathTracing", 16, True)
    if (
        desired["/rtx/pathtracing/spp"] != 16
        or desired["/rtx/pathtracing/maxBounces"] != 6
    ):
        raise RuntimeError(desired)
    preview = out / "preview"
    preview.mkdir()
    for step in range(8):
        rep.orchestrator.step(delta_time=0.0, pause_timeline=True, rt_subframes=1)
        print("STEP", step, flush=True)
    if omni.usd.get_context().get_stage_loading_status()[2] or any(
        carb.settings.get_settings().get(k) != v for k, v in desired.items()
    ):
        raise RuntimeError("Unstable settings or incomplete scene")
    for key, (_, sensor) in streams.items():
        img = rgb8(sensor)
        if img.shape != (480, 640, 3) or img.std() < 5:
            raise ValueError("Empty image " + key)
        Image.fromarray(img).save(preview / (key + ".png"))
    version = (
        Path(sys.executable).parents[1]
        / "lib/python3.11/site-packages/isaacsim/VERSION"
    )
    report = {
        "cameras": cameras,
        "settings": desired,
        "objects": objects,
        "task_verified": False,
        "isaac": version.read_text().strip(),
        "usd": Usd.GetVersion(),
        "numpy": np.__version__,
    }
    (preview / "capture.json").write_text(json.dumps(report, indent=2))
    capture(stage, raw, cal, names, meta, preview, streams, desired)
    stage.GetRootLayer().Export(str(out / "visual_only.usda"))
    (SLOT / "complete.json").write_text(
        json.dumps({"poses": list(meta["inspection_poses"])})
    )


app = start("PathTracing")
try:
    render(Path(sys.argv[1]))
except BaseException:  # noqa: BLE001 - log and force a nonzero exit before Kit teardown
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
os._exit(0)
