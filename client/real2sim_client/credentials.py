"""Explicit private text-file option. Never source this as a shell script."""

import json
import os
import stat
from pathlib import Path

from .providers import require


def private_file(name, values=None):
    p = Path(name)
    require(p.is_absolute(), "absolute_credentials_path")
    owner = p.parent.lstat()
    require(
        stat.S_ISDIR(owner.st_mode)
        and owner.st_uid == os.getuid()
        and owner.st_mode & 0o022 == 0,
        "unsafe_credentials_directory",
    )
    if values is not None:
        with os.fdopen(
            os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "w"
        ) as f:
            json.dump(
                dict(
                    username=values[0],
                    subscription=values[1],
                    region=values[2],
                    api_key=values[3],
                ),
                f,
                indent=2,
            )
            f.write("\n")
    with os.fdopen(os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        s = os.fstat(f.fileno())
        require(
            stat.S_ISREG(s.st_mode)
            and s.st_uid == os.getuid()
            and s.st_nlink == 1
            and s.st_mode & 0o077 == 0
            and 0 < s.st_size <= 16384,
            "unsafe_credentials_file",
        )
        data = json.load(f)
        result = [data[k] for k in ("username", "subscription", "region", "api_key")]
        require(all(type(v) is str for v in result), "invalid_credentials")
        return result
