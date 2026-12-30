"""Original package artwork and grasp envelope specifications."""

import math

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# Name, variety, edition, colour, diameter/width, depth, height, mass
specs = {
    "nutmeg": ["Nutmeg", "GROUND  /  25 g", "SPICES", "a95830", 51, 51, 83, 123],
    "basil": ["Basil", "SWEET LEAF  /  12 g", "HERBS", "3f654d", 55, 55, 89, 111],
    "tea": ["Oolong", "HIGH MOUNTAIN  /  80 g", "TEA", "316e65", 67, 67, 85, 145],
    "espresso": [
        "Espresso",
        "DARK ROAST  /  90 g",
        "COFFEE",
        "863431",
        65,
        65,
        88,
        155,
    ],
    "cocoa": ["Cocoa", "72% DARK  /  80 g", "PANTRY", "6e4238", 61, 61, 78, 130],
    "oats": ["Oat", "ORIGINAL  /  125 ml", "OAT DRINK", "397891", 52, 36, 92, 133],
    "clip": ["Clips", "BRASS  /  50 PCS", "STUDIO", "a44936", 58, 38, 65, 87],
    "pencil": ["Graphite", "SHORT  /  HB  /  12", "STUDIO", "385358", 50, 50, 98, 104],
    "cards": ["Bridge", "CLASSIC DECK  /  54", "GAMES", "274565", 58, 22, 89, 105],
    "mint": ["Mint", "PEPPERMINT  /  40 g", "PASTILLES", "3b8379", 62, 62, 50, 83],
    "wax": ["Santal", "CEDAR  /  85 g", "CANDLE", "b27d4e", 66, 66, 78, 167],
}


def labels(r, items, paper=None):
    (r / "print").mkdir()
    for n, (k, (label, caption, series, ink, w, d, h, mass)) in enumerate(
        specs.items()
    ):
        if k not in items:
            continue
        W = 1680 if w == d else 640
        H = 720
        cx = W // 2
        fg = "#fff2d5"
        ink = "#" + ink
        canvas = Image.new("RGB", (W, H), ink)
        p = ImageDraw.Draw(canvas)
        for offset in [0, 1]:
            b = 19 + offset * 9
            p.rectangle((b, b, W - 1 - b, H - 1 - b), outline=fg, width=2)

        def title(x, y, txt, size, color=fg, p=p):
            p.text(
                (x, y),
                txt,
                fill=color,
                anchor="mm",
                font=ImageFont.load_default(size=size),
            )

        title(cx, 87, "  ".join(series), 28)
        p.ellipse((cx - 82, 145, cx + 82, 309), outline=fg, width=3)
        for a in range(10 + n % 7):
            ang = 2 * math.pi * a / (10 + n % 7)
            p.line(
                [
                    (cx + rad * math.cos(ang), 226 + rad * math.sin(ang))
                    for rad in (22, 66)
                ],
                fill=fg,
                width=4,
            )
        p.ellipse((cx - 12, 214, cx + 12, 238), fill=fg)
        title(cx, 400, label, 112 if len(label) < 8 else 98)
        title(cx, 502, caption, 31, fg)
        p.rectangle((36, 570, W - 36, 680), fill=fg)
        title(
            cx,
            630,
            "No. 0" + str(n + 12) + "    •    ATELIER    /    EDITION  04",
            25,
            ink,
        )
        if w == d:
            title(260, 160, series, 48)
            for row, txt in enumerate(
                [
                    "ATELIER SERIES",
                    "Product information",
                    "Store in a cool, dry place",
                    "Keep away from moisture",
                    "Batch no. 24 703 A",
                    "Made in small quantities",
                ]
            ):
                title(271, 250 + 41 * row, txt, 23, fg)
            p.rectangle((W - 440, 190, W - 92, 416), fill=fg)
            rng = np.random.default_rng(57 + n)
            for x in range(W - 411, W - 110, 7):
                p.rectangle((x, 205, x + int(rng.integers(1, 6)), 375), fill="#261e18")
            title(W - 269, 396, "8  937160  04251  1", 18, "#181717")
            title(W - 269, 482, caption, 27)
        a = np.asarray(canvas).astype("f")
        f = (
            np.array(Image.open(paper).convert("L").resize((W, H)), float)
            if paper
            else np.random.default_rng(n + 41).normal(size=(H, W))
        )
        a *= 1 + ((f - f.mean()) / max(1, f.std()) * 0.024)[:, :, None]
        Image.fromarray(np.clip(a, 0, 255).astype("uint8")).save(
            r / "print" / (k + ".png")
        )
