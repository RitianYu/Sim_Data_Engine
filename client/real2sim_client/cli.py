"""Launch only an explicit, bounded plan. No external request is made by default."""

import argparse
import hashlib
import json
import os
import re
import resource
import sys
from pathlib import Path

from .providers import Chat, Failure, TokenLink, require
from .worker import Budget, log, run


def detach(path, provider, args):
    """Start a clean interpreter. Send prompted headers only through a private pipe."""
    import subprocess

    from .providers import encode
    from .worker import child_env

    with path.open("xb") as dst:
        child = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-u",
                "-c",
                "import sys;sys.path.insert(0,sys.argv[1]);from real2sim_client.cli import background;background()",
                str(Path(__file__).resolve().parents[1]),
            ],
            env=child_env(),
            stdin=subprocess.PIPE,
            stdout=dst,
            stderr=dst,
            start_new_session=True,
            close_fds=True,
        )
        child.stdin.write(encode(dict(headers=provider.headers, settings=args)))
        child.stdin.close()
    print("已交给独立进程", child.pid, flush=True)


def background():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        packet = json.load(sys.stdin)
        spec = packet["settings"]
        provider = TokenLink.__new__(TokenLink)
        from .providers import HTTPProvider

        HTTPProvider.__init__(provider, spec["model"], spec["timeout"])
        provider.headers = packet["headers"]
        spec["stop"] = Path(spec["stop"])
        plans = spec.pop("plans")
        execute(argparse.Namespace(**spec), provider, plans)
    except Exception as err:
        log(
            "stopped", code=err.code if isinstance(err, Failure) else type(err).__name__
        )
        sys.exit(1)


def main():
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    p = argparse.ArgumentParser()
    p.add_argument("--host", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument(
        "--provider", choices=("tokenlink", "openai-compatible", "codex"), required=True
    )
    p.add_argument("--model", required=True)
    p.add_argument(
        "--base-url", help="Chat-completions endpoint prefix, local loopback or HTTPS"
    )
    p.add_argument("--max-requests", type=int, required=True)
    p.add_argument("--timeout", type=int, default=420)
    p.add_argument("--stop", type=Path, required=True)
    p.add_argument("--cache-mib", type=int, default=128)
    auth = p.add_mutually_exclusive_group()
    auth.add_argument("--credentials-file", type=Path)
    auth.add_argument(
        "--save-file",
        type=Path,
        help="Prompt and create a new private plaintext credential file",
    )
    auth.add_argument("--prompt", action="store_true")
    auth.add_argument("--keychain", action="store_true")
    auth.add_argument(
        "--save-keychain",
        action="store_true",
        help="Prompt and create or replace Real2Sim.TokenLink",
    )
    p.add_argument("--allow-live", action="store_true")
    p.add_argument("--background-log", type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--plan", type=Path)
    group.add_argument("--teacher-port", type=int)
    p.add_argument("--teacher-output")
    p.add_argument(
        "--effort", choices=("low", "medium", "high", "xhigh", "default"), default="low"
    )
    p.add_argument("--limit", type=int, default=50)
    args = p.parse_args()
    require(
        re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]*", args.host)
        and args.repo.startswith("/"),
        "ssh_alias_or_repo",
    )
    require(
        args.allow_live
        and args.max_requests > 0
        and 0 < args.cache_mib <= 1024
        and args.timeout > 0,
        "explicit_authorization_required",
    )
    if args.teacher_port:
        spec = dict(
            mode="teacher",
            provider=args.provider,
            model=args.model,
            effort=args.effort,
            review_effort=args.effort,
        )
        sig = hashlib.sha256(
            json.dumps(
                spec, sort_keys=True, ensure_ascii=False, separators=(",", ":")
            ).encode()
        ).hexdigest()
        plans = [
            dict(
                name="teacher",
                mode="teacher",
                parallel=1,
                root=args.teacher_output,
                digest=sig,
            )
        ]
    else:
        plans = json.loads(args.plan.read_text())
    require(
        plans
        and all(
            isinstance(a["root"], str)
            and a["root"].startswith("/")
            and re.fullmatch("[a-f0-9]{64}", a["digest"])
            and re.fullmatch("[A-Za-z0-9_.-]+", a["name"])
            for a in plans
        ),
        "plan_format",
    )
    require(not args.stop.exists(), "paused")
    if args.provider == "tokenlink":
        provider = TokenLink(
            args.model,
            args.timeout,
            args.prompt,
            args.keychain,
            args.save_keychain,
            args.credentials_file,
            args.save_file,
        )
    elif args.provider == "openai-compatible":
        provider = Chat(args.model, args.timeout, args.base_url)
    else:
        from .codex import Codex

        provider = Codex(args.model, args.timeout)
    if args.background_log:
        require(
            args.provider == "tokenlink" and not args.teacher_port,
            "background_plan_tokenlink_only",
        )
        return detach(
            args.background_log,
            provider,
            dict(
                host=args.host,
                repo=args.repo,
                model=args.model,
                max_requests=args.max_requests,
                cache_mib=args.cache_mib,
                timeout=args.timeout,
                stop=str(args.stop.resolve()),
                teacher_port=None,
                plans=plans,
            ),
        )
    execute(args, provider, plans)


def execute(args, provider, plans):
    budget = Budget(args.max_requests)
    for plan in plans:
        if args.stop.exists():
            raise Failure("paused")
        run(args, provider, plan, budget)
    log("finished", remaining=budget.remaining)


def entry():
    try:
        main()
    except Exception as err:
        log(
            "stopped", code=err.code if isinstance(err, Failure) else type(err).__name__
        )
        sys.exit(1)
