"""Daylit kitchen adapter."""

from .produce import create
from .interior import kitchen, studio
from real2sim.backends.blender.art import camera


def build(bundle):
    roots = create(bundle)
    kitchen(bundle)
    studio()
    camera("review_room", (1.18, -1.74, 1.82), (0, 0.15, 0.84), 40)
    return roots
