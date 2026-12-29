"""Bounded Mac/CPU worker. Only the coordinator receives public outputs."""

import base64
import gc
import json
import os
import resource
import shlex
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .providers import Failure, encode, require, sha


def log(event, **fields):
    print(encode(dict(at=time.time(), event=event, **fields)).decode(), flush=True)


def rss(pid):
    if sys.platform == "darwin":
        import ctypes as c

        lib = c.CDLL("/usr/lib/libproc.dylib")
        buf = (c.c_uint64 * 20)()
        return (
            int(buf[1])
            if lib.proc_pidinfo(pid, 4, 0, c.byref(buf), c.sizeof(buf)) >= 16
            else 0
        )
    try:
        with open("/proc/%d/statm" % pid) as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except OSError:
        return 0


class Meter:
    def __init__(self, child):
        self.child = child
        self.initial = rss(os.getpid())
        self.client = self.total = 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.watch, daemon=True)
        self.thread.start()

    def watch(self):
        while not self.stop.wait(0.05):
            a = rss(os.getpid())
            self.client = max(self.client, a)
            self.total = max(self.total, a + rss(self.child))

    def finish(self):
        self.stop.set()
        self.thread.join()
        return dict(
            initial=self.initial,
            peak=self.client,
            peak_with_ssh=self.total,
            final=rss(os.getpid()),
            process_high_water=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            * (1 if sys.platform == "darwin" else 1024),
        )


def child_env():
    return {
        k: v
        for k, v in os.environ.items()
        if k
        in (
            "PATH",
            "USER",
            "HOME",
            "LOGNAME",
            "SSH_AUTH_SOCK",
            "LANG",
            "TMPDIR",
            "LC_ALL",
            "TERM",
        )
    }


