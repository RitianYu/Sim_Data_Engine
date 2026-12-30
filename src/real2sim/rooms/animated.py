"""Adapt a video packet to the standard frozen-room render and critique contract."""

from real2sim.schemas.scene import check


def plan(motion, spec, design, draft):
    indices = motion["keyframes"]
    refs = spec["references"]
    w, h = motion["clock"]["size_wh"]
    gain = design["exposure_gain"]
    exposures = design.get("sensor_exposures", 1)
    check(type(exposures) is int and 1 <= exposures <= 8, "Choose 1–8 sensor samples")
    t = design.get("novel_frame", indices[len(indices) // 2])
    check(len(indices) == len(refs) and indices == sorted(set(indices)),
          "Video study does not match sampled frames")
    check(type(gain) in (float, int) and 0.125 <= gain <= 8,
          "Record a bounded whole-scene exposure_gain")
    check(type(t) is int and 0 <= t < motion["clock"]["frames"], "Invalid novel frame")
    if not draft:
        for field in ("must_have", "inferred"):
            values = design.get(field)
            check(isinstance(values, list) and values
                  and all(isinstance(v, str) and v.strip() for v in values)
                  and len(set(values)) == len(values), "Document " + field)
        check(isinstance(design.get("place_light"), str) and design["place_light"].strip(),
              "Describe place and lighting")
    views, sources = [], []
    for i, ref in zip(indices, refs, strict=True):
        key = f"source_{i:06d}"
        views.append(dict(key=key, role="reference", frame=i, rotation=0))
        sources.append(dict(ref, key=key))
    for key in ("novel_wide", "novel_detail"):
        views.append(dict(key=key, role="novel", frame=t, rotation=0))
    return {
        "id": spec["id"], "animated": True, "draft": draft,
        "width": 768 if draft else 2160, "size": [w, h],
        "samples": 16 if draft else 288, "exposure_gain": gain, "frames": views,
        "sensor_exposures": exposures,
    }, {"frames": sources}
