"""Loopback-only scene comparison with a fixed file allow-list."""

from .server import ui, serve_routes
from ..engine import read
from ..scenes.review_layouts import VIEWS


def serve(folder, port):
    doc = read(folder / "collection.json")
    routes = {
        "/": ui / "supports.html",
        "/supports.js": ui / "supports.js",
        "/collection.json": folder / "collection.json",
    }
    for name in doc["accepted"]:
        for cam in VIEWS:
            routes[f"/{name}/{cam}.png"] = folder / name / "preview" / (cam + ".png")
    serve_routes(folder, port, routes.get)
