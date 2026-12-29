"""Offline providers, key isolation, bounded dispatch and transport tests."""

import io
import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from real2sim_client import worker
from real2sim_client.credentials import private_file
from real2sim_client.providers import Chat, Failure, TokenLink, encode, sha, unpack


def job(i):
    return dict(
        uid=str(i),
        text="public",
        text_sha=sha(b"public"),
        refs=["a", "b", "c"],
        effort="default",
    )


def counts():
    return dict(input_tokens=123, output_tokens=10)


class Receiver:
    def __init__(self):
        self.returned = []

    def exchange(self, **event):
        if event["op"] == "attempt":
            return "go"
        self.returned.append(event)
        return "ack"


class Provider:
    def generate(self, t, cache):
        time.sleep(0.01)
        return dict(seconds=0.01, usage=counts(), echo_effort=None)


class ClientTests(unittest.TestCase):
    def test_no_secret_to_ssh(self):
        with patch.dict(
            os.environ, {"TOKENLINK_API_KEY": "private", "R2S_CHAT_KEY": "other"}
        ):
            self.assertFalse(
                {"TOKENLINK_API_KEY", "R2S_CHAT_KEY"} & set(worker.child_env())
            )

    def test_file(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "test.txt"
            self.assertEqual(private_file(p, ["test"] * 4), ["test"] * 4)
            self.assertEqual(private_file(p), ["test"] * 4)
            with self.assertRaises(FileExistsError):
                private_file(p, ["x"] * 4)
            link = Path(d) / "other"
            link.symlink_to(p)
            with self.assertRaises(OSError):
                private_file(link)
            p.parent.chmod(0o755)
            self.assertEqual(private_file(p), ["test"] * 4)
            p.parent.chmod(0o775)
            with self.assertRaises(Failure):
                private_file(p)
            p.parent.chmod(0o700)
            p.chmod(0o644)
            with self.assertRaises(Failure):
                private_file(p)

    @patch("real2sim_client.worker.log")
    def test_limited(self, logger):
        p = Receiver()
        with TemporaryDirectory() as d:
            stop = Path(d) / "STOP"
            a = worker.schedule(
                Provider(),
                [job(i) for i in range(10)],
                {},
                p,
                worker.Budget(10),
                3,
                stop,
            )
            self.assertEqual(a["ok"], 10)
            self.assertLessEqual(a["peak"], 3)
            with self.assertRaisesRegex(Failure, "request_limit"):
                worker.schedule(
                    Provider(), [job(1), job(2)], {}, p, worker.Budget(1), 1, stop
                )
            stop.touch()
            with self.assertRaisesRegex(Failure, "paused"):
                worker.schedule(Provider(), [job(1)], {}, p, worker.Budget(1), 1, stop)

    def test_sse(self):
        class Stream(io.BytesIO):
            status = 200

            def getheader(self, k, default=""):
                return default

        msg = dict(
            type="message",
            role="assistant",
            content=[dict(type="output_text", text="{}")],
        )
        r = Stream(
            b"data: "
            + encode(dict(type="response.output_item.done", item=msg))
            + b"\n\ndata: "
            + encode(
                dict(
                    type="response.completed",
                    response=dict(status="completed", reasoning=dict(effort="high")),
                )
            )
            + b"\n"
        )
        self.assertEqual(TokenLink.output(None, unpack(r)), ("{}", "high"))
        r.status = 429
        with self.assertRaisesRegex(Failure, "http_429"):
            unpack(r)
        with self.assertRaisesRegex(Failure, "no_completion"):
            unpack(Stream())

    def test_payload(self):
        class Fake:
            model = "mock"

        t = job(1)
        t["effort"] = "medium"
        body = json.loads(TokenLink.request(Fake(), t, {k: k.encode() for k in "abc"}))
        self.assertFalse(body["store"])
        self.assertEqual(body["reasoning"]["effort"], "medium")
        self.assertNotIn("previous_response_id", body)
        self.assertEqual(
            [v["type"] for v in body["input"][0]["content"]],
            ["input_image"] * 3 + ["input_text"],
        )
        with self.assertRaisesRegex(Failure, "chat_endpoint"):
            Chat("mock", 5, "http://example.invalid/v1")

    @patch.dict(os.environ, {"R2S_CHAT_KEY": ""})
    def test_qwen_compatible_loopback(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                received.append(
                    (
                        self.path,
                        json.loads(
                            self.rfile.read(int(self.headers["Content-Length"]))
                        ),
                    )
                )
                body = encode(
                    dict(
                        model="mock-vlm",
                        id="res1",
                        usage={"prompt_tokens": 28, "completion_tokens": 7},
                        choices=[
                            dict(
                                finish_reason="stop",
                                message=dict(
                                    role="assistant",
                                    content="{}",
                                    reasoning_content="excluded",
                                ),
                            )
                        ],
                    )
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
            thread = threading.Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                p = Chat("mock-vlm", 5, "http://127.0.0.1:%d/v1" % http.server_port)
                r = p.generate(job(0), {k: k.encode() for k in "abc"})
            finally:
                http.shutdown()
                thread.join()
        path, req = received[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertNotIn("reasoning_effort", req)
        self.assertNotIn("excluded", str(r))
        self.assertEqual(r["usage"]["input_tokens"], 28)


if __name__ == "__main__":
    unittest.main()
