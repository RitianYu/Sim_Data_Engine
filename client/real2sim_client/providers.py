"""Stateless model calls. Never print prompt, response body, keys or raw HTTP errors."""

import base64
import getpass
import hashlib
import http.client
import json
import os
import re
import ssl
import sys
import time
from urllib.parse import urlsplit


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Failure(Exception):
    def __init__(self, code, retry_after=0):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


def require(ok, code):
    if not ok:
        raise Failure(code)


def content(task, cache):
    require(
        sha(task["text"].encode()) == task["text_sha"] and len(task["refs"]) % 3 == 0,
        "packet",
    )
    return [
        "data:image/jpeg;base64," + base64.b64encode(cache[h]).decode("ascii")
        for h in task["refs"]
    ]


def unpack(response):
    if response.status != 200:
        after = response.getheader("Retry-After", "0")
        raise Failure("http_%d" % response.status, int(after) if after.isdigit() else 0)
    if "application/json" in response.getheader("Content-Type", ""):
        return json.loads(response.read(4000000))
    items = []
    for line in response:
        if not line.startswith(b"data:"):
            continue
        chunk = line[5:].strip()
        if not chunk or chunk == b"[DONE]":
            continue
        event = json.loads(chunk)
        kind = event.get("type")
        require(
            kind not in ("error", "response.failed", "response.incomplete"),
            "incomplete",
        )
        if kind == "response.output_item.done" and event["item"]["type"] == "message":
            items.append(event["item"])
        if kind == "response.completed":
            doc = event["response"]
            if not doc.get("output") and items:
                doc["output"] = items
            return doc
    raise Failure("no_completion")


def usage(u):
    a = u.get("input_tokens", u.get("prompt_tokens"))
    b = u.get("output_tokens", u.get("completion_tokens"))
    require(type(a) is int and type(b) is int and min(a, b) > 0, "usage")
    return dict(
        input_tokens=a,
        output_tokens=b,
        cached_input_tokens=(
            u.get("input_tokens_details") or u.get("prompt_tokens_details") or {}
        ).get("cached_tokens", u.get("cached_input_tokens")),
        reasoning_output_tokens=(
            u.get("output_tokens_details") or u.get("completion_tokens_details") or {}
        ).get("reasoning_tokens", u.get("reasoning_output_tokens")),
    )


def pack(provider, task, body, raw, model, response_id, counts, elapsed, echo=None):
    require(isinstance(raw, str) and raw.strip() and len(raw) <= 48000, "public_text")
    require(echo is None or echo == task["effort"], "effort_mismatch")
    return dict(
        id=response_id,
        model=model,
        provider=provider,
        effort=task["effort"],
        echo_effort=echo,
        raw=raw.strip(),
        body_sha=sha(body),
        usage=usage(counts),
        seconds=elapsed,
    )


class HTTPProvider:
    def __init__(self, model, timeout):
        self.model = model
        self.timeout = timeout
        self.ctx = ssl.create_default_context()
        self.headers = {"Content-Type": "application/json"}

    def generate(self, task, cache):
        body = self.request(task, cache)
        conn = (
            http.client.HTTPSConnection(
                self.host, self.port, timeout=self.timeout, context=self.ctx
            )
            if self.tls
            else http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        )
        start = time.monotonic()
        try:
            conn.request("POST", self.path, body=body, headers=self.headers)
            doc = unpack(conn.getresponse())
        finally:
            conn.close()
        require(
            doc.get("model") == self.model and not doc.get("error"), "model_or_error"
        )
        raw, echo = self.output(doc)
        for name in ("Authorization", "X-Model-Subscription"):
            value = self.headers.get(name, "").removeprefix("Bearer ")
            require(not value or value not in raw, "unexpected_echo")
        return pack(
            self.name,
            task,
            body,
            raw,
            self.model,
            doc["id"],
            doc["usage"],
            time.monotonic() - start,
            echo,
        )


