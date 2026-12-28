"""Serve only a matched text / reference pair and its authenticated visual evidence."""

import os
from pathlib import Path

import numpy as np

from real2sim.engine import OUTPUT, read, write
from real2sim.schemas.scene import check
from real2sim.tasks import plugin
from real2sim.visual import verify_visual

UI = Path(__file__).parent


def without(obj, *keys):
    return {k: v for k, v in obj.items() if k not in keys}


def matched_settings(a, b):
    check(
        without(a, "images") == without(b, "images") and a["quality"] == "final",
        "Render settings differ or not final",
    )
    check(a["images"].keys() == b["images"].keys(), "Different view sets")
    for name, view in a["images"].items():
        other = b["images"][name]
        check(
            without(view, "seconds", "visibility")
            == without(other, "seconds", "visibility"),
            "Changed camera or sampling " + name,
        )
        if view["role"] == "sensor":
            check(
                view["visibility"] == other["visibility"],
                "Changed sensor visibility " + name,
            )


def controls(a, b):
    ra, rb = (read(p / "request.json") for p in (a, b))
    sa, sb = (read(p / "scene_spec.json") for p in (a, b))
    ignore = ("scene_evidence", "request_file", "images", "media_info")
    check(
        not ra["images"]
        and not ra["videos"]
        and "scene_evidence" not in ra
        and without(ra, *ignore) == without(rb, *ignore),
        "Expected same text-only control",
    )
    identity = ("provider", "style_reference", "base_scene_id")
    check(
        "style_reference" not in sa
        and without(sa, *identity) == without(sb, *identity),
        "Changed task or layout",
    )
    style = plugin(sb["task"], "reference").read_style(rb)
    check(style == sb["style_reference"], "Changed visual references")
    for name in ("bodies", "assets", "calibration", "physics_spec"):
        file = "scene/" + name + ".json"
        check(read(a / file) == read(b / file), "Changed " + name)
    with (
        np.load(a / "scene/initial.npz") as left,
        np.load(b / "scene/initial.npz") as right,
    ):
        check(
            left.keys() == right.keys()
            and all(np.array_equal(left[k], right[k]) for k in left),
            "Changed initial pose",
        )
    settings = [read(p / "preview/settings.json") for p in (a, b)]
    matched_settings(*settings)
    return rb, settings[1]


def routes_for_pair(a, b, titles):
    a = a.resolve(strict=True)
    check(OUTPUT in a.parents, "Expected an episode under exp_output")
    verify_visual(a)
    verify_visual(b)
    request, settings = controls(a, b)
    check(set(titles) == set(settings["images"]), "Unexpected comparison cameras")
    routes = {"/": UI / "comparison.html", "/comparison.js": UI / "comparison.js"}
    for label, p in (("A", a), ("B", b)):
        for name in titles:
            url = f"/{label}/{name}.png"
            routes[url] = p / "preview" / (name + ".png")
    for name, source in zip(
        ("real.jpg", "concept.png"), request["images"], strict=True
    ):
        path = Path(source).resolve(strict=True)
        check(
            (Path(os.environ["REAL2SIM_ASSETS"]) / "references").resolve(strict=True) in path.parents and path.name == name,
            "Source outside reference assets",
        )
        routes["/ref/" + name] = path
    path = b / "work/comparison.json"
    write(
        path,
        dict(
            prompt=request["prompt"],
            titles=titles,
            runs=[p.parent.name for p in (a, b)],
            reference=read(b / "scene_spec.json")["style_reference"],
            settings=settings,
        ),
    )
    routes["/comparison.json"] = path
    return routes
