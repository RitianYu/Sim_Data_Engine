"""A deterministic compact-camera model for scene-linear EXR previews.

Independent Real2Sim implementation inspired by the visual-turing-test table study.
This is a display transform only. Never process calibrated X5 images here.
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(3)


def optics(linear):
    h, w = linear.shape[:2]
    y, x = np.indices((h, w), dtype=np.float32)
    cx, cy = 0.502 * w, 0.494 * h
    u, v = x - cx, y - cy
    r2 = (u * u + v * v) * 4 / float(w * w + h * h)
    # Keep the framing and resolution of the source.
    image = np.clip(linear, 0.0, 10.0)
    spread = cv2.GaussianBlur(image.clip(0, 4), (0, 0), max(1.0, w * 0.006))
    image = (0.986 * image + 0.014 * spread + 0.00072) * (1.0 - 0.225 * r2[..., None])
    for c, color_offset in enumerate([0.00076, 0.0, -0.00056]):
        stretch = 0.987 + 0.013 * r2 + color_offset
        image[..., c] = cv2.remap(
            image[..., c],
            (cx + stretch * u).astype(np.float32),
            (cy + stretch * v).astype(np.float32),
            cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REFLECT_101,
        )
    center = cv2.GaussianBlur(image, (0, 0), 0.53)
    edges = cv2.GaussianBlur(image, (0, 0), 1.21)
    return center + (edges - center) * (0.61 * r2 * r2)[..., None]


def sensor(bgr, seed):
    # RGGB mosaic with a 12 bit ADC, fixed pattern and photon shot noise.
    rng = np.random.default_rng(seed)
    gains = np.array([1.68, 1.0, 1.53], np.float32)
    filtered = bgr.clip(0, 3) / (1.75 * gains)
    raw = filtered[..., 1].copy()
    raw[::2, ::2] = filtered[::2, ::2, 2]
    raw[1::2, 1::2] = filtered[1::2, 1::2, 0]
    raw += rng.normal(size=raw.shape) * np.sqrt(raw / 7800.0 + 0.0000012)
    raw += rng.normal(scale=0.00048, size=(len(raw), 1))
    adc = np.rint(4095 * raw.clip(0, 1)).astype(np.uint16)
    decoded = cv2.cvtColor(adc, cv2.COLOR_BayerRGGB2BGR_EA).astype(np.float32)
    return decoded * (1.75 * gains / 4095.0)


def develop(bgr, gain, seed):
    if (
        bgr.ndim != 3
        or bgr.shape[2] != 3
        or not np.isfinite(bgr).all()
        or min(bgr.shape[:2]) < 8
    ):
        raise ValueError("Expected finite BGR input")
    image = sensor(optics(bgr * gain), seed)
    y = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)[..., None]
    color = image - y
    image = y + 0.6 * color + 0.48 * cv2.GaussianBlur(color, (0, 0), 1.55)
    # Shoulder before the display transfer. Limit out-of-gamut channel clipping.
    x = np.maximum(image - 0.0012, 0.0)
    bright = np.maximum(0.0, x - 0.435)
    x = np.minimum(x, 0.435) + bright / (1.0 + 1.55 * bright)
    display = 3.0 + 251.0 * x**0.485
    crisp = display + 0.48 * (display - cv2.GaussianBlur(display, (0, 0), 1.22))
    return np.rint(crisp.clip(0, 255)).astype(np.uint8)


def main(manifest):
    work = json.loads(manifest.read_text())
    print("Camera", sys.executable, cv2.__version__, np.__version__, flush=True)
    for rec in work:
        src = Path(rec["src"])
        if src.suffix != ".exr" or not 0 < rec["gain"] <= 4:
            raise ValueError(src)
        a = cv2.imread(str(src), cv2.IMREAD_UNCHANGED)
        if a is None or a.dtype != np.float32:
            raise ValueError("Missing linear EXR " + str(src))
        im = develop(a, rec["gain"], rec["seed"])
        if im.std() < 5 or not cv2.imwrite(rec["dest"], im):
            raise ValueError("Empty image or write failed " + str(src))
        print(rec["dest"], flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
