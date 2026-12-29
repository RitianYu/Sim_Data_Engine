"""Select one supported command group. Each group owns its parser and execution."""

import argparse

from .commands import diagnose, library, recipe, photo
from .harness import cli as agent
from .labels import cli as labels
from .inference import cli as inference
from .motion import cli as motion

GROUPS = dict(
    agent=agent,
    motion=motion,
    labels=labels,
    inference=inference,
    library=library,
    diagnose=diagnose,
    recipe=recipe,
    photo=photo,
)


def parser():
    p = argparse.ArgumentParser(
        prog="r2s",
        description="Start with agent route. See OWNER.md for supported endpoints.",
    )
    sub = p.add_subparsers(dest="group", required=True)
    for group in GROUPS.values():
        group.register(sub)
    return p


def main():
    command = parser()
    args = command.parse_args()
    if args.group == "recipe":
        args.parser = command
    return GROUPS[args.group].execute(args)


if __name__ == "__main__":
    main()
