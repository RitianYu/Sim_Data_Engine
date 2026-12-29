"""Optional isolated Codex adapter, JPEGs are named pipes, never regular files."""

import errno
import json
import os
import select
import subprocess
import tempfile
import threading
import time

from .providers import encode, pack, require
from .worker import child_env


def writer(path, data, cancel, ready):
    fd = None
    try:
        while not cancel.is_set():
            try:
                fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError as e:
                if e.errno != errno.ENXIO:
                    raise
                cancel.wait(0.02)
        if fd is None:
            return
        rest = memoryview(data)
        while len(rest) and not cancel.is_set():
            if not select.select([], [fd], [], 0.25)[1]:
                continue
            try:
                rest = rest[os.write(fd, rest) :]
            except BlockingIOError:
                continue
        if not rest:
            ready.set()
    except (OSError, ValueError):
        return
    finally:
        if fd is not None:
            os.close(fd)


class Codex:
    name = "codex"

    def __init__(self, model, timeout):
        self.model = model
        self.timeout = timeout
        self.bin = os.environ.get("CODEX_APP_RUNTIME_CLI_PATH", "")
        require(os.path.isabs(self.bin) and os.access(self.bin, os.X_OK), "codex_path")

    def generate(self, task, cache):
        start = time.monotonic()
        stop = threading.Event()
        fed = []
        with tempfile.TemporaryDirectory(prefix="r2s-worker-") as tmp:
            args = [
                self.bin,
                "exec",
                "-C",
                tmp,
                "--skip-git-repo-check",
                "--ephemeral",
                "--sandbox",
                "read-only",
                "--ignore-user-config",
                "--no-read-memories",
                "--no-subagents",
                "--web-search",
                "disabled",
                "--json",
                "-m",
                self.model,
            ]
            if task["effort"] != "default":
                args += ["--effort", task["effort"]]
            try:
                for i, h in enumerate(task["refs"]):
                    path = os.path.join(tmp, f"frame{i}.jpg")
                    os.mkfifo(path, 0o600)
                    done = threading.Event()
                    worker = threading.Thread(
                        target=writer, args=(path, cache[h], stop, done), daemon=True
                    )
                    worker.start()
                    fed.append((worker, done))
                    args.extend(["-i", path])
                p = subprocess.run(
                    args + ["-"],
                    input=task["text"].encode(),
                    capture_output=True,
                    env=child_env(),
                    timeout=self.timeout,
                )
                require(
                    p.returncode == 0 and all(d.is_set() for _, d in fed),
                    "codex_failed",
                )
            finally:
                stop.set()
                for w, _ in fed:
                    w.join(1)
        ev = [
            json.loads(s) for s in p.stdout.splitlines() if s.lstrip().startswith(b"{")
        ]
        require(
            all(
                e.get("model") in (None, self.model)
                and e["type"] not in ("turn.failed", "error", "turn.error")
                for e in ev
            ),
            "codex_events",
        )
        (tid,) = [e["thread_id"] for e in ev if e["type"] == "thread.started"]
        (counts,) = [e["usage"] for e in ev if e["type"] == "turn.completed"]
        items = [e["item"] for e in ev if e["type"] == "item.completed"]
        require(
            all(i["type"] in ("agent_message", "reasoning") for i in items),
            "unexpected_tool",
        )
        (raw,) = [i["text"] for i in items if i["type"] == "agent_message"]
        return pack(
            self.name,
            task,
            encode(task),
            raw,
            self.model,
            tid,
            counts,
            time.monotonic() - start,
        )
