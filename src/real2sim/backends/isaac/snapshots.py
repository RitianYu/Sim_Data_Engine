"""Static Path Tracing of the verified USD in an ephemeral overlay, at rest and at initial pose."""

import json, sys, time, traceback
from pathlib import Path
from kit import SLOT, start, settings, reader, rgb8

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
folder, source = map(Path, sys.argv[1:3])
scene = folder / "scene"
views = json.loads((source / "preview/settings.json").read_text())["images"]
app = start("PathTracing")
try:
    import numpy as np
    import omni.usd, omni.replicator.core as rep, carb
    from pxr import Usd, UsdGeom as G, UsdPhysics as P, Gf
    from PIL import Image
    from visual import matrix, matrices
    from real2sim.backends.isaac import native

    stage = omni.usd.get_context().get_stage()
    G.SetStageMetersPerUnit(stage, 1.0)
    G.SetStageUpAxis(stage, G.Tokens.z)
    stage.GetRootLayer().subLayerPaths.append(str(scene / "ready.usdc"))
    stage.Load()
    bindings = {
        p.GetName(): str(p.GetPath())
        for p in stage.Traverse()
        if p.HasAPI(P.RigidBodyAPI)
    }
    names = json.loads((scene / "bodies.json").read_text())
    if set(bindings) != set(names[2:]):
        raise ValueError("Bad USD rigid bodies")
    info = native.inspect(stage, scene, bindings)
    cams = {
        name: parent + "/" + name
        for name, parent in zip(
            json.loads((scene / "calibration.json").read_text())["camera_order"],
            ["/Kitchen/x5_base", bindings["left_link6"], bindings["right_link6"]],
            strict=True,
        )
    }
    print("SENSORS", cams, flush=True)
    if set(cams) != {k for k, v in views.items() if v["role"] == "sensor"}:
        raise ValueError(("Sensor mismatch", cams))
    for key, row in views.items():
        if row["role"] == "design":
            path = "/Inspection/" + key
            w, h = row["size_wh"]
            cam = G.Camera.Define(stage, path)
            cam.AddTransformOp().Set(matrix(row["world_from_camera_gl"]))
            cam.CreateFocalLengthAttr(row["lens_mm"])
            cam.CreateHorizontalApertureAttr(36.0)
            cam.CreateVerticalApertureAttr(36.0 * h / w)
            cam.CreateClippingRangeAttr(Gf.Vec2f(0.01, 50))
            cam.CreateFStopAttr(0.0)
            cams[key] = path

    def verify():
        errors = {}
        for key, path in cams.items():
            obj = G.Camera.Get(stage, path)
            mat = np.array(obj.ComputeLocalToWorldTransform(Usd.TimeCode.Default())).T
            row = views[key]
            w, h = row["size_wh"]
            f = obj.GetFocalLengthAttr().Get()
            errors[key] = float(
                max(
                    abs(mat - np.array(row["world_from_camera_gl"])).max(),
                    abs(
                        f / obj.GetHorizontalApertureAttr().Get() - row["lens_mm"] / 36
                    ),
                    abs(
                        f / obj.GetVerticalApertureAttr().Get()
                        - row["lens_mm"] * w / (36 * h)
                    ),
                )
            )
            if errors[key] > 0.00001:
                raise ValueError(("Bad viewpoint", key, errors[key]))
        return errors

    errors = verify()
    rep.orchestrator.set_capture_on_play(False)
    streams = {k: reader(path, tuple(views[k]["size_wh"])) for k, path in cams.items()}
    desired = settings("PathTracing", 16, True)
    for _ in range(2):
        app.update()
    rows = []

    def capture(label, n):
        dest = SLOT / label
        dest.mkdir()
        start = time.perf_counter()
        for j in range(n):
            rep.orchestrator.step(delta_time=0.0, pause_timeline=True, rt_subframes=1)
            print("ITER", label, j, flush=True)
        loads = omni.usd.get_context().get_stage_loading_status()
        if loads[2] != 0:
            raise RuntimeError(("Pending assets", loads))
        err = verify()
        applied = {k: carb.settings.get_settings().get(k) for k in desired}
        if (
            applied != desired
            or applied["/rtx/rendermode"] != "PathTracing"
            or applied["/rtx/pathtracing/spp"] != 16
            or applied["/rtx/pathtracing/maxBounces"] != 6
            or applied["/rtx/pathtracing/totalSpp"] != 16
            or applied["/rtx/pathtracing/clampSpp"] != 0
        ):
            raise RuntimeError(applied)
        for key, (_, r) in streams.items():
            im = rgb8(r)
            if list(im.shape[:2][::-1]) != views[key]["size_wh"] or im.std() < 3:
                raise ValueError(("Invalid frame", key, im.shape))
            Image.fromarray(im).save(dest / (key + ".png"), compress_level=2)
            rows.append(
                dict(label=label, key=key, error=err[key], mean=float(im.mean()))
            )
        print("CAPTURE", label, time.perf_counter() - start, flush=True)

    capture("initial", 4)
    raw = np.load(scene / "settle/raw.npz")
    for name, M in zip(names, matrices(raw, -1)):
        if name not in bindings or not bindings[name].startswith("/Props/"):
            continue
        prim = G.Xformable(stage.GetPrimAtPath(bindings[name]))
        prim.MakeMatrixXform().Set(matrix(M))
    capture("settled", 3)
    (SLOT / "complete.json").write_text(
        json.dumps(
            dict(settings=desired, native=info, frames=rows, reference=str(source)),
            indent=2,
        )
    )
except BaseException:
    traceback.print_exc()
    raise
finally:
    app.close()
