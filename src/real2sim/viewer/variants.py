"""Serve an explicit allowlist of static views over loopback."""

from real2sim.engine import write
from .server import ui, serve_routes


def serve(folder, record, port):
    routes = {
        "/": ui / "variants.html",
        "/variants.js": ui / "variants.js",
        "/layouts.json": folder / "work/layouts.json",
    }
    payload = {key: value for key, value in record.items() if key != "files"}
    write(routes["/layouts.json"], payload)
    for name in record["layouts"]:
        for key in record["views"]:
            file = key + ".png"
            routes[f"/{name}/{file}"] = folder / name / "preview" / file
    serve_routes(folder, port, routes.get)
