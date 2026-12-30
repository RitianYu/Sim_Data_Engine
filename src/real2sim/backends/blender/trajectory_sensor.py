"""Apply the calibrated VTT camera once per independent linear BGR frame."""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "third_party/vtt"))
from camera import expose


def main(out, shard):
    cv2.setNumThreads(4)
    cameras = json.loads((out / "calibration.json").read_text())["camera_order"]
    for i in json.loads((shard / "indices.json").read_text()):
        dst = out / "rgb" / f"{i:04d}"
        frame = json.loads((dst / "frame.json").read_text())
        for j, name in enumerate(cameras):
            path = shard / f"{i:04d}-{name}.exr"
            raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
            if (
                raw is None
                or raw.shape != (480, 640, 3)
                or raw.dtype != np.float32
                or not np.isfinite(raw).all()
            ):
                raise ValueError(f"Bad linear frame {path}")
            image = expose(
                raw * 2 ** frame["settings"]["ev"], calibrated=True, seed=41 + 3 * i + j
            )
            if image.std() <= 4 or not cv2.imwrite(
                str(dst / f"{name}.png"), image, [cv2.IMWRITE_PNG_COMPRESSION, 2]
            ):
                raise ValueError(f"Invalid RGB output at {path}")
        print("PNG", i, flush=True)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
