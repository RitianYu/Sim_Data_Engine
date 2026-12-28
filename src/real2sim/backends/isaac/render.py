"""Offline Path Tracing from measured states only. One process owns an explicit frame range."""

import json
import sys
import time
from pathlib import Path

from kit import SLOT, reader, rgb8, settings, start

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
root = Path(sys.argv[1])
begin, end = map(int, sys.argv[2:4])
trace = root / "physics/trajectory_25hz.npz"
if not json.loads((root / "physics/validation.json").read_text())["task_pass"]:
    raise ValueError("Rejected trajectory")
app = start("PathTracing")
try:
    import omni.replicator.core as rep
    import omni.usd
    from PIL import Image
    from visual import get_data, make, pose

    scene = root / "scene"
    data = get_data(scene, trace)
    if not 0 <= begin < end <= len(data[2]["t"]):
        raise ValueError("Invalid range")
    stage = omni.usd.get_context().get_stage()
    ops, cameras = make(stage, scene, data)
    if begin == 0:
        if not stage.GetRootLayer().Export(str(scene / "visual.usdc")):
            raise IOError("USD export failed")
    rep.orchestrator.set_capture_on_play(False)
    readers = [reader(path, tuple(data[1]["size_wh"])) for path in cameras.values()]

    def shot():
        rep.orchestrator.step(delta_time=0.0, pause_timeline=True, rt_subframes=1)
        return [rgb8(a) for _, a in readers]

    info = settings("PathTracing", 16, True)
    for _ in range(8):
        app.update()
    for _ in range(5):
        shot()
    import carb

    result = {key: carb.settings.get_settings().get(key) for key in info}
    if (
        result["/rtx/rendermode"] != "PathTracing"
        or result["/rtx/pathtracing/spp"] != 16
        or result["/rtx/pathtracing/maxBounces"] != 6
        or result["/rtx/pathtracing/totalSpp"] != 16
        or result["/rtx/pathtracing/clampSpp"] != 0
    ):
        raise RuntimeError(result)
    print("SETTINGS", result, flush=True)
    rows = []
    for i in range(begin, end):
        a = time.perf_counter()
        err = pose(stage, data, ops, cameras, i)
        images = shot()
        means = []
        for cam, image in zip(cameras, images, strict=True):
            if image.shape != (480, 640, 3) or image.std() < 3:
                raise ValueError(f"Invalid RGB {cam} {i}")
            name = root / "rgb" / cam / f"{i:04}.png"
            partial = name.with_suffix(".tmp")
            Image.fromarray(image).save(partial, format="PNG", compress_level=1)
            partial.replace(name)
            means.append(round(float(image.mean()), 2))
        rows.append(
            dict(
                index=i,
                step=int(data[2]["step"][i]),
                seconds=time.perf_counter() - a,
                camera_error=err,
                mean=means,
            )
        )
        print("FRAME", i, rows[-1], flush=True)
    (SLOT / "complete.json").write_text(
        json.dumps(dict(settings=result, frames=rows), indent=2)
    )
finally:
    app.close()
