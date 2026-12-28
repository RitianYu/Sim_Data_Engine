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
    return dict(
        marks=marks,
        name=req["id"],
        mode=req["mode"],
        prompt=req["prompt"],
        surface=req["surface"],
        metrics=metrics,
        gap=rig["gap_m"],
        frame_z=rig["base_z_m"],
        cost=read(run / "cost.json"),
        note=read(run / "review.json")["note"],
        intent=read(run / "intent.json"),
        skills=[k.split("/")[-2] for k in req["skills"]],
        report=report,
        views=views,
    )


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
    return dict(report=str(output), scenes=len(runs))
