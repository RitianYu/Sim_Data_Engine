"""Atomic local exchange between independent simulator, renderer and turn driver."""

import json
import os
import time
from pathlib import Path
from uuid import uuid4

import numpy as np


def read(p):
    return p.read_text() if p.suffix == ".txt" else json.loads(p.read_text())


def write(p, data, exclusive=False):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name("." + uuid4().hex)
    try:
        tmp.write_text(json.dumps(data, allow_nan=False, ensure_ascii=False))
        if exclusive:
            os.link(tmp, p)
        else:
            tmp.replace(p)
    finally:
        tmp.unlink(missing_ok=True)


def wait(p, root, timeout=360):
    end = time.monotonic() + timeout
    while not p.is_file():
        if (root / "abort.json").exists():
            raise RuntimeError("peer aborted")
        for name in ("physics", "render"):
            f = root / "work" / name / "exit"
            if f.exists() and f.read_text().strip() not in ("0", ""):
                raise RuntimeError(f"worker failed: {name}")
        if time.monotonic() > end:
            raise TimeoutError(p)
        time.sleep(0.06)
    return read(p)


def turn(root, i):
    return Path(root) / "turns" / f"{i:04d}"


def save_arrays(path, **arrays):
    with path.open("xb") as f:
        np.savez_compressed(f, **arrays)
