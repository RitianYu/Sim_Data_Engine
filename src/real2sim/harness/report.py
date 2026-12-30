"""Render verified receipts and original camera PNGs into one portable HTML file."""

import base64
import json
from pathlib import Path

from real2sim.engine import read
from real2sim.schemas.scene import check

from .realism import review_views
from .workflow import confirm, verify


def collect(run, previous=False):
    if previous:
        check(
            read(run / "status.json")["stage"] == "rejected"
            and read(run / "review.json")["decision"] == "reject",
            "Expected rejected visual candidate",
        )
        row = confirm(run)
        metrics = dict(
            ready=str(run / "scene/candidate.usdc"),
            support=row["min_support"],
            peak_mm=row["peak_mm"],
            mount=read(run / "support.json")["rig"]["height_m"],
            **(
                {"candidates": row["pick"]["eligible"]}
                if "pick" in row
                else {"arm": row["ik"]["side"]}
            ),
        )
    else:
        metrics = verify(run)
    req = read(run / "request.json")
    rig = read(run / "support.json")["rig"]
    report = read(run / "scene/settle/validation.json")
    views = {
        k.replace("/", ":"): "data:image/png;base64,"
        + base64.b64encode((run / "preview" / (k + ".png")).read_bytes()).decode(
            "ascii"
        )
        for k in review_views(run)
    }
    # Only include authored images. A portable report may be passed on outside
    # the original photo collection's access boundary.
    master_views = {}
    critique = read(run / "review.json").get("critique", {})
    findings = {
        k.replace("/", ":"): row["finding"]
        for k, row in critique.get("views", {}).items()
    }
    if req.get("visual_standard") and req.get("art"):
        from .visual import authored_views

        for key, file in authored_views(req).items():
            mime = "jpeg" if file.suffix.lower() in (".jpg", ".jpeg") else "png"
            views[key] = f"data:image/{mime};base64," + base64.b64encode(
                file.read_bytes()
            ).decode("ascii")
            master_views[key] = 0
    if req.get("master"):
        master = Path(req["master"])
        verdict = read(master / "assessment.json")["critique"]
        for i, frame in enumerate(read(master / "plan.json")["frames"]):
            key = "cycles:" + frame["key"]
            views[key] = "data:image/png;base64," + base64.b64encode(
                (master / "work" / f"{i}.png").read_bytes()
            ).decode("ascii")
            master_views[key] = frame.get("rotation", 0)
            findings[key] = verdict["views"][frame["key"]]["finding"]
    marks = {}
    if "pick" in report:
        import numpy as np

        labels = read(run / "preview/capture.json")["labels"]
        with np.load(run / "preview/instances.npz") as data:
            ids = data["ids"]
            for k, obj in report["pick"]["objects"].items():
                keys = [
                    int(i)
                    for i, path in labels.items()
                    if path.startswith("/Props/" + k + "/")
                ]
                y, x = np.where(np.isin(ids, keys))
                check(len(y) == obj["pixels"], "Wrong pick overlay")
                if len(y):
                    marks[k] = [float(x.mean()) / 640, float(y.mean()) / 480]
    return {
        "marks": marks,
        "name": req["id"],
        "mode": req["mode"],
        "prompt": req["prompt"],
        "surface": req["surface"],
        "metrics": metrics,
        "gap": rig["gap_m"],
        "frame_z": rig["base_z_m"],
        "cost": read(run / "cost.json"),
        "note": read(run / "review.json")["note"],
        "intent": read(run / "intent.json"),
        "skills": [k.split("/")[-2] for k in req["skills"]],
        "report": report,
        "views": views,
        "master_views": master_views,
        "findings": findings,
        "reference_kind": req.get("reference_kind"),
    }


def export(runs, output, previous=None):
    cases = [collect(p.resolve(strict=True)) for p in runs]
    if previous:
        check(len(previous) == len(runs), "Need one prior candidate per scene")
        for final, old in zip(cases, previous):
            candidate = collect(old.resolve(strict=True), True)
            check(
                all(final[k] == candidate[k] for k in ("mode", "prompt")),
                "Mismatched candidate",
            )
            final["previous"] = candidate
    payload = json.dumps(
        cases,
        ensure_ascii=False,
        allow_nan=False,
    ).replace("<", "\\u003c")
    template = Path(__file__).with_name("viewer.html").read_text()
    with output.open("x") as out:
        out.write(template.replace("__CASES__", payload))
    return {"report": str(output), "scenes": len(runs)}
