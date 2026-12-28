"""Render static diagnostic poses in a detached render stage, with calibrated sensors."""

import json

import numpy as np
from kit import rgb8
from PIL import Image
from pose_usd import author, view

from real2sim.scenes.inspection import snapshot


def capture(st, raw, cal, names, meta, out, streams, settings):
    import carb
    import omni.replicator.core as rep
    import omni.usd

    for label, angles in meta.get("inspection_poses", {}).items():
        state = snapshot(raw, cal, names, angles)
        author(st, state, {}, names, 0, False)
        refs = state["T_world_base"][0] @ state["T_base_camera"][0] @ cal["T_cv_gl"]
        paths = [meta["cameras"][k]["path"] for k in cal["camera_order"]]
        cams = [view(st, path) for path in paths]
        if not np.allclose(cams, refs, atol=1e-5, rtol=0):
            raise ValueError("Diagnostic camera mismatch " + label)
        for i in range(4):
            rep.orchestrator.step(delta_time=0.0, pause_timeline=True, rt_subframes=1)
        if omni.usd.get_context().get_stage_loading_status()[2] or any(
            carb.settings.get_settings().get(k) != v for k, v in settings.items()
        ):
            raise RuntimeError("Render not ready for " + label)
        dest = out / "inspection" / label
        dest.mkdir(parents=True)
        for k in cal["camera_order"]:
            image = rgb8(streams[k][1])
            if image.std() < 5 or image.shape != (480, 640, 3):
                raise ValueError("Invalid sensor image " + k)
            Image.fromarray(image).save(dest / (k + ".png"))
        (dest / "capture.json").write_text(
            json.dumps(
                {
                    "source": "inspection_fk",
                    "task_verified": False,
                    "qpos": state["qpos"][0].tolist(),
                    "T_world_gl": np.array(cams).tolist(),
                    "settings": settings,
                    "camera_order": cal["camera_order"],
                }
            )
        )
        print("INSPECTION", label, flush=True)
