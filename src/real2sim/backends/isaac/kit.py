import os
import sys
from pathlib import Path

SLOT = Path(os.environ["SLOT"])


def start(mode):
    from isaacsim import SimulationApp

    print("IS", sys.executable, mode, os.environ["GPU"], flush=True)
    scratch = Path(os.environ["R2S_ISAAC_SCRATCH"])
    args = [
        "--portable",
        "--portable-root",
        str(scratch / "kit"),
        f"--/UJITSO/datastore/localCachePath={scratch}/mesh",
        "--/renderer/multiGpu/enabled=false",
        "--/app/asyncRendering=false",
        "--/app/asyncRenderingLowLatency=false",
        "--/app/extensions/registryEnabled=false",
        "--/app/runLoops/main/rateLimitEnabled=false",
    ]
    return SimulationApp(
        dict(
            headless=True,
            width=640,
            height=480,
            window_width=640,
            window_height=480,
            multi_gpu=False,
            active_gpu=int(os.environ["GPU"]),
            physics_gpu=0,
            renderer=mode,
            samples_per_pixel_per_frame=1,
            denoiser=False,
            max_bounces=6,
            disable_viewport_updates=True,
            extra_args=args,
        )
    )


def settings(mode, n, denoise=False):
    import carb

    s = carb.settings.get_settings()
    keys = {
        "/rtx/pathtracing/clampSpp": 0,
        "/rtx/rendermode": mode,
        "/rtx/pathtracing/spp": n,
        "/rtx/pathtracing/totalSpp": n,
        "/rtx/pathtracing/optixDenoiser/enabled": denoise,
        "/rtx/pathtracing/maxBounces": 6,
        "/rtx/post/motionblur/enabled": False,
        "/rtx/post/dlss/execMode": 2,
    }
    for k, v in keys.items():
        s.set(k, v)
    return {k: s.get(k) for k in keys}


def reader(path, wh):
    import omni.replicator.core as rep

    rp = rep.create.render_product(path, wh)
    rgb = rep.AnnotatorRegistry.get_annotator("rgb")
    rgb.attach([rp])
    return rp, rgb


def rgb8(r):
    import numpy as np

    im = np.asarray(r.get_data())
    if im.ndim != 3:
        raise ValueError(("bad image shape", im.shape))
    return np.ascontiguousarray(im[:, :, :3]).copy()
