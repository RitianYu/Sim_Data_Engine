"""Explicit registry. Requests cannot name arbitrary Python modules."""

from importlib import import_module

TASKS = {
    "tomato_in_bowl": "real2sim.tasks.kitchen",
    "apple_transfer": "real2sim.tasks.lounge",
}


def plugin(name, part):
    if name not in TASKS:
        raise ValueError(f"Unknown task {name!r}")
    return import_module(f"{TASKS[name]}.{part}")
