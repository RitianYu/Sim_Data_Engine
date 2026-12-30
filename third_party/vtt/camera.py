# Approximate a small-sensor camera at indoor sensitivity.
# Provenance and license: ORIGIN.txt and LICENSE in this directory.
import sys

import cv2
import numpy as np


def expose(src, *, calibrated=False, seed=41):
    """Return 8-bit BGR. A calibrated X5 keeps its pinhole grid and native size."""
    h, w = src.shape[:2]
    scale = w / 1536
    rng = np.random.default_rng(seed)

    def blur(img, s):
        return cv2.GaussianBlur(img, (0, 0), max(scale * s, 0.22))

    y, x = np.mgrid[0:h, 0:w].astype("f")
    x -= w * 0.508
    y -= h * 0.479
    r = (x * x + y * y) / (w * w * 0.39)
    # gentle veiling from bright edges and lens falloff
    c = src[:, :, :3].clip(0, 16)
    c += (
        blur(np.minimum(c, 4), 3.2) * 0.013
        + blur(np.minimum(c, 6), 13) * 0.011
        + 0.0012
    )
    c *= (1 - 0.313 * r + 0.022 * r * r)[:, :, None]
    if calibrated:
        lens = c
    else:
        # lateral chromatic aberration and optical distortion
        lens = np.zeros_like(c)
        for j, dc in enumerate([0.00104, 0, -0.000704]):
            d = 0.9769 + 0.024 * r + dc * (0.91 + r * 0.25)
            lens[:, :, j] = cv2.remap(
                c[:, :, j],
                x * d + w * 0.508,
                y * d + h * 0.479,
                cv2.INTER_CUBIC,
                borderMode=cv2.BORDER_REPLICATE,
            )
    c = blur(lens, 0.472)
    c += (blur(c, 0.94) - c) * (0.71 * r * r)[:, :, None]
    c *= 1.364
    c *= np.asarray([1.012, 1, 1.024], "f")
    ccshape = (w, h) if calibrated else (1536, round(1536 * h / w))
    c = cv2.GaussianBlur(c, (0, 0), 0.35)
    # Form the CFA image with realistic sample noise
    lum = (c[:, :, 0] * 0.122 + c[:, :, 1] * 0.631 + c[:, :, 2] * 0.247)[:, :, None]
    color = 0.82 * c + 0.18 * lum
    wb = np.array([1.81, 1.0, 1.623], "f")
    color /= wb * 1.45
    raw = color[:, :, 1].copy()
    raw[::2, ::2] = color[::2, ::2, 0]
    raw[1::2, 1::2] = color[1::2, 1::2, 2]
    raw = raw + rng.standard_normal((h, w), dtype="f") * np.sqrt(
        0.0000019 + np.maximum(raw, 0) / 6180.0
    )
    raw += rng.standard_normal((h, 1), dtype="f") * 0.00061
    raw = np.uint16(4095 * np.clip(raw - 0.0029, 0, 1))
    bgr = cv2.cvtColor(raw, cv2.COLOR_BayerRG2BGR_EA).astype("f") * wb / 4095.0 * 1.45
    bgr = np.where(bgr > 1.385, 1.385 + (bgr - 1.385) * 0.117, bgr)
    # weak chroma noise reduction, edge detail from luminance
    lum = (bgr[:, :, 0] * 0.122 + bgr[:, :, 1] * 0.631 + bgr[:, :, 2] * 0.247)[
        :, :, None
    ]
    chroma = bgr - lum
    c = lum + 0.724 * cv2.GaussianBlur(chroma, (0, 0), 1.49) + 0.537 * chroma
    c = np.maximum(c, 0)
    # in-camera curve
    base = 0.594
    c = np.minimum(c, base) + np.maximum(c - base, 0) / (
        1 + 1.212 * np.maximum(c - base, 0)
    )
    c = 4.1 + 254.6 * (c**0.513)
    c = cv2.resize(np.clip(c, 0, 255), ccshape, interpolation=cv2.INTER_AREA)
    scale = ccshape[0] / 1536
    details = c - blur(c, 1.19)
    c += 0.724 * details + 0.167 * (c - blur(c, 2.94))
    return np.rint(c.clip(0, 255)).astype("uint8")


if __name__ == "__main__":
    cv2.setNumThreads(6)
    if not cv2.imwrite(sys.argv[2], expose(np.load(sys.argv[1]))):
        raise OSError("PNG could not be saved")
