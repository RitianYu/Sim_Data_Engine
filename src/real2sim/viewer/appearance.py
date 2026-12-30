"""Full-frame appearance checks at the rendered resolution, before JPEG encoding."""

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter


def _ssim(x, y):
    # 11 x 11 Gaussian window, population covariance, unit intensity range.
    def local(a):
        return gaussian_filter(a, sigma=1.5, radius=5)

    u, v = local(x), local(y)
    var = np.maximum(local(x * x) - u * u, 0) + np.maximum(local(y * y) - v * v, 0)
    cov = local(x * y) - u * v
    luminance = (2 * u * v + 0.01**2) / (u * u + v * v + 0.01**2)
    structure = (2 * cov + 0.03**2) / (var + 0.03**2)
    return float(np.clip((luminance * structure)[5:-5, 5:-5].mean(), -1, 1))


def compare(source, render, output, rotation):
    """Keep missing geometry in the score. Do not align or retouch either view."""
    with Image.open(render) as img:
        w, h = img.size
        if min(w, h) < 11:
            raise ValueError("Insufficient pixels for SSIM")
        rgba = np.asarray(img.convert("RGBA"), dtype=np.float32) / 255.0
    with Image.open(source) as rgb:
        if abs(rgb.width * h - rgb.height * w) > max(rgb.size):
            raise ValueError("Different aspect ratios for check photo and render")
        resized = rgb.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
        reference = np.asarray(resized, dtype=np.float32) / 255.0
    alpha = rgba[..., 3]
    pred = rgba[..., :3] * alpha[..., None]
    coefficients = np.array([0.299, 0.587, 0.114], dtype=np.float64)
    y_true = reference @ coefficients
    y_render = pred @ coefficients
    difference = np.abs(reference - pred).mean(axis=2)
    # Linear scale, saturated orange at 64 code values. Purple denotes a hole.
    strength = np.minimum(1, difference * 255 / 64)[..., None]
    palette = [13, 34, 42] + strength * np.array([242, 129, 4])
    palette[alpha < 0.5] = [169, 86, 225]
    Image.fromarray(palette.astype(np.uint8)).rotate(rotation, expand=True).save(output)
    return {
        "ssim": _ssim(y_true, y_render),
        "mae_rgb_255": float(difference.mean() * 255),
        "missing_fraction": float((alpha < 0.5).mean()),
        "size_wh": [w, h],
    }
