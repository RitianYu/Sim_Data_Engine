"""Map linear Cycles EXR to display pixels without modifying the image geometry."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "third_party/vtt"))
from camera import expose

cv2.setNumThreads(3)
out = Path(sys.argv[1])
plan = json.loads((out / "plan.json").read_text())
work = out / "work"
for i, view in enumerate(plan["frames"]):
    path = work / f"{i}.exr"
    meta = json.loads(path.with_suffix(".json").read_text())
    linear = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    w, h = meta["size"]
    if (linear is None or linear.shape != (h, w, 3) or linear.dtype != np.float32
            or not np.isfinite(linear).all() or meta["key"] != view["key"]):
        raise ValueError(f"Invalid EXR: {path}")
    if not plan.get("movie") and not plan["draft"]:
        linear = cv2.resize(linear, (1536, round(1536*h/w)), interpolation=cv2.INTER_AREA)
    # Integrate independent sensor draws at one shutter instant. No spatial
    # filtering, cross-frame blending, masks or source photographs.
    linear *= plan["exposure_gain"]
    count = plan.get("sensor_exposures", 1)
    total = np.zeros_like(linear, dtype=np.uint16)
    for sample in range(count):
        seed = 41 + view["frame"] + sample * 1000003
        total += expose(linear, calibrated=True, seed=seed)
    rgb = np.rint(total.astype(np.float32) / count).astype(np.uint8)
    if rgb.std() <= 4 or not cv2.imwrite(str(path.with_suffix(".png")), rgb,
                                         [cv2.IMWRITE_PNG_COMPRESSION, 2]):
        raise ValueError(f"Invalid exposure: {path}")
    print("VTT", view["key"], flush=True)
