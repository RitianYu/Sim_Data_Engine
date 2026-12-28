"""Bake measured native X5 poses into camera snapshots and a reusable initial USD layer."""

from pathlib import Path
import sys, os, json, traceback
from kit import SLOT, start, settings, reader, rgb8

root = Path(sys.argv[1])
keys = sys.argv[2:]
source = Path((root / "source").read_text().strip())
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
app = start("PathTracing")


def generate(k, backend):
    case = root / k
    data = case / backend
    names = json.loads((source / k / "scene/bodies.json").read_text())
    cfg = json.loads((data / "config.json").read_text())
    raw = dict(np.load(data / "states.npz"))
    if backend == "real":
        initial = dict(np.load(source / k / "scene/initial.npz"))
        initial.update(qpos=raw["qpos"][:1], ctrl=raw["ctrl"][:1])
        initial["xpos"][:, 2:20] = raw["xpos"][:1, 2:20]
        initial["xquat"][:, 2:20] = raw["xquat"][:1, 2:20]
        # Keep the exact original prop poses in the untouched source sublayer.
        scene = case / "scene"
        scene.mkdir(exist_ok=True)
        target = scene / "candidate.usdc"
        if target.exists():
            raise FileExistsError(target)
        st = Usd.Stage.CreateNew(str(target))
        G.SetStageUpAxis(st, "Z")
        G.SetStageMetersPerUnit(st, 1.0)
        st.GetRootLayer().subLayerPaths = [str(data / "native.usdc")]
        author(st, initial, cfg, names, 0, True)
        st.GetRootLayer().Save()
        check = Usd.Stage.Open(str(target))
        if len([p for p in check.Traverse() if p.HasAPI(P.ArticulationRootAPI)]) != 2:
            raise ValueError("bad scene")
    stage.GetRootLayer().subLayerPaths = [str(data / "native.usdc")]
    stage.Load()
    return raw, cfg, names


def review():
    global stage
    stage = omni.usd.get_context().get_stage()
    G.SetStageUpAxis(stage, "Z")
    G.SetStageMetersPerUnit(stage, 1.0)
    rep.orchestrator.set_capture_on_play(False)
    streams = {}
    report = {}
    for key in keys:
        for side in ["real", "dojo"]:
            print("BEGIN", key, side, flush=True)
            a, cfg, names = generate(key, side)
            cams = cfg["cameras"]
            if not streams:
                streams = {k: reader(v["path"], (640, 480)) for k, v in cams.items()}
                seg = rep.AnnotatorRegistry.get_annotator(
                    "instance_id_segmentation", init_params={"colorize": False}
                )
                seg.attach([streams["cam_head"][0]])
                desired = settings("PathTracing", 16, True)
            dst = root / key / side / "preview"
            dst.mkdir()
            results = {}
            for step in [1500, 2650, 2840]:
                author(stage, a, cfg, names, step, False)
                refs = a["camera_gl"][step // 10 - 1]
                for i, sensor in enumerate(cams.values()):
                    actual = view(stage, sensor["path"])
                    if abs(actual - refs[i]).max() > 1e-5:
                        raise ValueError(("camera", i, actual, refs[i]))
                for _ in range(4 if not report else 3):
                    rep.orchestrator.step(
                        delta_time=0.0, pause_timeline=True, rt_subframes=1
                    )
                if any(
                    carb.settings.get_settings().get(k) != v for k, v in desired.items()
                ):
                    raise ValueError("Path tracing settings mismatch")
                if omni.usd.get_context().get_stage_loading_status()[2]:
                    raise ValueError("Pending layers")
                for n, (rp, reader_) in streams.items():
                    im = rgb8(reader_)
                    if im.shape != (480, 640, 3) or im.std() < 5:
                        raise ValueError("Invalid camera")
                    Image.fromarray(im).save(dst / f"{step}-{n}.png", compress_level=2)
                if step == 1500:
                    item = seg.get_data()
                    labels = item["info"]["idToLabels"]
                    ids = item["data"].astype(np.uint32)
                    np.savez_compressed(dst / "instances.npz", ids=ids)
                    (dst / "labels.json").write_text(json.dumps(labels))
                results[str(step)] = refs.tolist()
                report[key + "-" + side] = step
                print("IMAGE", key, side, step, flush=True)
            (dst / "capture.json").write_text(
                json.dumps(dict(settings=desired, poses=results))
            )
    (SLOT / "complete.json").write_text(json.dumps(report))


try:
    import numpy as np, omni.usd, omni.replicator.core as rep, carb
    from PIL import Image
    from pxr import Usd, UsdGeom as G, UsdPhysics as P
    from pose_usd import author, view

    review()
except BaseException:
    traceback.print_exc()
    sys.stderr.flush()
    os._exit(1)
sys.stdout.flush()
os._exit(0)