class Pipe:
    def __init__(self, args, root):
        cmd = ["/bin/bash", args.repo.rstrip("/") + "/r2s.sh", "inference"]
        if args.teacher_port:
            cmd += [
                "teacher",
                root,
                "--provider",
                args.provider,
                "--model",
                args.model,
                "--port",
                str(args.teacher_port),
                "--limit",
                str(args.limit),
                "--effort",
                args.effort,
            ]
        else:
            cmd += ["serve", root]
        command = shlex.join(cmd)
        self.p = subprocess.Popen(
            [
                "/usr/bin/ssh",
                "-T",
                "-S",
                "none",
                "-oBatchMode=yes",
                "-oConnectTimeout=15",
                "-oServerAliveInterval=15",
                "-oServerAliveCountMax=4",
                "--",
                args.host,
                command,
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=child_env(),
        )

    def send(self, **msg):
        self.p.stdin.write(encode(msg) + b"\n")
        self.p.stdin.flush()

    def recv(self):
        line = self.p.stdout.readline(4000000)
        require(line and line.endswith(b"\n"), "ssh_eof")
        return json.loads(line)

    def exchange(self, **msg):
        self.send(**msg)
        return self.recv()["op"]

    def close(self):
        self.p.stdin.close()
        if self.p.poll() is None:
            try:
                self.p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.p.terminate()
                self.p.wait(timeout=10)
        self.p.stdout.close()


class Budget:
    def __init__(self, limit):
        self.remaining = limit

    def take(self):
        require(self.remaining > 0, "request_limit")
        self.remaining -= 1


def read_batch(pipe, count, cap):
    tasks = []
    cache = {}
    size = 0
    while True:
        m = pipe.recv()
        if m["op"] == "ready":
            break
        if m["op"] == "jpeg":
            buf = base64.b64decode(m["data"], validate=True)
            require(
                sha(buf) == m["sha"]
                and buf.startswith(b"\xff\xd8")
                and buf.endswith(b"\xff\xd9"),
                "jpeg",
            )
            cache[m["sha"]] = buf
            size += len(buf)
        else:
            require(m["op"] == "task" and len(tasks) < count, "protocol")
            task = m["task"]
            require(all(h in cache for h in task["refs"]), "missing_image")
            tasks.append(task)
            size += len(task["text"].encode())
        require(size <= cap, "memory_cap")
    require(len(tasks) == count == len(set(t["uid"] for t in tasks)), "task_count")
    return tasks, cache, size


def schedule(provider, tasks, cache, pipe, budget, limit, stop):
    todo = deque((t, 0) for t in tasks)
    active = {}
    start = time.monotonic()
    attempts = ok = limited = peak = 0
    cooldown = 0
    fatal = None
    errors = []
    inflight = 0
    real_peak = 0
    lock = threading.Lock()

    def call(t):
        nonlocal inflight, real_peak
        with lock:
            inflight += 1
            real_peak = max(real_peak, inflight)
        try:
            return provider.generate(t, cache)
        finally:
            with lock:
                inflight -= 1

    with ThreadPoolExecutor(limit) as pool:
        while active or (todo and not fatal):
            while (
                not fatal
                and todo
                and len(active) < limit
                and time.monotonic() >= cooldown
            ):
                if stop.exists() or not budget.remaining:
                    fatal = "paused" if stop.exists() else "request_limit"
                    break
                t, retry = todo.popleft()
                if pipe.exchange(op="attempt", uid=t["uid"]) != "go":
                    fatal = "remote_pause"
                    break
                budget.take()
                ts = time.monotonic()
                attempts += 1
                active[pool.submit(call, t)] = (t, retry, ts)
                peak = max(peak, len(active))
            if not active:
                if not fatal and todo:
                    time.sleep(min(0.25, max(0, cooldown - time.monotonic())))
                continue
            finished, _ = wait(active, timeout=1, return_when=FIRST_COMPLETED)
            for fut in finished:
                t, retry, ts = active.pop(fut)
                uid = t["uid"]
                try:
                    ans = fut.result()
                except Exception as err:
                    code = err.code if isinstance(err, Failure) else type(err).__name__
                    pipe.exchange(
                        op="error", uid=uid, code=code, elapsed=time.monotonic() - ts
                    )
                    log("error", uid=uid, code=code)
                    if code == "http_429" and retry < 2:
                        limited += 1
                        cooldown = max(
                            cooldown,
                            time.monotonic() + max(err.retry_after, 3 * 2**retry),
                        )
                        todo.append((t, retry + 1))
                    elif code in (
                        "http_401",
                        "http_403",
                        "http_429",
                        "http_400",
                        "http_404",
                        "model_or_error",
                        "effort_mismatch",
                    ):
                        fatal = code
                    else:
                        # The request may already have been billed. Never blindly reissue.
                        errors.append(uid)
                        if len(errors) >= 3:
                            fatal = "transport_interrupted"
                    continue
                result = pipe.exchange(op="result", uid=uid, answer=ans)
                log(
                    "reply",
                    uid=uid,
                    status=result,
                    seconds=ans["seconds"],
                    usage=ans["usage"],
                    effort=t["effort"],
                    echo=ans["echo_effort"],
                )
                if result == "ack":
                    ok += 1
                elif result == "invalid" and retry < 1:
                    todo.append((t, retry + 1))
                else:
                    errors.append(uid)
    stats = dict(
        attempts=attempts,
        ok=ok,
        errors=len(errors),
        throttled=limited,
        slots=peak,
        peak=real_peak,
        seconds=time.monotonic() - start,
    )
    log("calls", **stats)
    if fatal or errors:
        raise Failure(fatal or "incomplete_attempts")
    return stats


def run(args, provider, plan, budget):
    label = plan["name"]
    root = plan["root"]
    limit = plan["parallel"]
    require(type(limit) is int and 1 <= limit <= 64, "bounded_parallelism")
    start = time.monotonic()
    log("begin", name=label, parallel=limit, remaining=budget.remaining)
    pipe = Pipe(args, root)
    meter = Meter(pipe.p.pid)
    try:
        hello = pipe.recv()
        require(
            hello["op"] == "hello"
            and hello["version"] == 1
            and hello["provider"] == provider.name
            and hello["model"] == provider.model
            and hello["run"] == plan["digest"]
            and hello["mode"] == plan["mode"],
            "queue_identity",
        )
        pipe.send(op="accept", run=hello["run"])
        while True:
            event = pipe.recv()
            if event["op"] == "done":
                require(pipe.p.wait(timeout=15) == 0, "coordinator_exit")
                log("completed", name=label, summary=event["summary"])
                return
            require(event["op"] == "phase", "phase")
            before = time.monotonic()
            tasks, cache, size = read_batch(
                pipe, event["count"], args.cache_mib * 1024**2
            )
            require(
                all(
                    t["effort"]
                    == hello[
                        "effort"
                        if event["phase"] in ("predict", "reconcile")
                        else "review_effort"
                    ]
                    for t in tasks
                ),
                "effort",
            )
            log(
                "phase",
                name=label,
                phase=event["phase"],
                images=len(cache),
                bytes=size,
                fetch=time.monotonic() - before,
                count=len(tasks),
            )
            try:
                stats = schedule(provider, tasks, cache, pipe, budget, limit, args.stop)
            finally:
                cache.clear()
                tasks.clear()
                gc.collect()
            pipe.send(
                op="end", stats={**stats, "cache_after": len(cache), "parallel": limit}
            )
    finally:
        pipe.close()
        log("memory", name=label, elapsed=time.monotonic() - start, **meter.finish())
