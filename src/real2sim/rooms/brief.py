"""Prepare an author packet without showing the comparison image."""

import math

from PIL import Image, ImageDraw

from real2sim import engine
from real2sim.inputs.posed import read_capture

PROMPT = """# Picture brief · {room}

Build one complete editable room in metres from an empty Blender file. Match an
ordinary photograph across all calibrated views. Aim for a viewer who cannot
distinguish your render from the real photo when presented side by side.

## Place and light
Describe the room boundary, windows, emitters, reflected light and shadows in
design.json. Record the floor prior and mark inferred surroundings explicitly.

## Camera and contents
Use authoring.json and contact.jpg. Inspect every full-resolution photo.
For each view list foreground, work surfaces, middle distance and background.
Preserve measured K and pose where supplied. Use boxes and sparse samples for measurement
only. Check walls, trim, openings, handles, seams, bevels and support contacts.
Match real texture scale, wear, fabric folds, wood direction, glazing and metals.
Recreate artwork independently. Inspect reflections and backgrounds from above.

## Must be there
Write observable requirements with view keys in must_have before detailing.
Reject the room for any missing requirement. Compare the weakest view and
adjacent views at full frame and enlarged. Inspect available depth errors, fix geometry,
then materials and light. Repeat with draft renders. Check unseen wide and
detail cameras. Never hide defects in shadow, grain, defocus or overexposure.

## Rules and hand-in
Every visible surface must come from an authored scene. No dataset meshes,
depth or point-cloud surfacing, photo projection, photographed textures from
the input, camera cards, image synthesis or local pixel patches. Use original
geometry and document permitted PBR sources, licensing and scale. Retain the
author script, editable packed .blend, design, material records and NOTES.md
describing assumptions, remaining tells and iterations. Keep an intact master.
Derive the requested fixed X5 layouts only after sign-off. Document moved
items and check base clearance, support, individual props and all robot views.

Adapted from Visual Turing Test image rules for posed reference views, PBR
materials and GPU rendering. This is an internal comparison. Record which
cameras were seen. Only report blind choices actually collected.
"""


def rotation(f):
    x, y = f["c2w_blender"][2][:2]
    return (
        round(math.degrees(math.atan2(x, y)) / 90) * 90
        if math.hypot(x, y) > 0.22
        else 0
    )


def brief(capture, out, seen):
    info = read_capture(capture)
    views = []
    out.mkdir(parents=True)
    for f in info["frames"]:
        if not seen and f["role"] == "check":
            continue
        view = dict(f, role="reference", rotation=rotation(f))
        for channel in ("rgb", "depth"):
            if channel in f:
                view[channel] = str(capture / f[channel])
        views.append(view)
    sheet = Image.new("RGB", (3 * 360, 280 * ((len(views) + 2) // 3)), "#151820")
    draw = ImageDraw.Draw(sheet)
    for i, v in enumerate(views):
        x, y = (i % 3) * 360, (i // 3) * 280
        with Image.open(v["rgb"]) as raw:
            pic = raw.convert("RGB").rotate(v["rotation"], expand=True)
            pic.thumbnail((352, 248))
            sheet.paste(pic, (x + (360 - pic.width) // 2, y + (248 - pic.height) // 2))
        draw.text((x + 6, y + 250), v["key"], fill="white")
    sheet.save(out / "contact.jpg", quality=94)
    room = info["source"]["video_id"]
    packet = {
        "id": room,
        "frames": views,
        "boxes": info.get("boxes", []),
        "origin_in_scan_m": info["origin_in_scan_m"],
        "points": str(capture / "work/points.npy") if info["point_count"] else None,
        "seen_all": seen,
    }
    engine.write(out / "authoring.json", packet)
    engine.write(
        out / "design.json",
        {
            "id": room,
            "seen_all": seen,
            "place_light": "",
            "objects": {v["key"]: [] for v in views},
            "must_have": [],
            "materials": [],
            "inferred": [],
            "exposure_ev": {},
            "novel": [],
        },
    )
    depth_views = sum("depth" in v for v in views)
    note = f"\n{depth_views} reference views have measured depth. Use only available evidence. "
    if not depth_views:
        note += "Use overlapping silhouettes, vanishing lines and shared features to constrain geometry. Depth and support clearances remain unverified. "
    if info.get("reference_translation_span_m", 1) < 0.01:
        note += (
            "Little or no translation. Request metric anchors before relying on scale."
        )
    (out / "brief.md").write_text(PROMPT.format(room=room) + note + "\n")
    return out / "brief.md"
