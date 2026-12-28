"""Parsers shared by the asset, diagnostic and recipe command groups."""

import argparse


def devices(value):
    values = [int(x) for x in value.split(",")]
    if min(values) < 0 or len(set(values)) != len(values):
        raise argparse.ArgumentTypeError("Use distinct, nonnegative GPU IDs")
    return values