class TokenLink(HTTPProvider):
    name = "tokenlink"
    host = "tokenlink.woa.com"
    path = "/api/v1/responses"
    port = 443
    tls = True

    def __init__(
        self,
        model,
        timeout,
        prompt=False,
        keychain=False,
        save=False,
        credentials_file=None,
        save_file=None,
    ):
        super().__init__(model, timeout)
        require(
            model == "gpt-6.3-astra" and sys.platform == "darwin",
            "TokenLink_requires_local_Mac",
        )
        if credentials_file:
            from .credentials import private_file

            user, sub, region, key = private_file(credentials_file)
        elif keychain:
            from .keychain import item

            user, sub, region, key = item()
        elif prompt or save or save_file:
            require(sys.stdin.isatty(), "terminal_required")
            user = input("X-Username: ").strip()
            sub = input("X-Model-Subscription: ").strip()
            region = input("X-Model-Region [eastus]: ").strip() or "eastus"
            key = getpass.getpass("TOKENLINK_API_KEY (hidden): ").strip()
        else:
            user, sub, region, key = [
                os.environ.get("TOKENLINK_" + k, "")
                for k in ("USERNAME", "SUBSCRIPTION", "REGION", "API_KEY")
            ]
        require(
            len(key) >= 12
            and all(re.fullmatch("[!-~]+", v) for v in (user, sub, region, key)),
            "TokenLink_config",
        )
        if save_file:
            from .credentials import private_file

            values = [user, sub, region, key]
            require(private_file(save_file, values) == values, "credentials_verify")
            print("已创建并验证仅本人可读写的本地凭证文件。", flush=True)
        if save:
            from .keychain import item

            item([user, sub, region, key])
            require(item() == [user, sub, region, key], "keychain_verify")
            print("已保存并核验 Real2Sim.TokenLink", flush=True)
        self.headers.update(
            {
                "Authorization": "Bearer " + key,
                "X-Username": user,
                "X-Model-Subscription": sub,
                "X-Model-Region": region,
                "Accept": "text/event-stream",
            }
        )

    def request(self, task, cache):
        parts = [
            dict(type="input_image", image_url=url) for url in content(task, cache)
        ]
        parts.append(dict(type="input_text", text=task["text"]))
        return encode(
            dict(
                model=self.model,
                reasoning={"effort": task["effort"]},
                input=[dict(role="user", content=parts)],
                stream=True,
                store=False,
            )
        )

    def output(self, doc):
        require(doc.get("status") == "completed", "incomplete")
        messages = [x for x in doc["output"] if x["type"] == "message"]
        require(
            len(messages) == 1
            and messages[0]["role"] == "assistant"
            and all(x["type"] in ("reasoning", "message") for x in doc["output"]),
            "message",
        )
        parts = messages[0]["content"]
        require(all(p["type"] == "output_text" for p in parts), "non_text")
        return "".join(p["text"] for p in parts), (doc.get("reasoning") or {}).get(
            "effort"
        )


class Chat(HTTPProvider):
    """Explicit local or TLS OpenAI-compatible VLM (e.g. Qwen served by vLLM)."""

    name = "openai-compatible"

    def __init__(self, model, timeout, url):
        super().__init__(model, timeout)
        u = urlsplit(url)
        require(
            u.hostname
            and not (u.username or u.password or u.query or u.fragment)
            and (
                u.scheme == "https"
                or u.scheme == "http"
                and u.hostname in ("127.0.0.1", "::1", "localhost")
            ),
            "chat_endpoint",
        )
        self.tls = u.scheme == "https"
        self.host, self.port, self.path = (
            u.hostname,
            u.port,
            u.path.rstrip("/") + "/chat/completions",
        )
        if os.getenv("R2S_CHAT_KEY"):
            self.headers["Authorization"] = "Bearer " + os.environ["R2S_CHAT_KEY"]

    def request(self, task, cache):
        parts = [
            dict(type="image_url", image_url={"url": url})
            for url in content(task, cache)
        ]
        parts.append(dict(type="text", text=task["text"]))
        args = dict(
            model=self.model, messages=[dict(role="user", content=parts)], stream=False
        )
        if task["effort"] != "default":
            args["reasoning_effort"] = task["effort"]
        return encode(args)

    def output(self, doc):
        (choice,) = doc["choices"]
        require(
            choice["finish_reason"] == "stop"
            and choice["message"]["role"] == "assistant",
            "incomplete",
        )
        return choice["message"]["content"], None
