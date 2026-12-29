"""Reserve one task-scoped SFT release directory without changing the export format."""

import re
from pathlib import Path


def _component(value: str) -> str:
    if (
        not value
        or value != value.strip()
        or value.startswith(".")
        or "/" in value
        or "\\" in value
        or not value.isprintable()
    ):
        raise ValueError("Expected a single non-hidden directory name")
    return value


def reserve(root: Path, task: str, name: str | None = None) -> Path:
    """Create a fresh directory. An explicit name must never silently change."""
    if not root.is_absolute():
        raise ValueError("Set R2S_DATA to an absolute dataset root")
    parent = root / _component(task)
    if name is not None:
        _component(name)
    parent.mkdir(parents=True, exist_ok=True)
    if parent.is_symlink():
        raise ValueError("Task directory must not be a symlink")
    if name is not None:
        path = parent / name
        path.mkdir()
        return path

    numbers = (
        int(m[1])
        for entry in parent.iterdir()
        if (m := re.fullmatch(r"v([1-9][0-9]*)", entry.name))
    )
    version = max(numbers, default=0) + 1
    while True:
        path = parent / f"v{version}"
        try:
            path.mkdir()
        except FileExistsError:
            # Another writer won the same version on the shared filesystem.
            version += 1
        else:
            return path
