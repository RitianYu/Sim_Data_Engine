"""Validate a matched renderer / asset comparison before opening the loopback viewer."""

import numpy as np
from real2sim.engine import read, write
from real2sim.scenes.checks import digest
from real2sim.schemas.scene import check
from real2sim.scenes.snapshots import validate_set
from .gallery import TITLES
from .server import serve_routes, ui


def serve(a, b, left, right, port):
    pairs = [
        validate_set(p.resolve(strict=True), slot)
        for p, slot in ((a, left), (b, right))
    ]
    (control, source, settings, first), (variant, other, cfg, second) = pairs
    check(
        other == source
        and settings == cfg
        and control.spec["asset_source"] == "procedural"
        and variant.spec["asset_source"] == "hybrid",
        "Mismatched controls",
    )
    check(
        control.instances == variant.instances
        and control.spec["instruction"] == variant.spec["instruction"],
        "Mismatched task",
    )
    for fn in ("calibration.json", "materials.json", "bodies.json"):
        check(read(a / "scene" / fn) == read(b / "scene" / fn), "Mismatched " + fn)
    with np.load(a / "scene/initial.npz") as x, np.load(b / "scene/initial.npz") as y:
        check(
            all(np.array_equal(x[k], y[k]) for k in x.files), "Different initial pose"
        )
    check(
        control.spec.get("lighting") == variant.spec.get("lighting")
        and control.spec.get("bakes") == variant.spec.get("bakes"),
        "Different light or texture recipes",
    )
    files = ["scene/wood.png"] + [
        "scene/" + n for n in control.spec.get("bakes", {}).values()
    ]
    check(digest(a, files) == digest(b, files), "Different base textures")
    check(
        set(k for k, v in variant.assets.items() if v["source"] == "simready")
        == {"apple", "pear", "spun_steel_200"},
        "Expected apples, pears and both bowls",
    )
    results = [read(p / "scene/settle/validation.json") for p in (a, b)]
    check(
        set(read(source / "preview/settings.json")["images"]) == set(TITLES),
        "Unexpected reference set",
    )
    manifest = second / "comparison.json"
    write(
        manifest,
        dict(
            titles=TITLES,
            views=read(source / "preview/settings.json")["images"],
            settings=settings,
            results=results,
            assets={
                k: dict(
                    id=v["usd"]["id"],
                    registration=v["registration"],
                    mass=variant.physics[k]["mass_kg"],
                    source=v["usd"]["source"],
                )
                for k, v in variant.assets.items()
                if v["source"] == "simready"
            },
        ),
    )
    routes = {
        "/": ui / "scenes.html",
        "/scenes.js": ui / "scenes.js",
        "/comparison.json": manifest,
    }
    for name in TITLES:
        file = name + ".png"
        routes["/cycles/" + file] = source / "preview" / file
        for tag, path in (("self", first), ("nvidia", second)):
            for state in ("initial", "settled"):
                routes[f"/{tag}/{state}/{file}"] = path / state / file
    serve_routes(b, port, routes.get)
