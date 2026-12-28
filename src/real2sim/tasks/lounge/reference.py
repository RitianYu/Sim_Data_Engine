"""Style evidence for the sunlit living room. No texture projection or geometric calibration."""

from pathlib import Path
from hashlib import sha256
import numpy as np
from PIL import Image
from real2sim.schemas.scene import check

# Small manually identified regions in the photo and its edit, in pixels.
# These are appearance anchors, not measured albedos.
PATCHES = {
    "leather": ((735, 586), (715, 434)),
    "linen": ((897, 602), (600, 479)),
    "leaf": ((194, 520), (516, 365)),
    "wall": ((1042, 194), (943, 341)),
}


def read_style(request):
    evidence = request.get("scene_evidence")
    if not evidence or evidence["values"].get("kind") != "authored_visual_reference":
        raise NotImplementedError(
            "Images need an authored reference with source and edit"
        )
    meta = evidence["values"]
    check(
        meta["design"] == "sunroom" and meta["generator"] == "GPT Image",
        "Unknown art direction",
    )
    base = Path(evidence["file"]).parent
    names = [meta["photograph"], meta["source"], meta["generation_prompt"]]
    check(
        len(set(names)) == 3 and all(Path(n).name == n for n in names),
        "Expected distinct local references",
    )
    files = [base / n for n in names]
    check(
        [str(f.resolve()) for f in files[:2]] == request["images"],
        "Expected original photo and edited reference in order",
    )
    for name, f in zip(names, files, strict=True):
        check(
            sha256(f.read_bytes()).hexdigest() == meta["sha256"][name],
            "Changed reference " + name,
        )
    samples = {}
    for idx, file in enumerate(files[:2]):
        with Image.open(file) as frame:
            pixels = np.asarray(frame.convert("RGB"))
        for name, pair in PATCHES.items():
            x, y = pair[idx]
            crop = pixels[y - 13 : y + 13, x - 13 : x + 13]
            check(crop.shape == (26, 26, 3), "Patch outside source")
            samples.setdefault(name, []).append(
                np.median(crop, axis=(0, 1)).astype(int).tolist()
            )
    return dict(
        design=meta["design"],
        source=meta["page"],
        generator=meta["generator"],
        samples_srgb=samples,
        reference_digests=meta["sha256"],
        role="style_only",
    )
